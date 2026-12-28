"""5-stage scientific hypothesis -> grounding -> surrogate compute -> falsification pipeline.

Enforces:
- Non-overlapping stage artifact ownership via `ArtifactWorkspaceGuard`
- Explicit per-stage wall-clock timeouts (`StageTimeoutError` or declarative
  `fallback_unverified` degradation)
- Pluggable grounding, descriptor, surrogate compute, and async falsification stages
- Deterministic SHA256 artifact chaining into `run_manifest.json`
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .artifacts import ArtifactWorkspaceGuard, RecordedArtifact
from .config import RuntimeConfig
from .errors import PipelineExecutionError, RefoldConfigError, StageTimeoutError
from .falsification import AdversarialFalsifier, AsyncAdversarialCritic, InteractionsAdversarialCritic
from .interactions import CancellationToken
from .provenance import ClaimEnvelope, ProvenanceValidator
from .router import ModelRouter
from .surrogate import (
    CandidateDescriptor,
    DeclarativeSurrogateRunner,
    ManagedInteractionsSandboxRunner,
    SurrogateComputeRunner,
)


@runtime_checkable
class GroundingStagePlugin(Protocol):
    def run_grounding(
        self,
        hypothesis: str,
        *,
        cancel_token: CancellationToken,
    ) -> tuple[ClaimEnvelope, str | None]: ...


@runtime_checkable
class DescriptorStagePlugin(Protocol):
    def extract_descriptors(
        self,
        hypothesis: str,
        grounding: Mapping[str, Any],
        *,
        previous_interaction_id: str | None,
        cancel_token: CancellationToken,
    ) -> tuple[Sequence[CandidateDescriptor], str | None]: ...


class InteractionsGroundingPlugin:
    """Literature/patent/accession grounding using configured `google_search` tools."""

    def __init__(
        self,
        router: ModelRouter,
        *,
        task_class: str,
        builtin_tools: Sequence[Mapping[str, Any]],
    ) -> None:
        self._router = router
        self._task_class = task_class
        self._tools = tuple(builtin_tools)

    def run_grounding(
        self,
        hypothesis: str,
        *,
        cancel_token: CancellationToken,
    ) -> tuple[ClaimEnvelope, str | None]:
        res = self._router.dispatch(
            task_class=self._task_class,
            user_input=f"Ground literature, patents, and database accessions for: {hypothesis}",
            system_instruction="Cite verified PDB/UniProt/AlphaFold/DOI identifiers in structured JSON.",
            require_provenance=True,
            tools=self._tools,
            cancel_token=cancel_token,
        )
        assert res.provenance is not None
        return res.provenance, res.timeline.interaction_id


@dataclass(frozen=True)
class PipelineRunSummary:
    run_id: str
    run_dir: Path
    status: str
    grounding_status: str
    total_candidates: int
    pareto_optimal_count: int
    survived_candidate_ids: tuple[str, ...]
    killed_candidate_ids: tuple[str, ...]
    artifacts: tuple[RecordedArtifact, ...]
    manifest_sha256: str


def _load_json_config(root: Path, env: Mapping[str, str], env_var: str, default_rel: str) -> dict[str, Any]:
    rel = env.get(env_var, default_rel).strip()
    path = (root / rel).resolve()
    if not path.is_file():
        raise RefoldConfigError(f"Config file not found for {env_var}: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _run_with_stage_timeout(
    stage_name: str,
    timeout_seconds: float,
    cancel_token: CancellationToken,
    fn: Callable[[], Any],
) -> Any:
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(fn)
    try:
        return future.result(timeout=timeout_seconds)
    except FuturesTimeoutError as exc:
        cancel_token.cancel()
        raise StageTimeoutError(
            f"Stage {stage_name!r} timed out after {timeout_seconds}s"
        ) from exc
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


class RefoldPipelineOrchestrator:
    """Coordinates the 5 non-overlapping stages of the ReFold-Grid scientific loop."""

    def __init__(
        self,
        runtime_config: RuntimeConfig,
        *,
        env: Mapping[str, str] | None = None,
        router: ModelRouter | None = None,
        provenance_validator: ProvenanceValidator | None = None,
        grounding_plugin: GroundingStagePlugin | None = None,
        descriptor_plugin: DescriptorStagePlugin | None = None,
        compute_runner: SurrogateComputeRunner | None = None,
        async_critic: AsyncAdversarialCritic | None = None,
    ) -> None:
        self._runtime = runtime_config
        self._env = os.environ if env is None else env
        root = runtime_config.workspace_root

        self._pipeline_cfg = _load_json_config(
            root, self._env, "REFOLD_PIPELINE_CONFIG_PATH", "config/pipeline.json"
        )
        self._invariants_cfg = _load_json_config(
            root, self._env, "REFOLD_INVARIANTS_CONFIG_PATH", "config/invariants.json"
        )
        self._falsification_cfg = _load_json_config(
            root, self._env, "REFOLD_FALSIFICATION_CONFIG_PATH", "config/falsification_rules.json"
        )
        self._provenance = (
            ProvenanceValidator.from_workspace(workspace_root=root, env=self._env)
            if provenance_validator is None
            else provenance_validator
        )
        self._router = router
        self._grounding_plugin = grounding_plugin
        self._descriptor_plugin = descriptor_plugin
        self._compute_runner = compute_runner
        self._async_critic = async_critic

    def _stage_enabled(self, stage_name: str) -> bool:
        spec = self._pipeline_cfg["stages"][stage_name]
        raw = self._env.get(spec["enabled_env_var"])
        if raw is None or not raw.strip():
            return bool(spec["default_enabled"])
        return raw.strip().lower() in {"true", "1", "yes"}

    def _stage_timeout(self, stage_name: str) -> float:
        spec = self._pipeline_cfg["stages"][stage_name]
        raw = self._env.get(spec["timeout_env_var"])
        if raw is None or not raw.strip():
            return float(spec["default_timeout_seconds"])
        val = float(raw.strip())
        if val <= 0:
            raise RefoldConfigError(f"Timeout for {stage_name!r} must be > 0")
        return val

    def execute_pipeline(
        self,
        *,
        run_id: str,
        hypothesis: str,
        artifacts_base_dir: Path,
        seeded_candidates: Sequence[Mapping[str, Any] | CandidateDescriptor] | None = None,
    ) -> PipelineRunSummary:
        stages_spec = self._pipeline_cfg["stages"]
        ownership = {
            sname: (str(spec["agent_role"]), tuple(str(x) for x in spec["owned_artifacts"]))
            for sname, spec in stages_spec.items()
        }
        guard = ArtifactWorkspaceGuard(
            base_dir=artifacts_base_dir,
            run_id=run_id,
            artifact_version=str(self._pipeline_cfg["artifact_version"]),
            stage_ownership=ownership,
        )

        stage_statuses: dict[str, str] = {}
        last_interaction_id: str | None = None

        # --- Stage 1: research_grounding ---
        s1_role = str(stages_spec["research_grounding"]["agent_role"])
        grounding_status = "UNVERIFIED"
        grounding_payload: dict[str, Any]
        if not self._stage_enabled("research_grounding"):
            stage_statuses["research_grounding"] = "SKIPPED"
            grounding_payload = {
                "status": "UNVERIFIED",
                "reason": "stage_disabled_by_config",
                "claims": [],
            }
        else:
            plugin = self._grounding_plugin
            if plugin is None and self._router is not None:
                plugin = InteractionsGroundingPlugin(
                    self._router,
                    task_class=str(stages_spec["research_grounding"]["task_class"]),
                    builtin_tools=stages_spec["research_grounding"].get("builtin_tools", []),
                )
            if plugin is None:
                stage_statuses["research_grounding"] = "UNVERIFIED"
                grounding_payload = {
                    "status": "UNVERIFIED",
                    "reason": "no_grounding_plugin_configured",
                    "claims": [],
                }
            else:
                tok1 = CancellationToken()
                try:
                    envelope, last_interaction_id = _run_with_stage_timeout(
                        "research_grounding",
                        self._stage_timeout("research_grounding"),
                        tok1,
                        lambda: plugin.run_grounding(hypothesis, cancel_token=tok1),
                    )
                    all_verified = all(
                        c.verification_status == "VERIFIED" for c in envelope.claims
                    )
                    grounding_status = "VERIFIED" if all_verified else "UNVERIFIED"
                    stage_statuses["research_grounding"] = grounding_status
                    grounding_payload = {
                        "status": grounding_status,
                        "interaction_id": last_interaction_id,
                        **envelope.to_dict(),
                    }
                except StageTimeoutError:
                    if stages_spec["research_grounding"]["on_timeout"] == "fallback_unverified":
                        grounding_status = "UNVERIFIED"
                        stage_statuses["research_grounding"] = "FALLBACK_UNVERIFIED_TIMEOUT"
                        grounding_payload = {
                            "status": "UNVERIFIED",
                            "reason": "stage_timeout_fallback",
                            "claims": [],
                        }
                    else:
                        raise

        guard.write_json(
            stage_name="research_grounding",
            agent_role=s1_role,
            filename="grounding.json",
            data=grounding_payload,
        )

        # --- Stage 2: descriptor_extraction ---
        s2_role = str(stages_spec["descriptor_extraction"]["agent_role"])
        tok2 = CancellationToken()
        if self._descriptor_plugin is not None:
            extracted, next_id = _run_with_stage_timeout(
                "descriptor_extraction",
                self._stage_timeout("descriptor_extraction"),
                tok2,
                lambda: self._descriptor_plugin.extract_descriptors(
                    hypothesis,
                    grounding_payload,
                    previous_interaction_id=last_interaction_id,
                    cancel_token=tok2,
                ),
            )
            if next_id:
                last_interaction_id = next_id
            candidates = list(extracted)
        elif seeded_candidates is not None:
            candidates = [
                c if isinstance(c, CandidateDescriptor) else CandidateDescriptor.from_mapping(c)
                for c in seeded_candidates
            ]
        else:
            raise PipelineExecutionError(
                "descriptor_extraction requires either descriptor_plugin or seeded_candidates"
            )

        # Propagate degraded grounding status to candidates that did not fail earlier
        if grounding_status != "VERIFIED":
            candidates = [
                CandidateDescriptor(
                    **{**c.to_dict(), "grounding_status": grounding_status}
                )
                for c in candidates
            ]

        stage_statuses["descriptor_extraction"] = "VERIFIED"
        guard.write_json(
            stage_name="descriptor_extraction",
            agent_role=s2_role,
            filename="descriptors.json",
            data={
                "candidate_count": len(candidates),
                "previous_interaction_id": last_interaction_id,
                "candidates": [c.to_dict() for c in candidates],
            },
        )

        # --- Stage 3: sandboxed_compute ---
        s3_role = str(stages_spec["sandboxed_compute"]["agent_role"])
        sc_cfg = self._pipeline_cfg["surrogate_compute"]
        runner = self._compute_runner
        if runner is None:
            mode = self._env.get(
                sc_cfg["runner_mode_env_var"], sc_cfg["default_runner_mode"]
            ).strip()
            if mode not in set(sc_cfg["allowed_runner_modes"]):
                raise RefoldConfigError(f"Unsupported surrogate runner mode {mode!r}")
            if mode == "managed_interactions_sandbox":
                if self._router is None:
                    raise PipelineExecutionError(
                        "managed_interactions_sandbox requires a configured ModelRouter"
                    )
                runner = ManagedInteractionsSandboxRunner(
                    self._router,
                    task_class=str(stages_spec["sandboxed_compute"]["task_class"]),
                    builtin_tools=stages_spec["sandboxed_compute"].get("builtin_tools", []),
                )
            else:
                runner = DeclarativeSurrogateRunner()

        tok3 = CancellationToken()
        compute_out = _run_with_stage_timeout(
            "sandboxed_compute",
            self._stage_timeout("sandboxed_compute"),
            tok3,
            lambda: runner.execute(
                candidates,
                pipeline_cfg=self._pipeline_cfg,
                invariants_cfg=self._invariants_cfg,
            ),
        )
        stage_statuses["sandboxed_compute"] = "VERIFIED"

        csv_columns = list(sc_cfg["pareto_csv_columns"])
        pareto_rows = [e.to_pareto_row() for e in compute_out.evaluated]
        csv_rec = guard.write_csv(
            stage_name="sandboxed_compute",
            agent_role=s3_role,
            filename="pareto_front.csv",
            columns=csv_columns,
            rows=pareto_rows,
        )
        json_rec = guard.write_json(
            stage_name="sandboxed_compute",
            agent_role=s3_role,
            filename="pareto_front.json",
            data={
                "schema_version": str(self._pipeline_cfg["schema_version"]),
                "objectives": sc_cfg["objectives"],
                "candidates": pareto_rows,
            },
        )
        inv_rec = guard.write_json(
            stage_name="sandboxed_compute",
            agent_role=s3_role,
            filename="invariants_log.json",
            data={
                "schema_version": str(self._invariants_cfg["schema_version"]),
                "candidates": [
                    {
                        "candidate_id": e.descriptor.candidate_id,
                        "invariants_passed": e.invariants_passed,
                        "failed_hard_invariants": list(e.failed_hard_invariants),
                        "checks": [chk.to_dict() for chk in e.invariant_checks],
                    }
                    for e in compute_out.evaluated
                ],
            },
        )
        guard.write_json(
            stage_name="sandboxed_compute",
            agent_role=s3_role,
            filename="compute_manifest.json",
            data={
                "runner_mode": compute_out.runner_mode,
                "execution_ms": compute_out.execution_ms,
                "config_sha256": compute_out.config_sha256,
                "input_sha256": compute_out.input_sha256,
                "outputs": {
                    "pareto_front.csv": csv_rec.sha256,
                    "pareto_front.json": json_rec.sha256,
                    "invariants_log.json": inv_rec.sha256,
                },
            },
        )

        # --- Stage 4: adversarial_falsification ---
        s4_role = str(stages_spec["adversarial_falsification"]["agent_role"])
        critic = self._async_critic
        if critic is None and self._router is not None and self._falsification_cfg.get("require_async_critic_when_enabled"):
            critic = InteractionsAdversarialCritic(
                self._router,
                task_class=str(stages_spec["adversarial_falsification"]["task_class"]),
                system_prompt=str(self._falsification_cfg["adversarial_system_prompt"]),
            )
        falsifier = AdversarialFalsifier(self._falsification_cfg, async_critic=critic)
        tok4 = CancellationToken()
        falsification_report = _run_with_stage_timeout(
            "adversarial_falsification",
            self._stage_timeout("adversarial_falsification"),
            tok4,
            lambda: falsifier.falsify(
                compute_out.evaluated,
                previous_interaction_id=last_interaction_id,
                cancel_token=tok4,
            ),
        )
        stage_statuses["adversarial_falsification"] = "VERIFIED"
        guard.write_json(
            stage_name="adversarial_falsification",
            agent_role=s4_role,
            filename="falsification_report.json",
            data=falsification_report,
        )

        # --- Stage 5: verification_seal ---
        s5_role = str(stages_spec["verification_seal"]["agent_role"])
        upstream_chain = hashlib.sha256(
            json.dumps(
                [a.to_dict() for a in guard.recorded_artifacts], sort_keys=True
            ).encode("utf-8")
        ).hexdigest()
        stage_statuses["verification_seal"] = "VERIFIED"

        survived = tuple(str(x) for x in falsification_report["survived_candidate_ids"])
        killed = tuple(str(x) for x in falsification_report["killed_candidate_ids"])
        pareto_opt_count = sum(1 for e in compute_out.evaluated if e.is_pareto_optimal)

        manifest_rec = guard.write_json(
            stage_name="verification_seal",
            agent_role=s5_role,
            filename="run_manifest.json",
            data={
                "run_id": run_id,
                "artifact_version": str(self._pipeline_cfg["artifact_version"]),
                "hypothesis_sha256": hashlib.sha256(hypothesis.encode("utf-8")).hexdigest(),
                "stage_statuses": stage_statuses,
                "upstream_artifacts_chain_sha256": upstream_chain,
                "upstream_artifacts": [a.to_dict() for a in guard.recorded_artifacts],
                "summary": {
                    "grounding_status": grounding_status,
                    "total_candidates": len(compute_out.evaluated),
                    "pareto_optimal_count": pareto_opt_count,
                    "survived_candidate_ids": list(survived),
                    "killed_candidate_ids": list(killed),
                },
            },
        )

        return PipelineRunSummary(
            run_id=run_id,
            run_dir=guard.run_dir,
            status="COMPLETED",
            grounding_status=grounding_status,
            total_candidates=len(compute_out.evaluated),
            pareto_optimal_count=pareto_opt_count,
            survived_candidate_ids=survived,
            killed_candidate_ids=killed,
            artifacts=guard.recorded_artifacts,
            manifest_sha256=manifest_rec.sha256,
        )
