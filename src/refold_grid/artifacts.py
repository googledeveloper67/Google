"""Versioned run directory & non-overlapping per-stage artifact ownership guard."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import ArtifactOwnershipError, RefoldConfigError

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,63}$")


@dataclass(frozen=True)
class RecordedArtifact:
    stage_name: str
    agent_role: str
    filename: str
    sha256: str
    size_bytes: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage_name": self.stage_name,
            "agent_role": self.agent_role,
            "filename": self.filename,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
        }


class ArtifactWorkspaceGuard:
    """Enforces strict non-overlapping file ownership across multi-agent stages."""

    def __init__(
        self,
        *,
        base_dir: Path,
        run_id: str,
        artifact_version: str,
        stage_ownership: Mapping[str, tuple[str, tuple[str, ...]]],
    ) -> None:
        if not _RUN_ID_RE.match(run_id):
            raise RefoldConfigError(f"Invalid run_id {run_id!r}")

        # Verify globally at init that NO two stages share an owned artifact filename.
        seen_owners: dict[str, str] = {}
        for stage_name, (_role, files) in stage_ownership.items():
            for fname in files:
                if "/" in fname or "\\" in fname or fname.startswith("."):
                    raise RefoldConfigError(
                        f"Stage {stage_name!r} artifact {fname!r} must be a flat relative filename"
                    )
                if fname in seen_owners:
                    raise ArtifactOwnershipError(
                        f"Overlapping artifact ownership for {fname!r} between "
                        f"{seen_owners[fname]!r} and {stage_name!r}"
                    )
                seen_owners[fname] = stage_name

        self.run_id = run_id
        self.artifact_version = artifact_version
        self.run_dir = (base_dir.resolve() / run_id / artifact_version).resolve()
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._ownership = {
            stage: (role, frozenset(files))
            for stage, (role, files) in stage_ownership.items()
        }
        self._written: dict[str, RecordedArtifact] = {}

    @property
    def recorded_artifacts(self) -> tuple[RecordedArtifact, ...]:
        return tuple(self._written.values())

    def _authorize(self, stage_name: str, agent_role: str, filename: str) -> Path:
        if stage_name not in self._ownership:
            raise ArtifactOwnershipError(f"Undeclared stage {stage_name!r}")
        expected_role, owned_files = self._ownership[stage_name]
        if agent_role != expected_role:
            raise ArtifactOwnershipError(
                f"Agent role {agent_role!r} cannot act as stage {stage_name!r} (expected {expected_role!r})"
            )
        if filename not in owned_files:
            raise ArtifactOwnershipError(
                f"Stage {stage_name!r} ({agent_role}) does not own artifact {filename!r}; "
                f"allowed: {sorted(owned_files)}"
            )
        if filename in self._written:
            raise ArtifactOwnershipError(
                f"Artifact {filename!r} was already written in run {self.run_id!r} (immutable)"
            )
        target = (self.run_dir / filename).resolve()
        try:
            target.relative_to(self.run_dir)
        except ValueError as exc:
            raise ArtifactOwnershipError(f"Artifact path {filename!r} escapes run_dir") from exc
        return target

    def write_bytes(
        self,
        *,
        stage_name: str,
        agent_role: str,
        filename: str,
        payload: bytes,
    ) -> RecordedArtifact:
        target = self._authorize(stage_name, agent_role, filename)
        target.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        rec = RecordedArtifact(
            stage_name=stage_name,
            agent_role=agent_role,
            filename=filename,
            sha256=digest,
            size_bytes=len(payload),
        )
        self._written[filename] = rec
        return rec

    def write_json(
        self,
        *,
        stage_name: str,
        agent_role: str,
        filename: str,
        data: Mapping[str, Any],
    ) -> RecordedArtifact:
        encoded = (json.dumps(data, indent=2, sort_keys=True) + "\n").encode("utf-8")
        return self.write_bytes(
            stage_name=stage_name,
            agent_role=agent_role,
            filename=filename,
            payload=encoded,
        )

    def write_csv(
        self,
        *,
        stage_name: str,
        agent_role: str,
        filename: str,
        columns: Sequence[str],
        rows: Sequence[Mapping[str, Any]],
    ) -> RecordedArtifact:
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=list(columns), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in columns})
        return self.write_bytes(
            stage_name=stage_name,
            agent_role=agent_role,
            filename=filename,
            payload=buf.getvalue().encode("utf-8"),
        )
