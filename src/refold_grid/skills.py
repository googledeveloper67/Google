"""Progressive-disclosure workspace skill & CLI registry for ReFold-Grid runtime.

Strictly runtime-isolated: zero imports from `scripts/`, `tests/`, or `evals/`.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import RuntimeConfig
from .errors import RefoldConfigError

_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]+\]\(([^)]+)\)")


@dataclass(frozen=True)
class SkillHeader:
    """Tier-1 progressive disclosure header parsed from frontmatter only."""

    name: str
    description: str
    skill_dir: Path


@dataclass(frozen=True)
class SkillDocument:
    """Tier-2 on-demand loaded skill markdown body and reference links."""

    header: SkillHeader
    body: str
    reference_paths: tuple[str, ...]


@dataclass(frozen=True)
class CliStatus:
    """Tier-3 on-demand CLI `--help` probe with exact exit code."""

    cli: str
    status: str
    exit_code: int
    binary: str | None
    detail: str


def _read_frontmatter_only(skill_md: Path) -> dict[str, str]:
    with skill_md.open("r", encoding="utf-8") as handle:
        if handle.readline().rstrip("\r\n") != "---":
            raise RefoldConfigError(f"{skill_md}: missing opening '---' fence")
        lines: list[str] = []
        for raw in handle:
            if raw.rstrip("\r\n") == "---":
                break
            lines.append(raw.rstrip("\r\n"))
        else:
            raise RefoldConfigError(f"{skill_md}: unclosed '---' fence")

    parsed: dict[str, str] = {}
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not line.strip() or line.lstrip().startswith("#") or line[0].isspace() or ":" not in line:
            idx += 1
            continue
        key, rhs = line.split(":", 1)
        key = key.strip()
        rhs = rhs.strip()
        if rhs in {">", ">-", "|", "|-"}:
            idx += 1
            chunks: list[str] = []
            while idx < len(lines) and (not lines[idx].strip() or lines[idx][0].isspace()):
                chunks.append(lines[idx].strip())
                idx += 1
            parsed[key] = " ".join(c for c in chunks if c)
            continue
        parsed[key] = rhs.strip("\"'")
        idx += 1
    return parsed


class ProgressiveSkillStore:
    """Discovers `.agents/skills/` headers first and loads bodies/refs on demand."""

    def __init__(self, runtime_config: RuntimeConfig) -> None:
        self._cfg = runtime_config
        self._headers: dict[str, SkillHeader] | None = None
        self._bodies: dict[str, SkillDocument] = {}

    @property
    def loaded_bodies(self) -> tuple[str, ...]:
        return tuple(sorted(self._bodies.keys()))

    def list_headers(self) -> dict[str, SkillHeader]:
        if self._headers is not None:
            return dict(self._headers)
        headers: dict[str, SkillHeader] = {}
        for rel_dir in self._cfg.workspace_skills_dirs:
            root = (self._cfg.workspace_root / rel_dir).resolve()
            if not root.is_dir():
                continue
            for sdir in sorted(p for p in root.iterdir() if p.is_dir()):
                skill_md = sdir / "SKILL.md"
                if not skill_md.is_file():
                    continue
                fm = _read_frontmatter_only(skill_md)
                name = fm.get("name", sdir.name).strip()
                headers[name] = SkillHeader(
                    name=name,
                    description=fm.get("description", "").strip(),
                    skill_dir=sdir,
                )
        self._headers = headers
        return dict(headers)

    def load_body(self, skill_name: str) -> SkillDocument:
        if skill_name in self._bodies:
            return self._bodies[skill_name]
        headers = self.list_headers()
        if skill_name not in headers:
            raise KeyError(f"Skill {skill_name!r} not found in workspace skills")
        hdr = headers[skill_name]
        raw = (hdr.skill_dir / "SKILL.md").read_text(encoding="utf-8").replace("\r\n", "\n")
        close_idx = raw.find("\n---\n", 4)
        body = raw[close_idx + 5 :] if close_idx != -1 else raw
        refs = tuple(
            dict.fromkeys(
                t.strip().split("#", 1)[0].split(" ", 1)[0]
                for t in _MD_LINK_RE.findall(body)
                if t.strip() and not t.strip().startswith(("http://", "https://", "mailto:"))
            )
        )
        doc = SkillDocument(header=hdr, body=body, reference_paths=refs)
        self._bodies[skill_name] = doc
        return doc

    def load_reference(self, skill_name: str, relative_path: str) -> str:
        doc = self.load_body(skill_name)
        skill_root = doc.header.skill_dir.resolve()
        target = (skill_root / relative_path).resolve()
        try:
            target.relative_to(skill_root)
        except ValueError as exc:
            raise RefoldConfigError(
                f"Reference {relative_path!r} escapes skill root for {skill_name!r}"
            ) from exc
        if not target.is_file():
            raise FileNotFoundError(f"Reference not found: {relative_path!r}")
        return target.read_text(encoding="utf-8")

    def probe_cli_help(self, cli_name: str) -> CliStatus:
        if cli_name not in set(self._cfg.cli_registry):
            raise RefoldConfigError(f"CLI {cli_name!r} not declared in cli_registry")
        binary = shutil.which(cli_name)
        if binary is None:
            return CliStatus(cli_name, "UNVERIFIED", 127, None, "binary not found in PATH")
        try:
            proc = subprocess.run(
                [binary, "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=self._cfg.cli_help_timeout_seconds,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return CliStatus(cli_name, "BLOCKED", 124, binary, "help command timed out")
        out = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
        line = out.splitlines()[0][:140] if out else ""
        if proc.returncode == 0:
            return CliStatus(cli_name, "VERIFIED", 0, binary, line or "ok")
        return CliStatus(cli_name, "BLOCKED", proc.returncode, binary, line or "non-zero exit")
