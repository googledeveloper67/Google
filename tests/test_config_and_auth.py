"""Tests for fail-closed startup config, scope checks, deprecation guards, and skills."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    DeprecationViolationError,
    MissingCredentialOrScopeError,
    ProgressiveSkillStore,
    RefoldConfigError,
    load_runtime_config,
)


class TestStartupConfigAndAuth(unittest.TestCase):
    def test_dev_loads_defaults_from_capabilities_json(self) -> None:
        raw = json.loads((REPO_ROOT / "config" / "capabilities.json").read_text(encoding="utf-8"))
        cfg = load_runtime_config({"REFOLD_ENV": "dev"}, workspace_root=REPO_ROOT)
        self.assertEqual(cfg.active_env, "dev")
        self.assertEqual(cfg.routing_profile, raw["routing_policy"]["default_profile"])
        expected_triage = raw["routing_policy"]["profiles"]["standard"]["fast_triage"]
        self.assertEqual(cfg.model_tiers["fast_triage"].primary_model, expected_triage)

    def test_eval_and_prod_fail_closed_on_missing_scopes(self) -> None:
        with self.assertRaisesRegex(MissingCredentialOrScopeError, "interactions:read_write"):
            load_runtime_config({"REFOLD_ENV": "eval"}, workspace_root=REPO_ROOT)

        prod_env = {
            "REFOLD_ENV": "prod",
            "GOOGLE_CLOUD_PROJECT": "proj-1",
            "GEMINI_API_KEY": "fake-key-for-unit-test",
            "REFOLD_API_AUTH_TOKEN": "fake-token-for-unit-test",
            "REFOLD_GRANTED_SCOPES": "interactions:read_write",
        }
        with self.assertRaisesRegex(MissingCredentialOrScopeError, "provenance:verify"):
            load_runtime_config(prod_env, workspace_root=REPO_ROOT)

        prod_env["REFOLD_GRANTED_SCOPES"] = "interactions:read_write,provenance:verify,telemetry:write"
        cfg = load_runtime_config(prod_env, workspace_root=REPO_ROOT)
        self.assertEqual(cfg.active_env, "prod")
        self.assertNotIn("fake-key-for-unit-test", repr(cfg))

    def test_prod_fails_closed_on_missing_credentials(self) -> None:
        with self.assertRaisesRegex(MissingCredentialOrScopeError, "GEMINI_API_KEY"):
            load_runtime_config(
                {
                    "REFOLD_ENV": "prod",
                    "GOOGLE_CLOUD_PROJECT": "proj-1",
                    "REFOLD_GRANTED_SCOPES": "interactions:read_write,provenance:verify,telemetry:write",
                },
                workspace_root=REPO_ROOT,
            )

    def test_deprecation_guard_fail_closed_and_substitute_fallback(self) -> None:
        raw = json.loads((REPO_ROOT / "config" / "capabilities.json").read_text(encoding="utf-8"))
        dep_sample = f"{raw['deprecation_guards']['deprecated_model_prefixes'][0]}flash"
        fallback_expected = raw["capability_tiers"]["fast_triage"]["fallback_model"]

        with self.assertRaises(DeprecationViolationError):
            load_runtime_config(
                {"REFOLD_ENV": "dev", "REFOLD_TIER_FAST_TRIAGE_MODEL": dep_sample},
                workspace_root=REPO_ROOT,
            )

        substituted = load_runtime_config(
            {
                "REFOLD_ENV": "dev",
                "REFOLD_DEPRECATION_MODE": "substitute_fallback",
                "REFOLD_TIER_FAST_TRIAGE_MODEL": dep_sample,
            },
            workspace_root=REPO_ROOT,
        )
        self.assertEqual(substituted.model_tiers["fast_triage"].primary_model, fallback_expected)

    def test_forbidden_api_revision_and_sandbox_backend_rejected(self) -> None:
        raw = json.loads((REPO_ROOT / "config" / "capabilities.json").read_text(encoding="utf-8"))
        bad_rev = raw["interactions_contract"]["forbidden_api_revisions"][0]
        with self.assertRaises(DeprecationViolationError):
            load_runtime_config(
                {"REFOLD_ENV": "dev", "REFOLD_GEMINI_API_REVISION": bad_rev},
                workspace_root=REPO_ROOT,
            )

        bad_sbx = raw["capability_tiers"]["sandboxed_execution"]["forbidden_backends"][0]
        with self.assertRaises(RefoldConfigError):
            load_runtime_config(
                {"REFOLD_ENV": "dev", "REFOLD_SANDBOX_BACKEND": bad_sbx},
                workspace_root=REPO_ROOT,
            )

    def test_progressive_skill_store_loads_headers_before_bodies(self) -> None:
        cfg = load_runtime_config({"REFOLD_ENV": "dev"}, workspace_root=REPO_ROOT)
        store = ProgressiveSkillStore(cfg)
        headers = store.list_headers()
        self.assertEqual(len(headers), 8)
        self.assertEqual(store.loaded_bodies, ())

        doc = store.load_body("gemini-interactions-api")
        self.assertEqual(store.loaded_bodies, ("gemini-interactions-api",))
        self.assertIn("previous_interaction_id", doc.body)
        ref = store.load_reference("gemini-interactions-api", "references/data_model.md")
        self.assertIn("model_output", ref)

        with self.assertRaises(RefoldConfigError):
            store.load_reference("gemini-interactions-api", "../../AGENTS.md")


if __name__ == "__main__":
    unittest.main()
