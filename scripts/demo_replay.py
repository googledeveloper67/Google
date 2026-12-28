#!/usr/bin/env python3
"""One-shot deterministic buildathon judge replay for ReFold-Grid.

Exercises all 4 verification pillars offline ($0.0000 spend, zero network,
zero mutation of `src/refold_grid/`):
  1. 5-stage pipeline + seeded 5-trap adversarial falsification + SHA256 replay proof
  2. Zero-slop Workbench SVG Pareto state + `+`/`-`/`=` evidence diff inspection
  3. Ingress/egress PII & secret boundary redaction across HTTP, SSE, and TTS/Bidi
  4. Fail-closed `prod` scope guard, WebSocket `close_code=1008` guard, and path-traversal block
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from refold_grid import (  # noqa: E402
    InteractionsClientWrapper,
    MissingCredentialOrScopeError,
    ModelRouter,
    MultimodalTransportError,
    ProvenanceValidator,
    RefoldPipelineOrchestrator,
    WorkbenchApplication,
    load_runtime_config,
)
from refold_grid.multimodal import (  # noqa: E402
    build_default_multimodal_transport,
    load_multimodal_config,
)


class _DeterministicJudgeTransport:
    """Offline Interactions API fixture transport mirroring grounded + critic turns."""

    def __init__(self, fixture: dict[str, Any]) -> None:
        self._fixture = fixture

    def create(self, **kwargs: Any) -> dict[str, Any]:
        tools = {t.get("type") for t in (kwargs.get("tools") or [])}
        if "google_search" in tools:
            return {
                "id": "judge-ground-001",
                "status": "completed",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(self._fixture["grounding_envelope"]),
                            }
                        ],
                    }
                ],
            }
        if "code_execution" in tools:
            return {
                "id": "judge-compute-002",
                "status": "completed",
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "text", "text": "compute_ok"}],
                    }
                ],
            }
        return {"id": "judge-critic-003", "status": "in_progress", "steps": []}

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        del kwargs
        return {
            "id": id,
            "status": "completed",
            "steps": [
                {
                    "type": "model_output",
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(
                                {"verdicts": self._fixture["async_critic_verdicts"]}
                            ),
                        }
                    ],
                }
            ],
        }


def run_demo_replay(artifacts_dir: Path) -> dict[str, Any]:
    t0 = time.perf_counter()
    fixture_path = REPO_ROOT / "evals" / "fixtures" / "phase2_candidates.json"
    p2 = json.loads(fixture_path.read_text(encoding="utf-8"))

    eval_env = {
        "REFOLD_ENV": "eval",
        "REFOLD_GRANTED_SCOPES": "interactions:read_write",
        "REFOLD_COMPUTE_RUNNER_MODE": "managed_interactions_sandbox",
        "REFOLD_IO_MODE": "fixture_replay",
    }
    cfg = load_runtime_config(eval_env, workspace_root=REPO_ROOT)
    prov = ProvenanceValidator.from_workspace(workspace_root=REPO_ROOT)

    def _run_once(run_id: str) -> Any:
        transport = _DeterministicJudgeTransport(p2)
        client = InteractionsClientWrapper(cfg, transport=transport, sleep_fn=lambda _: None)
        router = ModelRouter(cfg, client, provenance_validator=prov, sleep_fn=lambda _: None)
        orch = RefoldPipelineOrchestrator(
            cfg, env=eval_env, router=router, provenance_validator=prov
        )
        return orch.execute_pipeline(
            run_id=run_id,
            hypothesis=p2["hypothesis"],
            artifacts_base_dir=artifacts_dir,
            seeded_candidates=p2["candidates"],
        )

    # Pillar 1: Deterministic replay & 5-trap adversarial falsification
    run_a = _run_once("judge-demo-a")
    run_b = _run_once("judge-demo-b")
    csv_sha_a = hashlib.sha256((run_a.run_dir / "pareto_front.csv").read_bytes()).hexdigest()
    csv_sha_b = hashlib.sha256((run_b.run_dir / "pareto_front.csv").read_bytes()).hexdigest()
    fals_doc = json.loads((run_a.run_dir / "falsification_report.json").read_text(encoding="utf-8"))
    killed_details = [
        {
            "candidate_id": v["candidate_id"],
            "kill_codes": v["kill_codes"],
        }
        for v in fals_doc["verdicts"]
        if v["disposition"] == "KILLED"
    ]

    # Pillar 2: Zero-slop Workbench SVG Pareto state & structured +/-/= diff
    app = WorkbenchApplication(cfg, artifacts_base_dir=artifacts_dir, env=eval_env)
    tokens_resp = app.handle_get("/tokens.css")
    state_resp = app.handle_get("/api/runs/judge-demo-a/state")
    state = json.loads(state_resp.body.decode("utf-8"))
    svg_points = state["pareto_svg"]["points"]
    shapes_by_status = {
        "SURVIVED": sorted(
            {f"{pt['shape']} {pt['glyph']}" for pt in svg_points if pt["disposition"] == "SURVIVED"}
        ),
        "KILLED": sorted(
            {f"{pt['shape']} {pt['glyph']}" for pt in svg_points if pt["disposition"] == "KILLED"}
        ),
    }
    triad_diff = state["evidence_diffs"].get("TRAP-ASYNC-CRITIC-TRIAD", [])

    # Pillar 3: Ingress/egress PII + secret redaction across TTS, Bidi, Translation, and SSE
    synthetic_oauth = "ya29." + "a0AfH6SM_demo_synthetic_token_0123456789"
    synthetic_api_key = "AIza" + "SyDemoSyntheticKey01234567890123456"
    tts_resp = app.handle_post(
        "/api/multimodal/tts",
        json.dumps(
            {
                "text": (
                    f"Notify pi.lead@catalyst-lab.org using {synthetic_oauth} "
                    f"or key {synthetic_api_key}."
                )
            }
        ).encode("utf-8"),
    )
    tts_body = json.loads(tts_resp.body.decode("utf-8"))
    bidi_body = json.loads(
        app.handle_post(
            "/api/multimodal/bidi",
            json.dumps({"prompt": "Summarize surviving Pareto rank-1 variants."}).encode("utf-8"),
        ).body.decode("utf-8")
    )
    trans_body = json.loads(
        app.handle_post(
            "/api/multimodal/translate",
            json.dumps(
                {
                    "source_locale": "en-US",
                    "target_locale": "ja-JP",
                    "transcript": "Catalytic triad verified intact.",
                }
            ).encode("utf-8"),
        ).body.decode("utf-8")
    )
    app.push_stream_event("run_complete", {"run_id": "judge-demo-a", "token": synthetic_oauth})
    app.push_stream_event("survivors_ready", {"survived": list(run_a.survived_candidate_ids)})
    sse_resume = app.handle_get("/api/stream", headers={"Last-Event-ID": "1"})

    # Pillar 4: Fail-closed boundary & WebSocket 1008 checks
    prod_guard_status = "FAIL"
    prod_guard_detail = ""
    try:
        load_runtime_config({"REFOLD_ENV": "prod"}, workspace_root=REPO_ROOT)
    except MissingCredentialOrScopeError as exc:
        prod_guard_status = "PASS_FAIL_CLOSED"
        prod_guard_detail = str(exc)

    ws_1008_status = "FAIL"
    ws_1008_code: int | None = None
    try:
        live_env = {
            "REFOLD_ENV": "eval",
            "REFOLD_GRANTED_SCOPES": "interactions:read_write",
            "REFOLD_IO_MODE": "live_stream",
        }
        live_cfg = load_runtime_config(live_env, workspace_root=REPO_ROOT)
        mm_live = load_multimodal_config(live_cfg, live_env)
        live_tr = build_default_multimodal_transport(live_cfg, mm_live, live_env)
        live_tr.open_bidi_session(
            model=live_cfg.tiers["speech_translation"].model,
            location="global",
        )
    except MultimodalTransportError as exc:
        ws_1008_status = "PASS_FAIL_CLOSED"
        ws_1008_code = exc.close_code

    traversal_resp = app.handle_get("/api/runs/../state")

    elapsed_s = round(time.perf_counter() - t0, 4)
    checks_ok = (
        csv_sha_a == csv_sha_b
        and run_a.survived_candidate_ids == ("CAND-PARETO-ALPHA", "CAND-PARETO-BETA")
        and len(killed_details) == 5
        and tokens_resp.status_code == 200
        and len(svg_points) == 7
        and "[REDACTED_PII]" in tts_body["caption_text"]
        and "[REDACTED_SECRET]" in tts_body["caption_text"]
        and synthetic_oauth not in tts_body["caption_text"]
        and synthetic_api_key not in tts_body["caption_text"]
        and "id: 2" in sse_resume.body.decode("utf-8")
        and "id: 1" not in sse_resume.body.decode("utf-8")
        and prod_guard_status == "PASS_FAIL_CLOSED"
        and ws_1008_status == "PASS_FAIL_CLOSED"
        and ws_1008_code == 1008
        and traversal_resp.status_code == 400
    )

    return {
        "ok": checks_ok,
        "elapsed_seconds": elapsed_s,
        "routing_profile": cfg.routing_profile,
        "pillar_1_falsification_and_replay": {
            "total_candidates": run_a.total_candidates,
            "pareto_rank1_count": run_a.pareto_optimal_count,
            "survived_candidates": list(run_a.survived_candidate_ids),
            "killed_traps": killed_details,
            "pareto_csv_sha256": csv_sha_a,
            "replay_byte_identical": csv_sha_a == csv_sha_b,
        },
        "pillar_2_workbench_svg_and_diff": {
            "svg_point_count": len(svg_points),
            "non_color_shapes": shapes_by_status,
            "trap_async_critic_triad_diff_tail": [d["text"] for d in triad_diff[-3:]],
        },
        "pillar_3_redaction_and_multimodal": {
            "tts_scrubbed_caption": tts_body["caption_text"],
            "tts_redacted_count": tts_body["redacted_count"],
            "bidi_frame_count": len(bidi_body["frames"]),
            "s2s_locale_pair": f"{trans_body['source_locale']}->{trans_body['target_locale']}",
            "s2s_within_latency_budget": trans_body["within_latency_budget"],
            "sse_cursor_resumed_at_id": 2,
        },
        "pillar_4_fail_closed_boundaries": {
            "prod_missing_env_guard": prod_guard_status,
            "prod_missing_env_detail": prod_guard_detail,
            "live_stream_no_creds_guard": ws_1008_status,
            "live_stream_close_code": ws_1008_code,
            "path_traversal_http_status": traversal_resp.status_code,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the deterministic 90-second ReFold-Grid offline judge replay."
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON summary only.")
    parser.add_argument(
        "--keep-artifacts",
        default="",
        help="Optional directory path to persist generated v1 artifacts for inspection.",
    )
    args = parser.parse_args()

    if args.keep_artifacts:
        out_path = Path(args.keep_artifacts).resolve()
        out_path.mkdir(parents=True, exist_ok=True)
        summary = run_demo_replay(out_path)
    else:
        with tempfile.TemporaryDirectory(prefix="refold_judge_demo_") as tmp:
            summary = run_demo_replay(Path(tmp))

    if args.json:
        print(json.dumps(summary, indent=2))
        return 0 if summary["ok"] else 1

    p1 = summary["pillar_1_falsification_and_replay"]
    p2 = summary["pillar_2_workbench_svg_and_diff"]
    p3 = summary["pillar_3_redaction_and_multimodal"]
    p4 = summary["pillar_4_fail_closed_boundaries"]

    print("=== ReFold-Grid One-Shot Deterministic Judge Replay ($0.0000 / Offline) ===")
    print(f"[1/4] Falsification & Replay: {len(p1['survived_candidates'])}/2 Pareto survivors "
          f"{p1['survived_candidates']} | {len(p1['killed_traps'])}/5 traps KILLED | "
          f"byte_identical={p1['replay_byte_identical']} (sha256={p1['pareto_csv_sha256'][:16]}...)")
    for trap in p1["killed_traps"]:
        print(f"      - KILLED {trap['candidate_id']}: {trap['kill_codes']}")
    print(f"[2/4] Zero-Slop SVG & Diff:   {p2['svg_point_count']} accessible SVG nodes "
          f"(SURVIVED={p2['non_color_shapes']['SURVIVED']}, KILLED={p2['non_color_shapes']['KILLED']}) | "
          f"triad diff: {p2['trap_async_critic_triad_diff_tail'][-1]}")
    print(f"[3/4] Redaction & Multimodal: redacted={p3['tts_redacted_count']} -> "
          f"{p3['tts_scrubbed_caption']!r} | bidi_frames={p3['bidi_frame_count']} | "
          f"s2s={p3['s2s_locale_pair']} (within_budget={p3['s2s_within_latency_budget']}) | "
          f"SSE Last-Event-ID resumed at id={p3['sse_cursor_resumed_at_id']}")
    print(f"[4/4] Fail-Closed Guards:     prod_scope={p4['prod_missing_env_guard']} | "
          f"live_ws={p4['live_stream_no_creds_guard']} (close_code={p4['live_stream_close_code']}) | "
          f"path_traversal_http={p4['path_traversal_http_status']}")
    verdict = "PASS" if summary["ok"] else "FAIL"
    print(f"\nDemo Replay Verdict: {verdict} in {summary['elapsed_seconds']}s (profile={summary['routing_profile']})")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    raise SystemExit(main())
