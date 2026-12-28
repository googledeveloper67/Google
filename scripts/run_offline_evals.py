#!/usr/bin/env python3
"""Dev-only offline evaluation & fixture runner for ReFold-Grid.

Strictly a development/CI script under `scripts/` — runtime modules under
`src/refold_grid/` NEVER import from `scripts/`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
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
    RefoldGridError,
    load_runtime_config,
)
from verify_init import read_skill_frontmatter_only  # noqa: E402


def compute_cases_sha256(cases_dir: Path) -> str:
    agg = hashlib.sha256()
    for fpath in sorted(p for p in cases_dir.rglob("*") if p.is_file()):
        rel = fpath.relative_to(cases_dir).as_posix()
        digest = hashlib.sha256(fpath.read_bytes()).hexdigest()
        agg.update(f"{rel}:{digest}\n".encode("utf-8"))
    return agg.hexdigest()


class _FixtureInteractionsTransport:
    def __init__(self, spec: dict[str, Any]) -> None:
        self._polls_left = int(spec.get("polls_before_complete", 0))
        self._final = dict(spec["response"])
        self.create_calls: list[dict[str, Any]] = []
        self.get_calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> dict[str, Any]:
        self.create_calls.append(kwargs)
        if kwargs.get("background") and self._polls_left > 0:
            return {"id": self._final["id"], "status": "in_progress", "steps": []}
        return self._final

    def get(self, id: str, **kwargs: Any) -> dict[str, Any]:
        self.get_calls.append({"id": id, **kwargs})
        self._polls_left -= 1
        if self._polls_left > 0:
            return {"id": id, "status": "in_progress", "steps": []}
        return self._final


def _read_case_file(md_path: Path) -> tuple[dict[str, str], str]:
    fm = read_skill_frontmatter_only(md_path)
    raw = md_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    end_idx = raw.find("\n---\n", 4)
    body = raw[end_idx + 5 :].strip() if end_idx != -1 else raw.strip()
    return fm, body


def run_suite(repo_root: Path, fixture_path: Path) -> tuple[bool, list[str]]:
    cfg = load_runtime_config(
        {"REFOLD_ENV": "eval", "REFOLD_GRANTED_SCOPES": "interactions:read_write"},
        workspace_root=repo_root,
    )
    prov = ProvenanceValidator.from_workspace(workspace_root=repo_root)
    fixtures = json.loads(fixture_path.read_text(encoding="utf-8"))
    cases_dir = repo_root / "evals" / "cases"
    exp_path = repo_root / "evals" / "experiments.json"

    actual_sha = compute_cases_sha256(cases_dir)
    if exp_path.is_file():
        exp = json.loads(exp_path.read_text(encoding="utf-8"))
        if exp.get("fixture_sha256") != actual_sha:
            return False, [
                f"FAIL  fixture_sha256 drift: expected {exp.get('fixture_sha256')}, got {actual_sha}"
            ]

    lines: list[str] = []
    all_ok = True

    for cdir in sorted(p for p in cases_dir.iterdir() if p.is_dir()):
        pfm, pbody = _read_case_file(cdir / "prompt.md")
        grader_files = sorted((cdir / "graders").glob("*.md"))
        if not grader_files:
            all_ok = False
            lines.append(f"FAIL  {cdir.name}: zero graders")
            continue
        gfm, _ = _read_case_file(grader_files[0])

        transport = _FixtureInteractionsTransport(fixtures[cdir.name])
        client = InteractionsClientWrapper(cfg, transport=transport, sleep_fn=lambda _: None)
        router = ModelRouter(cfg, client, provenance_validator=prov, sleep_fn=lambda _: None)

        task_class = pfm["task_class"]
        prev_id = pfm.get("previous_interaction_id") or None
        req_prov = pfm.get("require_provenance", "false").lower() == "true"

        if gfm["type"] == "expected_error":
            expected_err = gfm["error_name"]
            try:
                router.dispatch(
                    task_class=task_class,
                    user_input=pbody,
                    system_instruction="Return grounded JSON claims.",
                    previous_interaction_id=prev_id,
                    require_provenance=req_prov,
                )
                all_ok = False
                lines.append(f"FAIL  {cdir.name}: expected {expected_err}, but call succeeded")
            except RefoldGridError as exc:
                if type(exc).__name__ == expected_err:
                    lines.append(f"PASS  {cdir.name} (rejected ungrounded claim with {expected_err})")
                else:
                    all_ok = False
                    lines.append(f"FAIL  {cdir.name}: expected {expected_err}, got {type(exc).__name__}")
            continue

        result = router.dispatch(
            task_class=task_class,
            user_input=pbody,
            system_instruction="Return grounded JSON claims.",
            previous_interaction_id=prev_id,
            require_provenance=req_prov,
        )
        checks_ok = (
            result.capability_tier == gfm["expected_tier"]
            and transport.create_calls[0]["background"] == (gfm["expected_background"].lower() == "true")
            and result.timeline.poll_count >= int(gfm.get("min_polls", "0"))
            and (result.provenance is not None and len(result.provenance.claims) >= int(gfm["min_claims"]))
        )
        if "expected_previous_interaction_id" in gfm:
            checks_ok = checks_ok and (
                transport.create_calls[0].get("previous_interaction_id")
                == gfm["expected_previous_interaction_id"]
            )

        if checks_ok:
            lines.append(
                f"PASS  {cdir.name} (tier={result.capability_tier}, model={result.selected_model}, "
                f"polls={result.timeline.poll_count}, claims={len(result.provenance.claims if result.provenance else ())})"
            )
        else:
            all_ok = False
            lines.append(f"FAIL  {cdir.name}: routing/provenance assertion mismatch")

    return all_ok, lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline ReFold-Grid Phase 1 fixture evaluations.")
    parser.add_argument("--repo-root", default=str(REPO_ROOT))
    parser.add_argument(
        "--fixture",
        default=str(REPO_ROOT / "evals" / "fixtures" / "phase1_traces.json"),
    )
    args = parser.parse_args(argv)

    ok, lines = run_suite(Path(args.repo_root).resolve(), Path(args.fixture).resolve())
    for line in lines:
        print(f"  {line}")
    print(f"\nOffline eval result: {'PASS' if ok else 'FAIL'} ({len(lines)} cases, cost_usd=0.0000)")
    return 0 if ok else 1


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    raise SystemExit(main())
