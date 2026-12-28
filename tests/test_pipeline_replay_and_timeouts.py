"""End-to-end deterministic replay, stage timeout/fallback, and tool-wiring tests."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    InteractionsClientWrapper,
    ModelRouter,
    ProvenanceValidator,
    RefoldPipelineOrchestrator,
    StageTimeoutError,
    load_runtime_config,
)


class _PipelineInteractionsTransport:
    """Simulates Interactions API `google_search`, `code_execution`, and `background=True` critic."""

    def __init__(self, fixture: dict[str, Any]) -> None:
        self._fixture = fixture
        self.calls: list[dict[str, Any]] = []
        self._bg_polled = False

    def create(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        tools = kwargs.get("tools") or []
        tool_types = {t.get("type") for t in tools}

        if "google_search" in tool_types:
            return {
                "id": "inter-ground-01",
                "status": "completed",
                "steps": [
                    {"type": "google_search_call", "id": "gs-1", "arguments": {"query": "PDB 7SH6 FAST-PETase"}},
                    {"type": "google_search_result", "call_id": "gs-1", "result": {"hits": 3}},
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(self._fixture["grounding_envelope"]),
                            }
                        ],
                    },
                ],
            }

        if "code_execution" in tool_types:
            return {
                "id": "inter-compute-02",
                "status": "completed",
                "steps": [
                    {"type": "code_execution_call", "id": "ce-1", "arguments": {"code": "print('pareto_ok')"}},
                    {"type": "code_execution_result", "call_id": "ce-1", "result": {"output": "pareto_ok"}},
                    {"type": "model_output", "content": [{"type": "text", "text": "verified"}]},
                ],
            }

        # Async adversarial critic (`background=True`)
        return {"id": "inter-critic-03", "status": "in_progress", "steps": []}

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        self._bg_polled = True
        return {
            "id": id,
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps({"verdicts": self._fixture["async_critic_verdicts"]}),
                        }
                    ],
                }
            ],
        }


class _SlowGroundingPlugin:
    def __init__(self, delay_s: float) -> None:
        self._delay = delay_s
        self.cancelled_observed = False

    def run_grounding(self, hypothesis: str, *, cancel_token):
        del hypothesis
        deadline = time.monotonic() + self._delay
        while time.monotonic() < deadline:
            if cancel_token.is_cancelled:
                self.cancelled_observed = True
                break
            time.sleep(0.01)
        raise AssertionError("Should have timed out before returning")


class _SlowComputeRunner:
    runner_mode = "declarative_surrogate"

    def execute(self, candidates, *, pipeline_cfg, invariants_cfg):
        del candidates, pipeline_cfg, invariants_cfg
        time.sleep(0.25)
        raise AssertionError("Should have timed out")


class TestPipelineDeterministicReplayAndTimeouts(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = json.loads(
            (REPO_ROOT / "evals" / "fixtures" / "phase2_candidates.json").read_text(encoding="utf-8")
        )

    def _run_once(self, tmp_root: Path, run_id: str, runner_mode: str = "managed_interactions_sandbox"):
        env = {
            "REFOLD_ENV": "eval",
            "REFOLD_GRANTED_SCOPES": "interactions:read_write",
            "REFOLD_COMPUTE_RUNNER_MODE": runner_mode,
        }
        cfg = load_runtime_config(env, workspace_root=REPO_ROOT)
        prov = ProvenanceValidator.from_workspace(workspace_root=REPO_ROOT, env=env)
        transport = _PipelineInteractionsTransport(self.fixture)
        client = InteractionsClientWrapper(cfg, transport=transport, sleep_fn=lambda _: None)
        router = ModelRouter(cfg, client, provenance_validator=prov, sleep_fn=lambda _: None)
        orchestrator = RefoldPipelineOrchestrator(
            cfg,
            env=env,
            router=router,
            provenance_validator=prov,
        )
        summary = orchestrator.execute_pipeline(
            run_id=run_id,
            hypothesis=self.fixture["hypothesis"],
            artifacts_base_dir=tmp_root,
            seeded_candidates=self.fixture["candidates"],
        )
        return summary, transport

    def test_full_pipeline_deterministic_replay_and_tool_wiring(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            s1, transport1 = self._run_once(base, "replay-a")
            s2, _ = self._run_once(base, "replay-b")

            self.assertEqual(s1.status, "COMPLETED")
            self.assertEqual(s1.grounding_status, "VERIFIED")
            self.assertEqual(s1.survived_candidate_ids, ("CAND-PARETO-ALPHA", "CAND-PARETO-BETA"))
            self.assertEqual(len(s1.killed_candidate_ids), 5)
            self.assertEqual(len(s1.artifacts), 8)

            # Verify google_search and code_execution tools were wired from config/pipeline.json
            self.assertEqual(transport1.calls[0]["tools"], [{"type": "google_search"}])
            self.assertEqual(transport1.calls[1]["tools"], [{"type": "code_execution"}])
            self.assertTrue(transport1.calls[2]["background"])
            self.assertEqual(transport1.calls[2]["previous_interaction_id"], "inter-ground-01")

            # Deterministic replay: deterministic artifacts match byte-for-byte across runs
            for deterministic_file in (
                "grounding.json",
                "descriptors.json",
                "pareto_front.csv",
                "pareto_front.json",
                "invariants_log.json",
                "falsification_report.json",
            ):
                b1 = (s1.run_dir / deterministic_file).read_bytes()
                b2 = (s2.run_dir / deterministic_file).read_bytes()
                self.assertEqual(b1, b2, msg=f"Replay drift in {deterministic_file}")

    def test_grounding_timeout_degrades_to_unverified_and_kills_ungrounded_lineage(self) -> None:
        env = {
            "REFOLD_ENV": "dev",
            "REFOLD_STAGE_GROUNDING_TIMEOUT_SECONDS": "0.03",
        }
        cfg = load_runtime_config(env, workspace_root=REPO_ROOT)
        slow_grounding = _SlowGroundingPlugin(delay_s=0.30)
        orchestrator = RefoldPipelineOrchestrator(
            cfg,
            env=env,
            grounding_plugin=slow_grounding,
        )
        with tempfile.TemporaryDirectory() as tmp:
            summary = orchestrator.execute_pipeline(
                run_id="timeout-fallback",
                hypothesis=self.fixture["hypothesis"],
                artifacts_base_dir=Path(tmp),
                seeded_candidates=self.fixture["candidates"][:2],
            )
            self.assertEqual(summary.grounding_status, "UNVERIFIED")
            # Because grounding degraded to UNVERIFIED, KILL_UNGROUNDED_LINEAGE kills all candidates!
            self.assertEqual(summary.survived_candidate_ids, ())
            self.assertEqual(len(summary.killed_candidate_ids), 2)
            report = json.loads((summary.run_dir / "falsification_report.json").read_text(encoding="utf-8"))
            for v in report["verdicts"]:
                self.assertIn("KILL_UNGROUNDED_LINEAGE", v["kill_codes"])

    def test_compute_stage_timeout_fails_closed(self) -> None:
        env = {
            "REFOLD_ENV": "dev",
            "REFOLD_STAGE_GROUNDING_ENABLED": "false",
            "REFOLD_STAGE_COMPUTE_TIMEOUT_SECONDS": "0.03",
        }
        cfg = load_runtime_config(env, workspace_root=REPO_ROOT)
        orchestrator = RefoldPipelineOrchestrator(
            cfg,
            env=env,
            compute_runner=_SlowComputeRunner(),
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(StageTimeoutError):
                orchestrator.execute_pipeline(
                    run_id="timeout-failclosed",
                    hypothesis="test",
                    artifacts_base_dir=Path(tmp),
                    seeded_candidates=self.fixture["candidates"][:1],
                )


if __name__ == "__main__":
    unittest.main()
