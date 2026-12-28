"""Contract, UI token, Pareto SVG, evidence diff, lazy drawer, and SSE tests."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for p in (SRC_DIR, SCRIPTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import lint_and_typecheck  # noqa: E402
from refold_grid import (  # noqa: E402
    RefoldPipelineOrchestrator,
    WorkbenchApplication,
    create_workbench_http_server,
    load_runtime_config,
)


class _InMemorySocket:
    def __init__(self, raw_request: bytes) -> None:
        self._r = io.BytesIO(raw_request)
        self.w = io.BytesIO()

    def makefile(self, mode: str, *args: object, **kwargs: object) -> io.BytesIO:
        del args, kwargs
        return self._r if "r" in mode else self.w

    def sendall(self, data: bytes) -> None:
        self.w.write(data)


class TestWorkbenchUiAndSseReplay(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = json.loads(
            (REPO_ROOT / "evals" / "fixtures" / "phase2_candidates.json").read_text(encoding="utf-8")
        )

    def _seed_run(self, artifacts_dir: Path, run_id: str = "wb-run-01") -> None:
        env = {"REFOLD_ENV": "dev", "REFOLD_STAGE_GROUNDING_ENABLED": "false"}
        cfg = load_runtime_config(env, workspace_root=REPO_ROOT)
        # Keep grounding_status VERIFIED on seeded descriptors when grounding stage is skipped?
        # Wait: when grounding stage is skipped, grounding_status degrades to UNVERIFIED.
        # Provide a deterministic GroundingStagePlugin so we get both SURVIVED and KILLED points!
        from refold_grid import ProvenanceValidator

        prov = ProvenanceValidator.from_workspace(workspace_root=REPO_ROOT)

        class _FixedGrounding:
            def run_grounding(self, hypothesis: str, *, cancel_token):
                del hypothesis, cancel_token
                return prov.validate_envelope(self_outer.fixture["grounding_envelope"]), "g-1"

        self_outer = self
        env_on = {"REFOLD_ENV": "dev"}
        cfg_on = load_runtime_config(env_on, workspace_root=REPO_ROOT)
        orch = RefoldPipelineOrchestrator(cfg_on, env=env_on, grounding_plugin=_FixedGrounding())
        orch.execute_pipeline(
            run_id=run_id,
            hypothesis=self.fixture["hypothesis"],
            artifacts_base_dir=artifacts_dir,
            seeded_candidates=self.fixture["candidates"],
        )

    def test_lint_typecheck_and_zero_slop_ui_rules_pass(self) -> None:
        self.assertEqual(lint_and_typecheck.main(), 0)

    def test_workbench_tokens_pareto_svg_evidence_diff_drawer_and_sse_cursor(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            art_dir = Path(tmp)
            self._seed_run(art_dir, "wb-run-01")
            env = {"REFOLD_ENV": "dev", "REFOLD_IO_MODE": "fixture_replay"}
            cfg = load_runtime_config(env, workspace_root=REPO_ROOT)
            wb = WorkbenchApplication(cfg, artifacts_base_dir=art_dir, env=env)

            # 1. Tokens CSS compilation
            css_resp = wb.handle_get("/tokens.css")
            self.assertEqual(css_resp.status_code, 200)
            css_str = css_resp.body.decode("utf-8")
            self.assertIn("--numeric-variant: tabular-nums lining-nums;", css_str)
            self.assertIn("--badge-survived-fg:", css_str)

            # 2. Run state: Pareto SVG non-color shape encoding + +/-/= evidence diffs
            state_resp = wb.handle_get("/api/runs/wb-run-01/state")
            self.assertEqual(state_resp.status_code, 200)
            state = json.loads(state_resp.body.decode("utf-8"))
            shapes = {pt["disposition"]: pt["shape"] for pt in state["pareto_svg"]["points"]}
            self.assertEqual(shapes["SURVIVED"], "circle")
            self.assertEqual(shapes["KILLED"], "cross")
            self.assertTrue(state["pareto_svg"]["frontier_polyline"])

            trap_diff = state["evidence_diffs"]["TRAP-HYDRO-PATCH"]
            self.assertTrue(any(d["prefix"] == "-" and "KILL_HYDROPHOBIC" in d["text"] for d in trap_diff))

            # 3. Lazy artifact drawer + path-traversal block
            csv_art = wb.handle_get("/api/runs/wb-run-01/artifact/pareto_front.csv")
            self.assertEqual(csv_art.status_code, 200)
            self.assertIn("candidate_id,pareto_rank", csv_art.body.decode("utf-8"))

            traversal = wb.handle_get("/api/runs/wb-run-01/artifact/..%2Fgrounding.json")
            self.assertIn(traversal.status_code, {400, 404})

            # 4. SSE stream redaction + Last-Event-ID cursor resumption
            wb.push_stream_event(
                "workbench_update",
                {"run_id": "wb-run-01", "operator_note": "secret contact op@biolab.org"},
            )
            wb.push_stream_event(
                "workbench_update",
                {"run_id": "wb-run-01", "step": "verification_seal"},
            )
            sse_all = wb.handle_get("/api/stream").body.decode("utf-8")
            self.assertIn("id: 1", sse_all)
            self.assertIn("id: 2", sse_all)
            self.assertNotIn("op@biolab.org", sse_all)
            self.assertIn("[REDACTED_PII]", sse_all)

            sse_resumed = wb.handle_get("/api/stream", {"Last-Event-ID": "1"}).body.decode("utf-8")
            self.assertNotIn("id: 1", sse_resumed)
            self.assertIn("id: 2", sse_resumed)

            # 5. Multimodal HTTP POST replay endpoints (zero network/quota)
            bidi_post = wb.handle_post(
                "/api/multimodal/bidi",
                json.dumps({"prompt": "Check status for user@domain.com"}).encode("utf-8"),
            )
            self.assertEqual(bidi_post.status_code, 200)
            self.assertNotIn("researcher@institute.org", bidi_post.body.decode("utf-8"))

            # 6. Wire-level HTTP handler check via _InMemorySocket (works in no-network sandboxes)
            try:
                server = create_workbench_http_server(wb, host="127.0.0.1", port=0)
            except PermissionError:
                return
            try:
                sock = _InMemorySocket(b"GET / HTTP/1.1\r\nHost: localhost\r\n\r\n")
                server.RequestHandlerClass(sock, ("127.0.0.1", 50000), server)
                wire_out = sock.w.getvalue().decode("utf-8")
                self.assertIn("200 OK", wire_out)
                self.assertIn("ReFold-Grid // Scientific Workbench", wire_out)
            finally:
                server.server_close()


if __name__ == "__main__":
    unittest.main()
