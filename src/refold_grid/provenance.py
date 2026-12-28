"""Externalized provenance & structured evidence citation validator.

Loads rules strictly from `config/provenance.schema.json` and
`config/provenance_policy.json`. Rejects ungrounded claims, malformed accession
or SHA256 identifiers, and `VERIFIED` claims backed by `UNVERIFIED`/`BLOCKED`
sources or below-threshold confidence.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import resolve_workspace_root
from .errors import ProvenanceValidationError, RefoldConfigError


@dataclass(frozen=True)
class EvidenceRef:
    source_type: str
    identifier: str
    locator: str
    source_status: str
    revision_or_sha256: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source_type": self.source_type,
            "identifier": self.identifier,
            "locator": self.locator,
            "source_status": self.source_status,
        }
        if self.revision_or_sha256:
            out["revision_or_sha256"] = self.revision_or_sha256
        return out


@dataclass(frozen=True)
class ProvenanceClaim:
    claim_id: str
    statement: str
    verification_status: str
    confidence: float
    evidence_refs: tuple[EvidenceRef, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_id": self.claim_id,
            "statement": self.statement,
            "verification_status": self.verification_status,
            "confidence": self.confidence,
            "evidence_refs": [ref.to_dict() for ref in self.evidence_refs],
        }


@dataclass(frozen=True)
class ClaimEnvelope:
    interaction_summary: str
    claims: tuple[ProvenanceClaim, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "interaction_summary": self.interaction_summary,
            "claims": [c.to_dict() for c in self.claims],
        }


class ProvenanceValidator:
    """Validates claim envelopes against externalized JSON schema and policy."""

    def __init__(
        self,
        *,
        schema: Mapping[str, Any],
        policy: Mapping[str, Any],
    ) -> None:
        self._schema = dict(schema)
        self._min_refs = int(policy["min_evidence_refs_per_claim"])
        self._verified_min_conf = float(policy["verified_min_confidence"])
        self._require_all_refs_verified = bool(policy["require_all_refs_verified_for_verified_claim"])
        self._patterns: dict[str, re.Pattern[str]] = {
            str(src): re.compile(str(pat))
            for src, pat in policy["identifier_patterns_by_source_type"].items()
        }

        defs = schema.get("$defs", {})
        claim_props = defs.get("claim", {}).get("properties", {})
        ref_props = defs.get("evidence_ref", {}).get("properties", {})
        self._claim_id_re = re.compile(str(claim_props["claim_id"]["pattern"]))
        self._min_statement_len = int(claim_props["statement"]["minLength"])
        self._allowed_statuses = frozenset(str(x) for x in claim_props["verification_status"]["enum"])
        self._allowed_source_types = frozenset(str(x) for x in ref_props["source_type"]["enum"])

    @classmethod
    def from_workspace(
        cls,
        *,
        workspace_root: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> ProvenanceValidator:
        source = os.environ if env is None else env
        root = resolve_workspace_root(workspace_root)
        schema_rel = source.get("REFOLD_PROVENANCE_SCHEMA_PATH", "config/provenance.schema.json").strip()
        policy_rel = source.get("REFOLD_PROVENANCE_POLICY_PATH", "config/provenance_policy.json").strip()
        schema_path = (root / schema_rel).resolve()
        policy_path = (root / policy_rel).resolve()

        if not schema_path.is_file():
            raise RefoldConfigError(f"Provenance schema not found: {schema_path}")
        if not policy_path.is_file():
            raise RefoldConfigError(f"Provenance policy not found: {policy_path}")

        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        policy = json.loads(policy_path.read_text(encoding="utf-8"))
        return cls(schema=schema, policy=policy)

    def build_polymorphic_response_format(self) -> dict[str, Any]:
        """Build Interactions API polymorphic `response_format` from externalized schema."""
        return {
            "type": "text",
            "mime_type": "application/json",
            "schema": dict(self._schema),
        }

    def validate_envelope(self, raw_payload: Mapping[str, Any] | str) -> ClaimEnvelope:
        """Validate a raw JSON string or mapping into a strongly typed `ClaimEnvelope`."""
        if isinstance(raw_payload, str):
            try:
                parsed = json.loads(raw_payload)
            except json.JSONDecodeError as exc:
                raise ProvenanceValidationError(f"Invalid JSON claim envelope: {exc}") from exc
        else:
            parsed = raw_payload

        if not isinstance(parsed, Mapping):
            raise ProvenanceValidationError("Claim envelope must be a JSON object")

        extra_top = set(parsed.keys()) - {"interaction_summary", "claims"}
        if extra_top:
            raise ProvenanceValidationError(f"Unexpected top-level keys in envelope: {sorted(extra_top)}")

        summary = parsed.get("interaction_summary")
        if not isinstance(summary, str) or not summary.strip():
            raise ProvenanceValidationError("interaction_summary must be a non-empty string")

        raw_claims = parsed.get("claims")
        if not isinstance(raw_claims, list) or not raw_claims:
            raise ProvenanceValidationError("Envelope must contain at least one structured claim")

        claims = tuple(self._validate_claim(item, index=i) for i, item in enumerate(raw_claims))
        return ClaimEnvelope(interaction_summary=summary.strip(), claims=claims)

    def _validate_claim(self, item: Any, *, index: int) -> ProvenanceClaim:
        if not isinstance(item, Mapping):
            raise ProvenanceValidationError(f"claims[{index}] must be an object")

        allowed_keys = {"claim_id", "statement", "verification_status", "confidence", "evidence_refs"}
        extra = set(item.keys()) - allowed_keys
        if extra:
            raise ProvenanceValidationError(f"claims[{index}] has unexpected keys: {sorted(extra)}")

        claim_id = str(item.get("claim_id", "")).strip()
        if not self._claim_id_re.match(claim_id):
            raise ProvenanceValidationError(f"claims[{index}]: invalid claim_id {claim_id!r}")

        statement = str(item.get("statement", "")).strip()
        if len(statement) < self._min_statement_len:
            raise ProvenanceValidationError(f"claims[{index}] ({claim_id}): statement too short")

        status = str(item.get("verification_status", "")).strip()
        if status not in self._allowed_statuses:
            raise ProvenanceValidationError(
                f"claims[{index}] ({claim_id}): invalid verification_status {status!r}"
            )

        raw_conf = item.get("confidence")
        if isinstance(raw_conf, bool) or not isinstance(raw_conf, (int, float)):
            raise ProvenanceValidationError(f"claims[{index}] ({claim_id}): confidence must be numeric")
        confidence = float(raw_conf)
        if confidence < 0.0 or confidence > 1.0:
            raise ProvenanceValidationError(
                f"claims[{index}] ({claim_id}): confidence {confidence} outside [0.0, 1.0]"
            )

        raw_refs = item.get("evidence_refs")
        if not isinstance(raw_refs, list) or len(raw_refs) < self._min_refs:
            raise ProvenanceValidationError(
                f"claims[{index}] ({claim_id}): requires >= {self._min_refs} evidence_refs"
            )

        refs = tuple(self._validate_ref(r, claim_id=claim_id, ref_idx=j) for j, r in enumerate(raw_refs))

        if status == "VERIFIED":
            if confidence < self._verified_min_conf:
                raise ProvenanceValidationError(
                    f"claims[{index}] ({claim_id}): VERIFIED status requires confidence >= "
                    f"{self._verified_min_conf}, got {confidence}"
                )
            if self._require_all_refs_verified and any(r.source_status != "VERIFIED" for r in refs):
                raise ProvenanceValidationError(
                    f"claims[{index}] ({claim_id}): VERIFIED claim cannot cite UNVERIFIED/BLOCKED sources"
                )

        return ProvenanceClaim(
            claim_id=claim_id,
            statement=statement,
            verification_status=status,
            confidence=confidence,
            evidence_refs=refs,
        )

    def _validate_ref(self, raw: Any, *, claim_id: str, ref_idx: int) -> EvidenceRef:
        if not isinstance(raw, Mapping):
            raise ProvenanceValidationError(f"{claim_id}.evidence_refs[{ref_idx}] must be an object")

        allowed_keys = {"source_type", "identifier", "locator", "source_status", "revision_or_sha256"}
        extra = set(raw.keys()) - allowed_keys
        if extra:
            raise ProvenanceValidationError(
                f"{claim_id}.evidence_refs[{ref_idx}] has unexpected keys: {sorted(extra)}"
            )

        src_type = str(raw.get("source_type", "")).strip()
        if src_type not in self._allowed_source_types:
            raise ProvenanceValidationError(
                f"{claim_id}.evidence_refs[{ref_idx}]: unsupported source_type {src_type!r}"
            )

        identifier = str(raw.get("identifier", "")).strip()
        pattern = self._patterns.get(src_type)
        if not identifier or (pattern is not None and not pattern.fullmatch(identifier)):
            raise ProvenanceValidationError(
                f"{claim_id}.evidence_refs[{ref_idx}]: identifier {identifier!r} invalid for {src_type!r}"
            )

        locator = str(raw.get("locator", "")).strip()
        if not locator:
            raise ProvenanceValidationError(f"{claim_id}.evidence_refs[{ref_idx}]: empty locator")

        src_status = str(raw.get("source_status", "")).strip()
        if src_status not in self._allowed_statuses:
            raise ProvenanceValidationError(
                f"{claim_id}.evidence_refs[{ref_idx}]: invalid source_status {src_status!r}"
            )

        rev = raw.get("revision_or_sha256")
        rev_str = str(rev).strip() if rev is not None and str(rev).strip() else None
        return EvidenceRef(
            source_type=src_type,
            identifier=identifier,
            locator=locator,
            source_status=src_status,
            revision_or_sha256=rev_str,
        )
