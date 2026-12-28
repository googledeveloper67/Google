"""Declarative & async adversarial falsification engine (`adversarial_falsification`).

Actively attempts to invalidate candidate designs (including seeded decoy/trap
fixtures) using externalized `config/falsification_rules.json` plus optional
async Interactions API critique (`background=True`), outputting structured
kill-reasons.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .errors import RefoldConfigError
from .interactions import CancellationToken
from .router import ModelRouter
from .surrogate import EvaluatedCandidate, _compare_numeric


@dataclass(frozen=True)
class KillReason:
    """Structured reason explaining why a candidate was falsified/killed."""

    kill_code: str
    rule_type: str
    rationale: str
    observed: Any
    threshold_or_pattern: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            "kill_code": self.kill_code,
            "rule_type": self.rule_type,
            "rationale": self.rationale,
            "observed": self.observed,
            "threshold_or_pattern": self.threshold_or_pattern,
        }


@dataclass(frozen=True)
class CandidateFalsificationVerdict:
    candidate_id: str
    pareto_rank: int
    disposition: str  # "SURVIVED" | "KILLED"
    kill_reasons: tuple[KillReason, ...]
    critic_interaction_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "pareto_rank": self.pareto_rank,
            "disposition": self.disposition,
            "kill_codes": [k.kill_code for k in self.kill_reasons],
            "kill_reasons": [k.to_dict() for k in self.kill_reasons],
            "critic_interaction_id": self.critic_interaction_id,
        }


@runtime_checkable
class AsyncAdversarialCritic(Protocol):
    """Optional async critic inspecting surviving candidates for hidden failure modes."""

    def critique(
        self,
        survivors: Sequence[EvaluatedCandidate],
        *,
        previous_interaction_id: str | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> tuple[Mapping[str, Sequence[KillReason]], str | None]: ...


class InteractionsAdversarialCritic:
    """Runs async (`background=True`) adversarial review via `ModelRouter`."""

    def __init__(
        self,
        router: ModelRouter,
        *,
        task_class: str,
        system_prompt: str,
    ) -> None:
        self._router = router
        self._task_class = task_class
        self._system_prompt = system_prompt

    def critique(
        self,
        survivors: Sequence[EvaluatedCandidate],
        *,
        previous_interaction_id: str | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> tuple[Mapping[str, Sequence[KillReason]], str | None]:
        if not survivors:
            return {}, None

        response_schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["verdicts"],
            "properties": {
                "verdicts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["candidate_id", "kill", "kill_code", "rationale"],
                        "properties": {
                            "candidate_id": {"type": "string"},
                            "kill": {"type": "boolean"},
                            "kill_code": {"type": "string"},
                            "rationale": {"type": "string"},
                        },
                    },
                }
            },
        }
        tier = self._router.resolve_tier_for_task(self._task_class)
        from .interactions import InteractionTurnRequest

        payload = json.dumps([s.to_pareto_row() for s in survivors], sort_keys=True)
        timeline = self._router._client.execute_turn(
            InteractionTurnRequest(
                model=tier.primary_model,
                user_input=f"Attempt to falsify these surviving Pareto candidates: {payload}",
                system_instruction=self._system_prompt,
                thinking_level=tier.thinking_level,
                max_output_tokens=tier.max_output_tokens,
                previous_interaction_id=previous_interaction_id,
                background=True,
                store=True,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": response_schema,
                },
            ),
            cancel_token=cancel_token,
        )
        extra_kills: dict[str, list[KillReason]] = {}
        if timeline.output_text:
            parsed = json.loads(timeline.output_text)
            for item in parsed.get("verdicts", []):
                if item.get("kill"):
                    cid = str(item["candidate_id"])
                    extra_kills.setdefault(cid, []).append(
                        KillReason(
                            kill_code=str(item.get("kill_code") or "KILL_ASYNC_CRITIC"),
                            rule_type="async_interactions_critic",
                            rationale=str(item.get("rationale") or "Flagged by async adversarial critic"),
                            observed="critic_kill=true",
                            threshold_or_pattern="async_rubric",
                        )
                    )
        return extra_kills, timeline.interaction_id


class AdversarialFalsifier:
    """Applies declarative kill rules + optional async critic to evaluated candidates."""

    def __init__(
        self,
        falsification_cfg: Mapping[str, Any],
        *,
        async_critic: AsyncAdversarialCritic | None = None,
    ) -> None:
        self._cfg = falsification_cfg
        self._max_rank = int(falsification_cfg["require_pareto_rank_max"])
        self._rules = tuple(falsification_cfg["kill_rules"])
        self._critic = async_critic

    def falsify(
        self,
        evaluated: Sequence[EvaluatedCandidate],
        *,
        previous_interaction_id: str | None = None,
        cancel_token: CancellationToken | None = None,
    ) -> dict[str, Any]:
        preliminary: dict[str, list[KillReason]] = {}
        rule_survivors: list[EvaluatedCandidate] = []

        for item in evaluated:
            reasons = self._apply_declarative_rules(item)
            if item.pareto_rank > self._max_rank:
                reasons.append(
                    KillReason(
                        kill_code="KILL_DOMINATED_PARETO_RANK",
                        rule_type="pareto_rank_ceiling",
                        rationale="Candidate is Pareto-dominated beyond configured rank threshold.",
                        observed=item.pareto_rank,
                        threshold_or_pattern=self._max_rank,
                    )
                )
            preliminary[item.descriptor.candidate_id] = reasons
            if not reasons:
                rule_survivors.append(item)

        critic_kills: Mapping[str, Sequence[KillReason]] = {}
        critic_interaction_id: str | None = None
        if self._critic is not None and rule_survivors:
            critic_kills, critic_interaction_id = self._critic.critique(
                rule_survivors,
                previous_interaction_id=previous_interaction_id,
                cancel_token=cancel_token,
            )

        verdicts: list[CandidateFalsificationVerdict] = []
        survived_ids: list[str] = []
        killed_ids: list[str] = []

        for item in evaluated:
            cid = item.descriptor.candidate_id
            combined = [*preliminary[cid], *critic_kills.get(cid, ())]
            disposition = "KILLED" if combined else "SURVIVED"
            if disposition == "SURVIVED":
                survived_ids.append(cid)
            else:
                killed_ids.append(cid)
            verdicts.append(
                CandidateFalsificationVerdict(
                    candidate_id=cid,
                    pareto_rank=item.pareto_rank,
                    disposition=disposition,
                    kill_reasons=tuple(combined),
                    critic_interaction_id=critic_interaction_id if cid in critic_kills or not preliminary[cid] else None,
                )
            )

        return {
            "schema_version": str(self._cfg["schema_version"]),
            "total_evaluated": len(evaluated),
            "survived_count": len(survived_ids),
            "killed_count": len(killed_ids),
            "survived_candidate_ids": survived_ids,
            "killed_candidate_ids": killed_ids,
            "critic_interaction_id": critic_interaction_id,
            "verdicts": [v.to_dict() for v in verdicts],
        }

    def _apply_declarative_rules(self, item: EvaluatedCandidate) -> list[KillReason]:
        desc = item.descriptor
        desc_map = desc.to_dict()
        reasons: list[KillReason] = []

        for rule in self._rules:
            code = str(rule["kill_code"])
            rtype = str(rule["rule_type"])
            rationale = str(rule["rationale"])

            if rtype == "failed_hard_invariant":
                if not item.invariants_passed:
                    reasons.append(
                        KillReason(
                            kill_code=code,
                            rule_type=rtype,
                            rationale=rationale,
                            observed=list(item.failed_hard_invariants),
                            threshold_or_pattern="0 failed hard invariants",
                        )
                    )
            elif rtype == "sequence_motif_regex":
                pat = str(rule["pattern"])
                match = re.search(pat, desc.sequence)
                if match:
                    reasons.append(
                        KillReason(
                            kill_code=code,
                            rule_type=rtype,
                            rationale=rationale,
                            observed=match.group(0),
                            threshold_or_pattern=pat,
                        )
                    )
            elif rtype == "unpaired_cysteine_in_oxidizing_env":
                cys_count = desc.sequence.count("C")
                max_unpaired = int(rule["max_unpaired_cysteines"])
                unpaired = (cys_count % 2) if desc.disulfide_paired else cys_count
                if desc.oxidizing_environment and unpaired > max_unpaired:
                    reasons.append(
                        KillReason(
                            kill_code=code,
                            rule_type=rtype,
                            rationale=rationale,
                            observed={"cysteine_count": cys_count, "unpaired": unpaired},
                            threshold_or_pattern=max_unpaired,
                        )
                    )
            elif rtype == "field_comparison":
                fname = str(rule["field"])
                op = str(rule["operator"])
                thresh = float(rule["threshold"])
                obs = float(desc_map[fname])
                if _compare_numeric(obs, op, thresh):
                    reasons.append(
                        KillReason(
                            kill_code=code,
                            rule_type=rtype,
                            rationale=rationale,
                            observed=obs,
                            threshold_or_pattern=f"{op} {thresh}",
                        )
                    )
            elif rtype == "require_verified_grounding":
                if desc.grounding_status != "VERIFIED":
                    reasons.append(
                        KillReason(
                            kill_code=code,
                            rule_type=rtype,
                            rationale=rationale,
                            observed=desc.grounding_status,
                            threshold_or_pattern="VERIFIED",
                        )
                    )
            else:
                raise RefoldConfigError(f"Unsupported falsification rule_type {rtype!r}")

        return reasons
