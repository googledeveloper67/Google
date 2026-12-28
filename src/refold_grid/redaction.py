"""Ingress/egress PII & secret redaction boundary driven by declarative config."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import RuntimeConfig, resolve_workspace_root
from .errors import RefoldConfigError


@dataclass(frozen=True)
class CompiledRedactionRule:
    rule_id: str
    category: str
    pattern: re.Pattern[str]
    replacement: str


@dataclass(frozen=True)
class ScrubResult:
    """Sanitized value paired with total count of redacted tokens/fields."""

    data: Any
    redacted_count: int


class BoundaryRedactor:
    """Scrubs secrets and PII at HTTP, SSE, and multimodal stream boundaries."""

    def __init__(
        self,
        *,
        rules: Sequence[CompiledRedactionRule],
        secret_key_substrings: Sequence[str],
        secret_replacement: str,
    ) -> None:
        self._rules = tuple(rules)
        self._key_markers = tuple(s.lower() for s in secret_key_substrings)
        self._secret_replacement = secret_replacement

    @classmethod
    def from_configs(
        cls,
        runtime_config: RuntimeConfig,
        *,
        env: Mapping[str, str] | None = None,
        workspace_root: Path | None = None,
    ) -> BoundaryRedactor:
        source = os.environ if env is None else env
        root = resolve_workspace_root(workspace_root or runtime_config.workspace_root)
        mm_rel = source.get("REFOLD_MULTIMODAL_CONFIG_PATH", "config/multimodal.json").strip()
        mm_path = (root / mm_rel).resolve()
        if not mm_path.is_file():
            raise RefoldConfigError(f"Multimodal config not found: {mm_path}")

        mm_cfg = json.loads(mm_path.read_text(encoding="utf-8"))
        red_cfg = mm_cfg["boundary_redaction"]
        sec_rep = str(red_cfg["secret_replacement"])
        pii_rep = str(red_cfg["pii_replacement"])

        compiled: list[CompiledRedactionRule] = []
        for item in red_cfg["patterns"]:
            cat = str(item["category"])
            rep = sec_rep if cat == "secret" else pii_rep
            compiled.append(
                CompiledRedactionRule(
                    rule_id=str(item["rule_id"]),
                    category=cat,
                    pattern=re.compile(str(item["regex"])),
                    replacement=rep,
                )
            )
        return cls(
            rules=compiled,
            secret_key_substrings=runtime_config.secret_key_substrings,
            secret_replacement=sec_rep,
        )

    def scrub_text(self, text: str) -> tuple[str, int]:
        """Scrub all configured secret and PII patterns from ``text``."""
        current = text
        total_hits = 0
        for rule in self._rules:
            current, count = rule.pattern.subn(rule.replacement, current)
            total_hits += count
        return current, total_hits

    def scrub_payload(self, value: Any) -> ScrubResult:
        """Recursively scrub strings, mappings, and sequences."""
        if isinstance(value, str):
            cleaned, hits = self.scrub_text(value)
            return ScrubResult(data=cleaned, redacted_count=hits)

        if isinstance(value, Mapping):
            out_dict: dict[str, Any] = {}
            total = 0
            for raw_k, raw_v in value.items():
                k_str = str(raw_k)
                k_low = k_str.lower()
                if any(marker in k_low for marker in self._key_markers):
                    out_dict[k_str] = self._secret_replacement
                    total += 1
                else:
                    sub = self.scrub_payload(raw_v)
                    out_dict[k_str] = sub.data
                    total += sub.redacted_count
            return ScrubResult(data=out_dict, redacted_count=total)

        if isinstance(value, (list, tuple)):
            out_list: list[Any] = []
            total = 0
            for item in value:
                sub = self.scrub_payload(item)
                out_list.append(sub.data)
                total += sub.redacted_count
            return ScrubResult(data=out_list, redacted_count=total)

        return ScrubResult(data=value, redacted_count=0)
