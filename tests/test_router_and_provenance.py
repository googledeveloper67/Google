"""Tests for policy-driven ModelRouter and externalized ProvenanceValidator."""

from __future__ import annotations

import json
import sys
import threading
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    ConcurrencyCapExceededError,
    InteractionsClientWrapper,
    ModelRouter,
    ProvenanceValidationError,
    ProvenanceValidator,
    RetryableTransportError,
    TokenCeilingExceededError,
    load_runtime_config,
)


class _FlakyThenFallbackTransport:
    """Fails primary model with HTTP 429, succeeds once fallback model is selected."""

    def __init__(self, fail_status: int = 429, fail_count: int = 3) -> None:
        self._fail_status = fail_status
        self._fail_count = fail_count
        self.models_attempted: list[str] = []

    def create(self, **kwargs: Any) -> dict[str, Any]:
        model = str(kwargs["model"])
        self.models_attempted.append(model)
        if len(self.models_attempted) <= self._fail_count:
            raise RetryableTransportError("quota exhausted", status_code=self._fail_status)
        return {
            "id": "inter-fallback-ok",
            "status": "completed",
            "model": model,
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "Fallback ok"}]}],
        }

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        del id, kwargs
        raise AssertionError("get() should not be called when background=False")


class _BlockingTransport:
    def __init__(self, enter_event: threading.Event, release_event: threading.Event) -> None:
        self._enter = enter_event
        self._release = release_event

    def create(self, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        self._enter.set()
        self._release.wait(timeout=2.0)
        return {
            "id": "inter-slot",
            "status": "completed",
            "steps": [{"type": "model_output", "content": [{"type": "text", "text": "ok"}]}],
        }

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        del id, kwargs
        return {}


class TestPolicyRouterAndProvenance(unittest.TestCase):
    def test_retry_backoff_and_automatic_fallback_model_promotion(self) -> None:
        cfg = load_runtime_config({"REFOLD_ENV": "dev"}, workspace_root=REPO_ROOT)
        sleeps: list[float] = []
        transport = _FlakyThenFallbackTransport(fail_status=429, fail_count=cfg.retry_policy.max_attempts)
        client = InteractionsClientWrapper(cfg, transport=transport, sleep_fn=sleeps.append)
        router = ModelRouter(cfg, client, sleep_fn=sleeps.append)

        tier = cfg.model_tiers["fast_triage"]
        res = router.dispatch(
            task_class="sequence_triage",
            user_input="Check UniProt P0DOW4",
            system_instruction="Be concise.",
            background_override=False,
        )
        self.assertTrue(res.used_fallback)
        self.assertEqual(res.selected_model, tier.fallback_model)
        self.assertEqual(res.attempts, cfg.retry_policy.max_attempts + 1)
        self.assertEqual(
            transport.models_attempted,
            [tier.primary_model] * cfg.retry_policy.max_attempts + [tier.fallback_model],
        )
        self.assertEqual(len(sleeps), cfg.retry_policy.max_attempts - 1)

    def test_input_and_output_token_ceilings_enforced(self) -> None:
        cfg = load_runtime_config(
            {"REFOLD_ENV": "dev", "REFOLD_TIER_FAST_TRIAGE_INPUT_CEILING": "10"},
            workspace_root=REPO_ROOT,
        )
        client = InteractionsClientWrapper(cfg, transport=_FlakyThenFallbackTransport(fail_count=0))
        router = ModelRouter(cfg, client)

        with self.assertRaises(TokenCeilingExceededError):
            router.dispatch(
                task_class="sequence_triage",
                user_input="A" * 200,
                system_instruction="System prompt",
            )

        with self.assertRaises(TokenCeilingExceededError):
            router.dispatch(
                task_class="sequence_triage",
                user_input="short",
                system_instruction="sys",
                requested_output_tokens=cfg.model_tiers["fast_triage"].max_output_tokens + 1,
            )

    def test_concurrency_cap_enforced_per_tier(self) -> None:
        cfg = load_runtime_config(
            {"REFOLD_ENV": "dev", "REFOLD_TIER_FAST_TRIAGE_CONCURRENCY": "1"},
            workspace_root=REPO_ROOT,
        )
        entered = threading.Event()
        release = threading.Event()
        client = InteractionsClientWrapper(cfg, transport=_BlockingTransport(entered, release))
        router = ModelRouter(cfg, client, semaphore_timeout_seconds=0.03)

        worker = threading.Thread(
            target=lambda: router.dispatch(
                task_class="sequence_triage",
                user_input="hold slot",
                system_instruction="sys",
                background_override=False,
            ),
            daemon=True,
        )
        worker.start()
        self.assertTrue(entered.wait(timeout=1.0))
        try:
            with self.assertRaises(ConcurrencyCapExceededError):
                router.dispatch(
                    task_class="sequence_triage",
                    user_input="second caller",
                    system_instruction="sys",
                    background_override=False,
                )
        finally:
            release.set()
            worker.join(timeout=1.0)

    def test_provenance_schema_accepts_grounded_and_rejects_ungrounded_claims(self) -> None:
        validator = ProvenanceValidator.from_workspace(workspace_root=REPO_ROOT)
        resp_fmt = validator.build_polymorphic_response_format()
        self.assertEqual(resp_fmt["type"], "text")
        self.assertEqual(resp_fmt["mime_type"], "application/json")

        valid_payload = {
            "interaction_summary": "Validated FAST-PETase structure reference.",
            "claims": [
                {
                    "claim_id": "CLM-7SH6-1",
                    "statement": "FAST-PETase crystal structure is archived under PDB 7SH6.",
                    "verification_status": "VERIFIED",
                    "confidence": 0.96,
                    "evidence_refs": [
                        {
                            "source_type": "pdb",
                            "identifier": "7SH6",
                            "locator": "https://www.rcsb.org/structure/7SH6",
                            "source_status": "VERIFIED",
                        }
                    ],
                }
            ],
        }
        env = validator.validate_envelope(json.dumps(valid_payload))
        self.assertEqual(len(env.claims), 1)
        self.assertEqual(env.claims[0].evidence_refs[0].identifier, "7SH6")

        # 1. Missing evidence_refs -> fail
        no_refs = json.loads(json.dumps(valid_payload))
        no_refs["claims"][0]["evidence_refs"] = []
        with self.assertRaises(ProvenanceValidationError):
            validator.validate_envelope(no_refs)

        # 2. Malformed PDB accession -> fail
        bad_pdb = json.loads(json.dumps(valid_payload))
        bad_pdb["claims"][0]["evidence_refs"][0]["identifier"] = "NOT_A_PDB_ID"
        with self.assertRaises(ProvenanceValidationError):
            validator.validate_envelope(bad_pdb)

        # 3. VERIFIED claim citing UNVERIFIED source -> fail
        unverified_src = json.loads(json.dumps(valid_payload))
        unverified_src["claims"][0]["evidence_refs"][0]["source_status"] = "UNVERIFIED"
        with self.assertRaises(ProvenanceValidationError):
            validator.validate_envelope(unverified_src)


if __name__ == "__main__":
    unittest.main()
