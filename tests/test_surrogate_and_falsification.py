"""Tests for ArtifactWorkspaceGuard, Pareto surrogate compute, and adversarial falsification."""

from __future__ import annotations

import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    AdversarialFalsifier,
    ArtifactOwnershipError,
    ArtifactWorkspaceGuard,
    CandidateDescriptor,
    DeclarativeSurrogateRunner,
    KillReason,
)


class _StubAsyncCritic:
    def __init__(self, verdicts: list[dict[str, object]]) -> None:
        self._verdicts = verdicts

    def critique(self, survivors, *, previous_interaction_id=None, cancel_token=None):
        del survivors, previous_interaction_id, cancel_token
        kills: dict[str, list[KillReason]] = {}
        for v in self._verdicts:
            if v.get("kill"):
                kills[str(v["candidate_id"])] = [
                    KillReason(
                        kill_code=str(v["kill_code"]),
                        rule_type="async_interactions_critic",
                        rationale=str(v["rationale"]),
                        observed="S->A catalytic substitution",
                        threshold_or_pattern="intact GxSxG nucleophile",
                    )
                ]
        return kills, "inter-critic-900"


class TestArtifactOwnershipAndSurrogateFalsification(unittest.TestCase):
    def setUp(self) -> None:
        self.pipe_cfg = json.loads((REPO_ROOT / "config" / "pipeline.json").read_text(encoding="utf-8"))
        self.inv_cfg = json.loads((REPO_ROOT / "config" / "invariants.json").read_text(encoding="utf-8"))
        self.fals_cfg = json.loads(
            (REPO_ROOT / "config" / "falsification_rules.json").read_text(encoding="utf-8")
        )
        self.fixture = json.loads(
            (REPO_ROOT / "evals" / "fixtures" / "phase2_candidates.json").read_text(encoding="utf-8")
        )

    def test_artifact_workspace_guard_enforces_non_overlapping_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ArtifactOwnershipError):
                ArtifactWorkspaceGuard(
                    base_dir=Path(tmp),
                    run_id="run-overlap",
                    artifact_version="v1",
                    stage_ownership={
                        "s1": ("role-a", ("shared.json",)),
                        "s2": ("role-b", ("shared.json",)),
                    },
                )

            guard = ArtifactWorkspaceGuard(
                base_dir=Path(tmp),
                run_id="run-clean",
                artifact_version="v1",
                stage_ownership={
                    "s1": ("role-a", ("a.json",)),
                    "s2": ("role-b", ("b.json",)),
                },
            )
            rec = guard.write_json(stage_name="s1", agent_role="role-a", filename="a.json", data={"ok": 1})
            self.assertEqual(len(rec.sha256), 64)

            # Wrong role -> fail
            with self.assertRaises(ArtifactOwnershipError):
                guard.write_json(stage_name="s2", agent_role="role-a", filename="b.json", data={})

            # Cross-stage file -> fail
            with self.assertRaises(ArtifactOwnershipError):
                guard.write_json(stage_name="s2", agent_role="role-b", filename="a.json", data={})

            # Overwriting immutable artifact -> fail
            with self.assertRaises(ArtifactOwnershipError):
                guard.write_json(stage_name="s1", agent_role="role-a", filename="a.json", data={"ok": 2})

    def test_surrogate_pareto_and_adversarial_falsification_kills_all_5_seeded_traps(self) -> None:
        candidates = [CandidateDescriptor.from_mapping(c) for c in self.fixture["candidates"]]
        runner = DeclarativeSurrogateRunner()
        out = runner.execute(candidates, pipeline_cfg=self.pipe_cfg, invariants_cfg=self.inv_cfg)

        self.assertEqual(len(out.evaluated), 7)
        # Verify tabular row schema matches configured CSV columns
        expected_cols = set(self.pipe_cfg["surrogate_compute"]["pareto_csv_columns"])
        for ev in out.evaluated:
            self.assertEqual(set(ev.to_pareto_row().keys()), expected_cols)

        falsifier = AdversarialFalsifier(
            self.fals_cfg,
            async_critic=_StubAsyncCritic(self.fixture["async_critic_verdicts"]),
        )
        report = falsifier.falsify(out.evaluated, previous_interaction_id="inter-prev-1")

        self.assertEqual(report["survived_count"], 2)
        self.assertEqual(report["killed_count"], 5)
        self.assertEqual(
            set(report["survived_candidate_ids"]),
            {"CAND-PARETO-ALPHA", "CAND-PARETO-BETA"},
        )

        by_id = {v["candidate_id"]: v for v in report["verdicts"]}
        self.assertIn("KILL_HYDROPHOBIC_AGGREGATION_PATCH", by_id["TRAP-HYDRO-PATCH"]["kill_codes"])
        self.assertIn("KILL_UNPAIRED_OXIDIZING_CYSTEINE", by_id["TRAP-UNPAIRED-CYS"]["kill_codes"])
        self.assertIn("KILL_INVARIANT_BREACH", by_id["TRAP-STERIC-CLASH"]["kill_codes"])
        self.assertIn("KILL_LOW_SOLUBILITY_TRAP", by_id["TRAP-LOW-SOLUBILITY"]["kill_codes"])
        self.assertIn("KILL_CATALYTIC_TRIAD_ABLATION", by_id["TRAP-ASYNC-CRITIC-TRIAD"]["kill_codes"])

    def test_csv_emission_produces_parseable_numeric_table_without_prose(self) -> None:
        candidates = [CandidateDescriptor.from_mapping(c) for c in self.fixture["candidates"][:2]]
        out = DeclarativeSurrogateRunner().execute(
            candidates, pipeline_cfg=self.pipe_cfg, invariants_cfg=self.inv_cfg
        )
        cols = self.pipe_cfg["surrogate_compute"]["pareto_csv_columns"]
        with tempfile.TemporaryDirectory() as tmp:
            guard = ArtifactWorkspaceGuard(
                base_dir=Path(tmp),
                run_id="csv-test",
                artifact_version="v1",
                stage_ownership={"sandboxed_compute": ("agent-sandboxed-compute", ("pareto_front.csv",))},
            )
            guard.write_csv(
                stage_name="sandboxed_compute",
                agent_role="agent-sandboxed-compute",
                filename="pareto_front.csv",
                columns=cols,
                rows=[e.to_pareto_row() for e in out.evaluated],
            )
            csv_text = (guard.run_dir / "pareto_front.csv").read_text(encoding="utf-8")
            parsed_rows = list(csv.DictReader(io.StringIO(csv_text)))
            self.assertEqual(len(parsed_rows), 2)
            self.assertEqual(list(parsed_rows[0].keys()), cols)


if __name__ == "__main__":
    unittest.main()
