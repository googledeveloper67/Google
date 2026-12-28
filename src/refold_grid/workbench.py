"""Scientific Workbench presenter, SVG Pareto model, evidence diff, and SSE/HTTP server.

Zero hardcoded colors, gradients, model strings, or demo protein text.
Every HTTP/SSE egress payload passes through `BoundaryRedactor`.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import RuntimeConfig, resolve_workspace_root
from .errors import ArtifactOwnershipError, RefoldConfigError
from .multimodal import (
    AsyncSpeechSynthesisAdapter,
    BidiLiveSessionAdapter,
    SpeechTranslationAdapter,
    build_default_multimodal_transport,
    load_multimodal_config,
)
from .redaction import BoundaryRedactor

UI_ASSETS_DIR = Path(__file__).with_name("ui")


def load_design_tokens(
    runtime_config: RuntimeConfig,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    source = os.environ if env is None else env
    rel = source.get("REFOLD_DESIGN_TOKENS_PATH", "config/design_tokens.json").strip()
    path = (runtime_config.workspace_root / rel).resolve()
    if not path.is_file():
        raise RefoldConfigError(f"Design tokens file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def compile_tokens_to_css_vars(tokens: Mapping[str, Any]) -> str:
    """Compile declarative `design_tokens.json` into `:root` CSS variables."""
    typo = tokens["typography"]
    scale = typo["scale_px"]
    surf = tokens["surfaces_and_borders"]
    diff = tokens["evidence_diff"]

    lines = [
        ":root {",
        f"  --font-sans: {typo['font_sans']};",
        f"  --font-mono: {typo['font_mono']};",
        f"  --numeric-variant: {typo['numeric_variant']};",
    ]
    for size_key, px_val in scale.items():
        lines.append(f"  --fs-{size_key}: {int(px_val)}px;")
    for skey, sval in surf.items():
        css_key = skey.replace("_", "-")
        lines.append(f"  --{css_key}: {sval};")
    lines.append(f"  --diff-added-fg: {diff['added_fg']};")
    lines.append(f"  --diff-removed-fg: {diff['removed_fg']};")
    for badge_key, bspec in tokens["status_badges"].items():
        low = badge_key.lower()
        lines.append(f"  --badge-{low}-fg: {bspec['fg']};")
        lines.append(f"  --badge-{low}-bg: {bspec['bg']};")
        lines.append(f"  --badge-{low}-border: {bspec['border']};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def build_pareto_svg_model(
    pareto_rows: Sequence[Mapping[str, Any]],
    verdicts_by_id: Mapping[str, Mapping[str, Any]],
    tokens: Mapping[str, Any],
) -> dict[str, Any]:
    """Compute data-driven SVG coordinates, frontier polyline, and a11y labels."""
    chart = tokens["pareto_chart"]
    badges = tokens["status_badges"]
    width = int(chart["width"])
    height = int(chart["height"])
    pad = int(chart["padding"])
    x_key = str(chart["x_metric"])
    y_key = str(chart["y_metric"])

    if not pareto_rows:
        return {
            "width": width,
            "height": height,
            "padding": pad,
            "x_metric": x_key,
            "y_metric": y_key,
            "points": [],
            "frontier_polyline": "",
        }

    xs = [float(r[x_key]) for r in pareto_rows]
    ys = [float(r[y_key]) for r in pareto_rows]
    x_min, x_max = min(xs), max(xs)
    y_min, y_max = min(ys), max(ys)
    x_span = (x_max - x_min) if x_max > x_min else 1.0
    y_span = (y_max - y_min) if y_max > y_min else 1.0
    inner_w = width - 2 * pad
    inner_h = height - 2 * pad

    points: list[dict[str, Any]] = []
    rank1_coords: list[tuple[float, float]] = []

    for row in pareto_rows:
        cid = str(row["candidate_id"])
        xv = float(row[x_key])
        yv = float(row[y_key])
        cx = round(pad + ((xv - x_min) / x_span) * inner_w, 2)
        cy = round(height - pad - ((yv - y_min) / y_span) * inner_h, 2)

        verdict = verdicts_by_id.get(cid, {})
        disposition = str(verdict.get("disposition", "SURVIVED" if row.get("invariants_passed") else "KILLED"))
        shape = str(chart["survived_shape"] if disposition == "SURVIVED" else chart["killed_shape"])
        badge_spec = badges.get(disposition, badges["UNVERIFIED"])
        glyph = str(badge_spec["glyph"])
        rank = int(row.get("pareto_rank", 1))

        if rank == 1:
            rank1_coords.append((cx, cy))

        aria = (
            f"{glyph} {cid}: rank {rank}, {disposition}, "
            f"{x_key}={xv:.2f}, {y_key}={yv:.2f}"
        )
        points.append(
            {
                "candidate_id": cid,
                "cx": cx,
                "cy": cy,
                "x_value": xv,
                "y_value": yv,
                "pareto_rank": rank,
                "disposition": disposition,
                "shape": shape,
                "glyph": glyph,
                "stroke": str(badge_spec["fg"]),
                "fill": str(badge_spec["bg"]),
                "aria_label": aria,
                "kill_codes": list(verdict.get("kill_codes", [])),
            }
        )

    rank1_coords.sort(key=lambda pair: (pair[0], pair[1]))
    polyline = " ".join(f"{x:.2f},{y:.2f}" for x, y in rank1_coords)
    return {
        "width": width,
        "height": height,
        "padding": pad,
        "x_metric": x_key,
        "y_metric": y_key,
        "x_domain": [round(x_min, 3), round(x_max, 3)],
        "y_domain": [round(y_min, 3), round(y_max, 3)],
        "frontier_stroke": str(chart["frontier_stroke"]),
        "frontier_polyline": polyline,
        "points": points,
    }


def compute_evidence_diff(
    baseline_row: Mapping[str, Any],
    candidate_row: Mapping[str, Any],
    candidate_verdict: Mapping[str, Any],
    tokens: Mapping[str, Any],
) -> list[dict[str, str]]:
    """Compute structured `+` / `-` / `=` evidence & metric diff records."""
    diff_cfg = tokens["evidence_diff"]
    plus = str(diff_cfg["added_prefix"])
    minus = str(diff_cfg["removed_prefix"])
    same = str(diff_cfg["unchanged_prefix"])

    lines: list[dict[str, str]] = []
    compare_keys = (
        "pareto_rank",
        "composite_score",
        "plddt_mean",
        "pae_interface",
        "ddg_kcal_mol",
        "solubility_score",
        "steric_clash_count",
        "invariants_passed",
    )
    for key in compare_keys:
        if key not in baseline_row or key not in candidate_row:
            continue
        bval = str(baseline_row[key])
        cval = str(candidate_row[key])
        if bval == cval:
            lines.append(
                {"prefix": same, "kind": "unchanged", "field": key, "text": f"{same} {key}: {cval}"}
            )
        else:
            lines.append(
                {"prefix": minus, "kind": "removed", "field": key, "text": f"{minus} {key} (ref): {bval}"}
            )
            lines.append(
                {"prefix": plus, "kind": "added", "field": key, "text": f"{plus} {key} (cand): {cval}"}
            )

    for code in candidate_verdict.get("kill_codes", []):
        lines.append(
            {
                "prefix": minus,
                "kind": "removed",
                "field": "kill_code",
                "text": f"{minus} falsification_trigger: {code}",
            }
        )
    return lines


@dataclass(frozen=True)
class WorkbenchHttpResponse:
    status_code: int
    content_type: str
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)


class WorkbenchApplication:
    """Transport-independent workbench state & API router with egress redaction."""

    def __init__(
        self,
        runtime_config: RuntimeConfig,
        *,
        artifacts_base_dir: Path,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.runtime_config = runtime_config
        self._env = os.environ if env is None else env
        self.artifacts_base_dir = artifacts_base_dir.resolve()
        self.tokens = load_design_tokens(runtime_config, self._env)
        self.mm_cfg = load_multimodal_config(runtime_config, self._env)
        self.redactor = BoundaryRedactor.from_configs(runtime_config, env=self._env)
        self._transport = build_default_multimodal_transport(runtime_config, self.mm_cfg, self._env)
        self.bidi = BidiLiveSessionAdapter(
            runtime_config, self.mm_cfg, self.redactor, transport=self._transport, env=self._env
        )
        self.translator = SpeechTranslationAdapter(
            self.mm_cfg, self.redactor, transport=self._transport, env=self._env
        )
        self.tts = AsyncSpeechSynthesisAdapter(
            self.mm_cfg, self.redactor, transport=self._transport, env=self._env
        )
        self._sse_events: list[dict[str, Any]] = []

    def push_stream_event(self, event_type: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        scrubbed = self.redactor.scrub_payload(payload)
        seq = len(self._sse_events) + 1
        entry = {
            "id": seq,
            "event": event_type,
            "data": scrubbed.data,
            "redacted_count": scrubbed.redacted_count,
        }
        self._sse_events.append(entry)
        return entry

    def _json_response(self, status_code: int, payload: Mapping[str, Any]) -> WorkbenchHttpResponse:
        scrubbed = self.redactor.scrub_payload(payload)
        enriched = dict(scrubbed.data)
        enriched["_boundary_redacted_count"] = scrubbed.redacted_count
        body = json.dumps(enriched, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return WorkbenchHttpResponse(
            status_code=status_code,
            content_type="application/json; charset=utf-8",
            body=body,
            headers={"X-Redacted-Count": str(scrubbed.redacted_count)},
        )

    def _resolve_run_dir(self, run_id: str) -> Path:
        if "/" in run_id or "\\" in run_id or ".." in run_id:
            raise ArtifactOwnershipError("Invalid run_id path component")
        candidate = (self.artifacts_base_dir / run_id / "v1").resolve()
        try:
            candidate.relative_to(self.artifacts_base_dir)
        except ValueError as exc:
            raise ArtifactOwnershipError("run_id escapes artifacts_base_dir") from exc
        if not candidate.is_dir():
            raise FileNotFoundError(f"Run {run_id!r} not found")
        return candidate

    def build_run_state(self, run_id: str) -> dict[str, Any]:
        run_dir = self._resolve_run_dir(run_id)
        pareto = json.loads((run_dir / "pareto_front.json").read_text(encoding="utf-8"))
        fals = json.loads((run_dir / "falsification_report.json").read_text(encoding="utf-8"))
        manifest = json.loads((run_dir / "run_manifest.json").read_text(encoding="utf-8"))
        grounding = json.loads((run_dir / "grounding.json").read_text(encoding="utf-8"))

        rows = list(pareto.get("candidates", []))
        verdicts_by_id = {str(v["candidate_id"]): v for v in fals.get("verdicts", [])}
        svg_model = build_pareto_svg_model(rows, verdicts_by_id, self.tokens)

        diffs_by_id: dict[str, list[dict[str, str]]] = {}
        if rows:
            baseline = rows[0]
            for row in rows:
                cid = str(row["candidate_id"])
                diffs_by_id[cid] = compute_evidence_diff(
                    baseline, row, verdicts_by_id.get(cid, {}), self.tokens
                )

        return {
            "run_id": run_id,
            "io_mode": self._env.get(
                str(self.mm_cfg["io_mode"]["env_var"]),
                str(self.mm_cfg["io_mode"]["default_mode"]),
            ),
            "status_badges": self.tokens["status_badges"],
            "manifest_summary": manifest.get("summary", {}),
            "stage_statuses": manifest.get("stage_statuses", {}),
            "grounding": grounding,
            "pareto_rows": rows,
            "verdicts": fals.get("verdicts", []),
            "pareto_svg": svg_model,
            "evidence_diffs": diffs_by_id,
            "artifacts": manifest.get("upstream_artifacts", []),
        }

    def handle_get(
        self,
        raw_path: str,
        headers: Mapping[str, str] | None = None,
    ) -> WorkbenchHttpResponse:
        parsed = urlparse(raw_path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in {"/", "/index.html"}:
            html = (UI_ASSETS_DIR / "index.html").read_bytes()
            return WorkbenchHttpResponse(200, "text/html; charset=utf-8", html)

        if path == "/tokens.css":
            css = compile_tokens_to_css_vars(self.tokens).encode("utf-8")
            return WorkbenchHttpResponse(200, "text/css; charset=utf-8", css)

        if path == "/workbench.css":
            css = (UI_ASSETS_DIR / "workbench.css").read_bytes()
            return WorkbenchHttpResponse(200, "text/css; charset=utf-8", css)

        if path == "/workbench.js":
            js = (UI_ASSETS_DIR / "workbench.js").read_bytes()
            return WorkbenchHttpResponse(200, "application/javascript; charset=utf-8", js)

        if path == "/api/runs":
            runs = (
                sorted(p.name for p in self.artifacts_base_dir.iterdir() if (p / "v1" / "run_manifest.json").is_file())
                if self.artifacts_base_dir.is_dir()
                else []
            )
            return self._json_response(200, {"runs": runs})

        if path.startswith("/api/runs/") and path.endswith("/state"):
            run_id = path.removeprefix("/api/runs/").removesuffix("/state").strip("/")
            try:
                return self._json_response(200, self.build_run_state(run_id))
            except FileNotFoundError:
                return self._json_response(404, {"error": "run_not_found"})
            except ArtifactOwnershipError:
                return self._json_response(400, {"error": "invalid_run_id"})

        if path.startswith("/api/runs/") and "/artifact/" in path:
            rest = path.removeprefix("/api/runs/")
            run_id, fname = rest.split("/artifact/", 1)
            if "/" in fname or "\\" in fname or ".." in fname:
                return self._json_response(400, {"error": "invalid_artifact_filename"})
            try:
                run_dir = self._resolve_run_dir(run_id)
                target = (run_dir / fname).resolve()
                target.relative_to(run_dir)
                if not target.is_file():
                    return self._json_response(404, {"error": "artifact_not_found"})
                raw_text = target.read_text(encoding="utf-8")
                clean_text, hits = self.redactor.scrub_text(raw_text)
                return WorkbenchHttpResponse(
                    200,
                    "text/plain; charset=utf-8",
                    clean_text.encode("utf-8"),
                    headers={"X-Redacted-Count": str(hits)},
                )
            except (FileNotFoundError, ValueError, ArtifactOwnershipError):
                return self._json_response(404, {"error": "artifact_not_found"})

        if path == "/api/stream":
            last_id = 0
            hdr_last = ""
            if headers:
                for k, v in headers.items():
                    if k.lower() == "last-event-id":
                        hdr_last = v.strip()
            if not hdr_last and "last_event_id" in query:
                hdr_last = query["last_event_id"][0].strip()
            if hdr_last.isdigit():
                last_id = int(hdr_last)

            retry_ms = int(self.mm_cfg["sse_stream"]["retry_ms"])
            lines = [f"retry: {retry_ms}"]
            for ev in self._sse_events:
                if int(ev["id"]) > last_id:
                    lines.append(f"id: {ev['id']}")
                    lines.append(f"event: {ev['event']}")
                    lines.append(f"data: {json.dumps(ev['data'], sort_keys=True)}")
                    lines.append("")
            sse_bytes = ("\n".join(lines) + "\n").encode("utf-8")
            return WorkbenchHttpResponse(
                200,
                "text/event-stream; charset=utf-8",
                sse_bytes,
                headers={"Cache-Control": "no-cache"},
            )

        return self._json_response(404, {"error": "not_found"})

    def handle_post(self, raw_path: str, raw_body: bytes) -> WorkbenchHttpResponse:
        path = urlparse(raw_path).path
        try:
            payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return self._json_response(400, {"error": "invalid_json"})

        if path == "/api/multimodal/bidi":
            frames = self.bidi.send_turn(
                prompt_text=str(payload.get("prompt", "")),
                audio_b64=payload.get("audio_b64"),
            )
            return self._json_response(200, {"frames": [f.to_dict() for f in frames]})

        if path == "/api/multimodal/translate":
            res = self.translator.translate_turn(
                source_locale=str(payload.get("source_locale", "en-US")),
                target_locale=str(payload.get("target_locale", "ja-JP")),
                transcript=str(payload.get("transcript", "")),
                audio_b64=payload.get("audio_b64"),
            )
            return self._json_response(200, res.to_dict())

        if path == "/api/multimodal/tts":
            job = self.tts.synthesize(str(payload.get("text", "")))
            return self._json_response(200, job.to_dict())

        return self._json_response(404, {"error": "not_found"})


def create_workbench_http_server(
    app: WorkbenchApplication,
    *,
    host: str = "127.0.0.1",
    port: int = 0,
) -> ThreadingHTTPServer:
    """Create a stdlib ThreadingHTTPServer serving the ReFold-Grid Workbench."""

    class Handler(BaseHTTPRequestHandler):
        def _write(self, resp: WorkbenchHttpResponse) -> None:
            self.send_response(resp.status_code)
            self.send_header("Content-Type", resp.content_type)
            self.send_header("Content-Length", str(len(resp.body)))
            for k, v in resp.headers.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(resp.body)

        def do_GET(self) -> None:  # noqa: N802
            self._write(app.handle_get(self.path, self.headers))

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(max(0, min(length, 262_144)))
            self._write(app.handle_post(self.path, body))

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            del format, args

    return ThreadingHTTPServer((host, port), Handler)
