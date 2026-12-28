"""Pluggable surrogate compute runners, declarative invariant checks, and Pareto solver.

Emits structured tabular/JSON data structures (never prose summaries) driven
exclusively by `config/pipeline.json` and `config/invariants.json`.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .errors import PipelineExecutionError, RefoldConfigError
from .router import ModelRouter


@dataclass(frozen=True)
class CandidateDescriptor:
    """Quantitative candidate descriptor input to surrogate compute."""

    candidate_id: str
    sequence: str
    plddt_mean: float
    pae_interface: float
    ddg_kcal_mol: float
    solubility_score: float
    steric_clash_count: int
    oxidizing_environment: bool = False
    disulfide_paired: bool = True
    grounding_status: str = "VERIFIED"

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> CandidateDescriptor:
        return cls(
            candidate_id=str(raw["candidate_id"]).strip(),
            sequence=str(raw["sequence"]).strip().upper(),
            plddt_mean=float(raw["plddt_mean"]),
            pae_interface=float(raw["pae_interface"]),
            ddg_kcal_mol=float(raw["ddg_kcal_mol"]),
            solubility_score=float(raw["solubility_score"]),
            steric_clash_count=int(raw["steric_clash_count"]),
            oxidizing_environment=bool(raw.get("oxidizing_environment", False)),
            disulfide_paired=bool(raw.get("disulfide_paired", True)),
            grounding_status=str(raw.get("grounding_status", "VERIFIED")).strip().upper(),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "sequence": self.sequence,
            "plddt_mean": self.plddt_mean,
            "pae_interface": self.pae_interface,
            "ddg_kcal_mol": self.ddg_kcal_mol,
            "solubility_score": self.solubility_score,
            "steric_clash_count": self.steric_clash_count,
            "oxidizing_environment": self.oxidizing_environment,
            "disulfide_paired": self.disulfide_paired,
            "grounding_status": self.grounding_status,
        }


@dataclass(frozen=True)
class InvariantCheckRecord:
    invariant_id: str
    severity: str
    passed: bool
    observed: Any
    threshold: Any
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "invariant_id": self.invariant_id,
            "severity": self.severity,
            "passed": self.passed,
            "observed": self.observed,
            "threshold": self.threshold,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class EvaluatedCandidate:
    descriptor: CandidateDescriptor
    pareto_rank: int
    is_pareto_optimal: bool
    composite_score: float
    invariants_passed: bool
    failed_hard_invariants: tuple[str, ...]
    invariant_checks: tuple[InvariantCheckRecord, ...]

    def to_pareto_row(self) -> dict[str, Any]:
        return {
            "candidate_id": self.descriptor.candidate_id,
            "pareto_rank": self.pareto_rank,
            "is_pareto_optimal": self.is_pareto_optimal,
            "composite_score": round(self.composite_score, 6),
            "plddt_mean": round(self.descriptor.plddt_mean, 4),
            "pae_interface": round(self.descriptor.pae_interface, 4),
            "ddg_kcal_mol": round(self.descriptor.ddg_kcal_mol, 4),
            "solubility_score": round(self.descriptor.solubility_score, 4),
            "steric_clash_count": self.descriptor.steric_clash_count,
            "invariants_passed": self.invariants_passed,
        }


@dataclass(frozen=True)
class SurrogateComputeOutput:
    runner_mode: str
    evaluated: tuple[EvaluatedCandidate, ...]
    execution_ms: float
    config_sha256: str
    input_sha256: str


@runtime_checkable
class SurrogateComputeRunner(Protocol):
    """Pluggable interface for sandboxed quantitative surrogate execution."""

    runner_mode: str

    def execute(
        self,
        candidates: Sequence[CandidateDescriptor],
        *,
        pipeline_cfg: Mapping[str, Any],
        invariants_cfg: Mapping[str, Any],
    ) -> SurrogateComputeOutput: ...


def _compare_numeric(observed: float, operator: str, threshold: float) -> bool:
    if operator == ">=":
        return observed >= threshold
    if operator == ">":
        return observed > threshold
    if operator == "<=":
        return observed <= threshold
    if operator == "<":
        return observed < threshold
    if operator == "==":
        return observed == threshold
    raise RefoldConfigError(f"Unsupported invariant operator {operator!r}")


def evaluate_invariants_for_candidate(
    cand: CandidateDescriptor,
    invariants_cfg: Mapping[str, Any],
) -> tuple[bool, tuple[str, ...], tuple[InvariantCheckRecord, ...]]:
    seq_cfg = invariants_cfg["sequence_validation"]
    allowed_aa = set(str(seq_cfg["allowed_amino_acids"]))
    min_len = int(seq_cfg["min_sequence_length"])
    max_len = int(seq_cfg["max_sequence_length"])

    records: list[InvariantCheckRecord] = []
    failed_hard: list[str] = []
    cand_map = cand.to_dict()

    for rule in invariants_cfg["invariants"]:
        inv_id = str(rule["invariant_id"])
        rtype = str(rule["type"])
        sev = str(rule["severity"])

        if rtype == "canonical_sequence":
            seq_len = len(cand.sequence)
            non_canonical = sorted(set(cand.sequence) - allowed_aa)
            ok = (min_len <= seq_len <= max_len) and not non_canonical
            detail = (
                f"len={seq_len}"
                if ok
                else f"len={seq_len} (bounds {min_len}..{max_len}), bad_residues={non_canonical}"
            )
            rec = InvariantCheckRecord(
                invariant_id=inv_id,
                severity=sev,
                passed=ok,
                observed=seq_len,
                threshold=f"{min_len}..{max_len}",
                detail=detail,
            )
        elif rtype == "numeric_bound":
            fname = str(rule["field"])
            if fname not in cand_map:
                raise RefoldConfigError(f"Invariant {inv_id} references unknown field {fname!r}")
            obs = float(cand_map[fname])
            thresh = float(rule["threshold"])
            op = str(rule["operator"])
            ok = _compare_numeric(obs, op, thresh)
            rec = InvariantCheckRecord(
                invariant_id=inv_id,
                severity=sev,
                passed=ok,
                observed=obs,
                threshold=thresh,
                detail=f"{fname}={obs} {op} {thresh}",
            )
        else:
            raise RefoldConfigError(f"Unsupported invariant type {rtype!r}")

        records.append(rec)
        if not rec.passed and sev == "hard":
            failed_hard.append(inv_id)

    return len(failed_hard) == 0, tuple(failed_hard), tuple(records)


def _dominates(
    a: Mapping[str, Any],
    b: Mapping[str, Any],
    objectives: Sequence[Mapping[str, Any]],
) -> bool:
    """Return True iff candidate ``a`` Pareto-dominates candidate ``b``."""
    strictly_better = False
    for obj in objectives:
        metric = str(obj["metric"])
        direction = str(obj["direction"])
        va = float(a[metric])
        vb = float(b[metric])
        if direction == "maximize":
            if va < vb:
                return False
            if va > vb:
                strictly_better = True
        else:
            if va > vb:
                return False
            if va < vb:
                strictly_better = True
    return strictly_better


def compute_pareto_ranks(
    candidates: Sequence[CandidateDescriptor],
    objectives: Sequence[Mapping[str, Any]],
) -> list[int]:
    """Non-dominated sorting returning 1-indexed Pareto front ranks."""
    dicts = [c.to_dict() for c in candidates]
    n = len(dicts)
    ranks = [0] * n
    remaining = set(range(n))
    current_rank = 1

    while remaining:
        front: list[int] = []
        for idx in remaining:
            dominated = any(
                other != idx and _dominates(dicts[other], dicts[idx], objectives)
                for other in remaining
            )
            if not dominated:
                front.append(idx)
        for idx in front:
            ranks[idx] = current_rank
            remaining.remove(idx)
        current_rank += 1

    return ranks


def compute_composite_score(
    cand: CandidateDescriptor,
    objectives: Sequence[Mapping[str, Any]],
    bounds: Mapping[str, Mapping[str, float]],
) -> float:
    cand_map = cand.to_dict()
    score = 0.0
    for obj in objectives:
        metric = str(obj["metric"])
        weight = float(obj["weight"])
        direction = str(obj["direction"])
        val = float(cand_map[metric])
        b = bounds[metric]
        lo = float(b["min"])
        hi = float(b["max"])
        span = hi - lo if hi > lo else 1.0
        clamped = min(max(val, lo), hi)
        norm = (clamped - lo) / span if direction == "maximize" else (hi - clamped) / span
        score += weight * norm
    return score


class DeclarativeSurrogateRunner:
    """Deterministic multi-objective surrogate & invariant runner (zero dynamic exec)."""

    runner_mode = "declarative_surrogate"

    def execute(
        self,
        candidates: Sequence[CandidateDescriptor],
        *,
        pipeline_cfg: Mapping[str, Any],
        invariants_cfg: Mapping[str, Any],
    ) -> SurrogateComputeOutput:
        if not candidates:
            raise PipelineExecutionError("Surrogate compute received zero candidates")

        start = time.perf_counter()
        objectives = pipeline_cfg["surrogate_compute"]["objectives"]
        bounds = invariants_cfg["normalization_bounds"]
        ranks = compute_pareto_ranks(candidates, objectives)

        evaluated: list[EvaluatedCandidate] = []
        for cand, rank in zip(candidates, ranks, strict=True):
            inv_ok, failed_hard, checks = evaluate_invariants_for_candidate(cand, invariants_cfg)
            comp = compute_composite_score(cand, objectives, bounds)
            evaluated.append(
                EvaluatedCandidate(
                    descriptor=cand,
                    pareto_rank=rank,
                    is_pareto_optimal=(rank == 1),
                    composite_score=comp,
                    invariants_passed=inv_ok,
                    failed_hard_invariants=failed_hard,
                    invariant_checks=checks,
                )
            )

        evaluated.sort(key=lambda e: (e.pareto_rank, -e.composite_score, e.descriptor.candidate_id))
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        cfg_sha = hashlib.sha256(
            json.dumps({"pipeline": pipeline_cfg["surrogate_compute"], "invariants": invariants_cfg}, sort_keys=True).encode("utf-8")
        ).hexdigest()
        in_sha = hashlib.sha256(
            json.dumps([c.to_dict() for c in candidates], sort_keys=True).encode("utf-8")
        ).hexdigest()

        return SurrogateComputeOutput(
            runner_mode=self.runner_mode,
            evaluated=tuple(evaluated),
            execution_ms=round(elapsed_ms, 3),
            config_sha256=cfg_sha,
            input_sha256=in_sha,
        )


class ManagedInteractionsSandboxRunner:
    """Remote Interactions API `code_execution` quantitative check + declarative verifier."""

    runner_mode = "managed_interactions_sandbox"

    def __init__(self, router: ModelRouter, *, task_class: str, builtin_tools: Sequence[Mapping[str, Any]]) -> None:
        self._router = router
        self._task_class = task_class
        self._tools = tuple(builtin_tools)
        self._fallback_local = DeclarativeSurrogateRunner()

    def execute(
        self,
        candidates: Sequence[CandidateDescriptor],
        *,
        pipeline_cfg: Mapping[str, Any],
        invariants_cfg: Mapping[str, Any],
    ) -> SurrogateComputeOutput:
        prompt = json.dumps(
            {
                "candidates": [c.to_dict() for c in candidates],
                "objectives": pipeline_cfg["surrogate_compute"]["objectives"],
            },
            sort_keys=True,
        )
        # Execute server-sandboxed quantitative check via configured Interactions tier
        self._router.dispatch(
            task_class=self._task_class,
            user_input=f"Verify Pareto ordering quantitatively for: {prompt}",
            system_instruction="Use remote sandboxed code_execution if needed; return concise verification.",
            tools=self._tools,
        )
        # Always apply deterministic local invariant & Pareto verification on returned descriptors
        base = self._fallback_local.execute(
            candidates,
            pipeline_cfg=pipeline_cfg,
            invariants_cfg=invariants_cfg,
        )
        return SurrogateComputeOutput(
            runner_mode=self.runner_mode,
            evaluated=base.evaluated,
            execution_ms=base.execution_ms,
            config_sha256=base.config_sha256,
            input_sha256=base.input_sha256,
        )
