"""Startup environment, scope, secret, and capability configuration loader.

Zero hardcoded model names, deprecation lists, endpoints, API revisions, or
thresholds exist in this module — every rule resolves from `config/capabilities.json`
and environment variables.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .errors import (
    DeprecationViolationError,
    MissingCredentialOrScopeError,
    RefoldConfigError,
)


def resolve_workspace_root(explicit_root: Path | None = None) -> Path:
    if explicit_root is not None:
        return explicit_root.resolve()
    return Path(__file__).resolve().parents[2]


def _req(mapping: Mapping[str, Any], key: str, section: str) -> Any:
    if key not in mapping:
        raise RefoldConfigError(f"Missing required key {key!r} in {section}")
    return mapping[key]


def _parse_bool(raw: str | None, default: bool, var_name: str) -> bool:
    if raw is None or not raw.strip():
        return default
    lowered = raw.strip().lower()
    if lowered in {"true", "1", "yes"}:
        return True
    if lowered in {"false", "0", "no"}:
        return False
    raise RefoldConfigError(f"{var_name} must be boolean ('true' or 'false'), got {raw!r}")


def _parse_positive_int(raw: str | None, default: int, var_name: str) -> int:
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise RefoldConfigError(f"{var_name} must be an integer, got {raw!r}") from exc
    if value < 1:
        raise RefoldConfigError(f"{var_name} must be >= 1, got {value}")
    return value


@dataclass(frozen=True)
class PollingPolicy:
    initial_interval_seconds: float
    backoff_multiplier: float
    max_interval_seconds: float
    max_polls: int
    terminal_statuses: frozenset[str]
    failure_statuses: frozenset[str]


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int
    initial_backoff_seconds: float
    backoff_multiplier: float
    max_backoff_seconds: float
    retryable_status_codes: frozenset[int]
    fallback_on_exhaustion: bool


@dataclass(frozen=True)
class ResolvedModelTier:
    tier_name: str
    transport: str
    primary_model: str
    fallback_model: str
    thinking_level: str
    input_token_ceiling: int
    max_output_tokens: int
    concurrency_cap: int
    background: bool
    store_state: bool
    bound_skills: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedSpeechTier:
    model: str
    live_location: str
    session_resumption: bool
    bound_skills: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedSandboxTier:
    backend: str
    timeout_seconds: int
    network_egress: str
    bound_skills: tuple[str, ...]


@dataclass(frozen=True)
class RuntimeConfig:
    """Validated, immutable startup configuration for ReFold-Grid."""

    workspace_root: Path
    capabilities_path: Path
    active_env: str
    routing_profile: str
    deprecation_mode: str
    granted_scopes: frozenset[str]
    gcp_project_id: str
    gemini_api_key: str = field(repr=False)
    api_auth_token: str = field(repr=False)
    sdk_package: str = ""
    min_sdk_version: str = ""
    endpoint: str = ""
    location: str = ""
    api_version: str = ""
    api_revision: str = ""
    api_revision_header: str = ""
    forbidden_legacy_fields: frozenset[str] = frozenset()
    token_estimation_chars_per_token: int = 4
    polling_policy: PollingPolicy = field(
        default_factory=lambda: PollingPolicy(0.25, 2.0, 4.0, 40, frozenset(), frozenset())
    )
    retry_policy: RetryPolicy = field(
        default_factory=lambda: RetryPolicy(1, 0.0, 1.0, 0.0, frozenset(), False)
    )
    task_class_bindings: Mapping[str, str] = field(default_factory=dict)
    model_tiers: Mapping[str, ResolvedModelTier] = field(default_factory=dict)
    speech_tier: ResolvedSpeechTier | None = None
    sandbox_tier: ResolvedSandboxTier | None = None
    workspace_skills_dirs: tuple[str, ...] = ()
    declared_manifest_path: str = ""
    lockfile_path: str = ""
    cli_registry: tuple[str, ...] = ()
    cli_help_timeout_seconds: float = 5.0
    redaction_replacement: str = "[REDACTED]"
    secret_key_substrings: tuple[str, ...] = ()

    def redact_mapping(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Return a copy of ``payload`` with secret-like keys recursively masked."""
        return _redact_dict(
            payload,
            substrings=self.secret_key_substrings,
            replacement=self.redaction_replacement,
        )


def _redact_dict(
    data: Mapping[str, Any],
    *,
    substrings: tuple[str, ...],
    replacement: str,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in data.items():
        key_str = str(k)
        lowered = key_str.lower()
        if any(marker in lowered for marker in substrings):
            out[key_str] = replacement
        elif isinstance(v, Mapping):
            out[key_str] = _redact_dict(v, substrings=substrings, replacement=replacement)
        elif isinstance(v, (list, tuple)):
            out[key_str] = [
                _redact_dict(item, substrings=substrings, replacement=replacement)
                if isinstance(item, Mapping)
                else item
                for item in v
            ]
        else:
            out[key_str] = v
    return out


def _validate_model_id(
    model_id: str,
    *,
    tier_name: str,
    fallback_model: str,
    deprecation_mode: str,
    guards: Mapping[str, Any],
) -> str:
    exact_dep = set(str(x) for x in guards["deprecated_exact_models"])
    prefixes = tuple(str(x) for x in guards["deprecated_model_prefixes"])
    is_dep = model_id in exact_dep or any(model_id.startswith(p) for p in prefixes)
    if not is_dep:
        return model_id
    if deprecation_mode == "fail_closed":
        raise DeprecationViolationError(
            f"Deprecated model {model_id!r} rejected for tier {tier_name!r}"
        )
    fallback_is_dep = fallback_model in exact_dep or any(
        fallback_model.startswith(p) for p in prefixes
    )
    if fallback_is_dep:
        raise DeprecationViolationError(
            f"Both primary {model_id!r} and fallback {fallback_model!r} are deprecated"
        )
    return fallback_model


def _validate_thinking_level(
    thinking: str,
    *,
    model_id: str,
    guards: Mapping[str, Any],
) -> str:
    if guards["require_lowercase_thinking"] and thinking != thinking.lower():
        raise RefoldConfigError(
            f"Thinking level {thinking!r} must be lowercase per Interactions API contract"
        )
    normalized = thinking.lower()
    allowed = set(str(x) for x in guards["allowed_thinking_levels"])
    if normalized not in allowed:
        raise RefoldConfigError(
            f"Thinking level {normalized!r} not in allowed set {sorted(allowed)}"
        )
    disallowed_for_model = set(
        str(x) for x in guards["model_disallowed_thinking_levels"].get(model_id, [])
    )
    if normalized in disallowed_for_model:
        raise RefoldConfigError(
            f"Thinking level {normalized!r} is disallowed for model {model_id!r}"
        )
    return normalized


def load_runtime_config(
    env: Mapping[str, str] | None = None,
    *,
    workspace_root: Path | None = None,
    capabilities_path: Path | None = None,
) -> RuntimeConfig:
    """Load and validate ReFold-Grid configuration fail-closed."""
    source = os.environ if env is None else env
    root = resolve_workspace_root(workspace_root)
    rel_cfg = source.get("REFOLD_CAPABILITIES_PATH", "config/capabilities.json").strip()
    cfg_path = capabilities_path.resolve() if capabilities_path else (root / rel_cfg).resolve()
    if not cfg_path.is_file():
        raise RefoldConfigError(f"Capabilities config file not found: {cfg_path}")

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RefoldConfigError(f"Invalid JSON in {cfg_path}: {exc}") from exc

    env_cfg = _req(raw, "environment_boundary", "root")
    inter = _req(raw, "interactions_contract", "root")
    guards = _req(raw, "deprecation_guards", "root")
    routing = _req(raw, "routing_policy", "root")
    tiers_raw = _req(raw, "capability_tiers", "root")
    disc = _req(raw, "discovery_registries", "root")
    redaction = _req(raw, "redaction_policy", "root")

    active_env = source.get(env_cfg["env_var"], env_cfg["default_env"]).strip().lower()
    allowed_envs = set(str(x) for x in env_cfg["allowed_envs"])
    if active_env not in allowed_envs:
        raise RefoldConfigError(
            f"Invalid {env_cfg['env_var']}={active_env!r}; expected one of {sorted(allowed_envs)}"
        )

    # Fail-closed required environment variables in prod
    if active_env == "prod":
        missing_vars = [
            v for v in env_cfg["prod_required_env_vars"] if not source.get(str(v), "").strip()
        ]
        if missing_vars:
            raise MissingCredentialOrScopeError(
                f"Missing required prod credentials/variables: {', '.join(missing_vars)}"
            )

    # Fail-closed scope verification across all environments
    raw_scopes = source.get(env_cfg["scopes_env_var"], "")
    granted_scopes = frozenset(
        s.strip() for s in raw_scopes.replace(" ", ",").split(",") if s.strip()
    )
    required_scopes = set(str(s) for s in env_cfg["required_scopes_by_env"].get(active_env, []))
    missing_scopes = sorted(required_scopes - granted_scopes)
    if missing_scopes:
        raise MissingCredentialOrScopeError(
            f"Missing required scopes for env={active_env!r}: {', '.join(missing_scopes)}"
        )

    deprecation_mode = source.get(
        guards["enforcement_mode_env_var"], guards["default_enforcement_mode"]
    ).strip()
    if deprecation_mode not in set(guards["allowed_enforcement_modes"]):
        raise RefoldConfigError(f"Invalid deprecation mode: {deprecation_mode!r}")

    endpoint = source.get(inter["endpoint_env_var"], inter["default_endpoint"]).strip()
    if not endpoint.startswith("https://"):
        raise RefoldConfigError(f"{inter['endpoint_env_var']} must use https://")

    location = source.get(inter["location_env_var"], inter["default_location"]).strip().lower()
    if location not in set(inter["allowed_locations"]):
        raise RefoldConfigError(
            f"Unsupported Interactions location {location!r}; allowed: {inter['allowed_locations']}"
        )

    api_version = source.get(inter["api_version_env_var"], inter["default_api_version"]).strip()
    api_revision = source.get(inter["api_revision_env_var"], "").strip()
    if api_revision in set(inter["forbidden_api_revisions"]):
        raise DeprecationViolationError(
            f"Forbidden {inter['api_revision_header']} {api_revision!r} rejected by contract"
        )

    profile_name = source.get(routing["active_profile_env_var"], routing["default_profile"]).strip()
    profiles = routing["profiles"]
    if profile_name not in profiles:
        raise RefoldConfigError(f"Unknown routing profile {profile_name!r}")
    active_profile = profiles[profile_name]
    allow_swap = bool(routing["allow_runtime_tier_swap"])

    model_tiers: dict[str, ResolvedModelTier] = {}
    speech_tier: ResolvedSpeechTier | None = None
    sandbox_tier: ResolvedSandboxTier | None = None

    for tier_name, spec in tiers_raw.items():
        if tier_name == "sandboxed_execution":
            backend = source.get(spec["backend_env_var"], spec["default_backend"]).strip()
            if backend in set(spec["forbidden_backends"]) or backend not in set(spec["allowed_backends"]):
                raise RefoldConfigError(f"Forbidden or unknown sandbox backend: {backend!r}")
            timeout_s = _parse_positive_int(
                source.get(spec["timeout_env_var"]),
                int(spec["default_timeout_seconds"]),
                spec["timeout_env_var"],
            )
            egress = source.get(spec["network_egress_env_var"], spec["default_network_egress"]).strip()
            if egress not in {"deny_all", "vpc_internal_only"}:
                raise RefoldConfigError(f"Invalid sandbox network egress policy: {egress!r}")
            sandbox_tier = ResolvedSandboxTier(
                backend=backend,
                timeout_seconds=timeout_s,
                network_egress=egress,
                bound_skills=tuple(str(x) for x in spec["bound_skills"]),
            )
            continue

        if tier_name == "speech_translation":
            prof_model = str(active_profile.get(tier_name, spec["default_model"]))
            override = source.get(spec["model_env_var"], "").strip()
            chosen = override if (override and allow_swap) else prof_model
            validated_speech = _validate_model_id(
                chosen,
                tier_name=tier_name,
                fallback_model=str(spec["default_model"]),
                deprecation_mode=deprecation_mode,
                guards=guards,
            )
            live_loc = source.get(spec["live_location_env_var"], spec["default_live_location"]).strip()
            if live_loc not in set(spec["allowed_live_locations"]):
                raise RefoldConfigError(f"Unsupported speech live location: {live_loc!r}")
            speech_tier = ResolvedSpeechTier(
                model=validated_speech,
                live_location=live_loc,
                session_resumption=bool(spec["session_resumption"]),
                bound_skills=tuple(str(x) for x in spec["bound_skills"]),
            )
            continue

        prof_model = str(active_profile.get(tier_name, spec["default_model"]))
        override = source.get(spec["model_env_var"], "").strip()
        candidate_primary = override if (override and allow_swap) else prof_model
        fallback_raw = str(spec["fallback_model"])

        primary_model = _validate_model_id(
            candidate_primary,
            tier_name=tier_name,
            fallback_model=fallback_raw,
            deprecation_mode=deprecation_mode,
            guards=guards,
        )
        fallback_model = _validate_model_id(
            fallback_raw,
            tier_name=f"{tier_name}.fallback",
            fallback_model=fallback_raw,
            deprecation_mode="fail_closed",
            guards=guards,
        )

        raw_thinking = source.get(spec["thinking_env_var"], spec["default_thinking_level"]).strip()
        thinking_level = _validate_thinking_level(raw_thinking, model_id=primary_model, guards=guards)
        # Ensure fallback model also supports the configured thinking level
        _validate_thinking_level(thinking_level, model_id=fallback_model, guards=guards)

        in_ceiling = _parse_positive_int(
            source.get(spec["input_token_ceiling_env_var"]),
            int(spec["default_input_token_ceiling"]),
            spec["input_token_ceiling_env_var"],
        )
        max_out = _parse_positive_int(
            source.get(spec["max_output_tokens_env_var"]),
            int(spec["default_max_output_tokens"]),
            spec["max_output_tokens_env_var"],
        )
        conc_cap = _parse_positive_int(
            source.get(spec["concurrency_cap_env_var"]),
            int(spec["default_concurrency_cap"]),
            spec["concurrency_cap_env_var"],
        )
        bg = _parse_bool(
            source.get(spec["background_env_var"]),
            bool(spec["default_background"]),
            spec["background_env_var"],
        )

        model_tiers[tier_name] = ResolvedModelTier(
            tier_name=tier_name,
            transport=str(spec["transport"]),
            primary_model=primary_model,
            fallback_model=fallback_model,
            thinking_level=thinking_level,
            input_token_ceiling=in_ceiling,
            max_output_tokens=max_out,
            concurrency_cap=conc_cap,
            background=bg,
            store_state=bool(spec["store_state"]),
            bound_skills=tuple(str(x) for x in spec["bound_skills"]),
        )

    task_bindings = {str(k): str(v) for k, v in routing["task_class_bindings"].items()}
    for task_cls, bound_tier in task_bindings.items():
        if bound_tier not in model_tiers and bound_tier != "speech_translation":
            raise RefoldConfigError(
                f"task_class {task_cls!r} binds to unknown tier {bound_tier!r}"
            )

    poll_raw = inter["polling_policy"]
    polling_policy = PollingPolicy(
        initial_interval_seconds=float(poll_raw["initial_interval_seconds"]),
        backoff_multiplier=float(poll_raw["backoff_multiplier"]),
        max_interval_seconds=float(poll_raw["max_interval_seconds"]),
        max_polls=int(poll_raw["max_polls"]),
        terminal_statuses=frozenset(str(x).lower() for x in poll_raw["terminal_statuses"]),
        failure_statuses=frozenset(str(x).lower() for x in poll_raw["failure_statuses"]),
    )

    retry_raw = routing["retry_policy"]
    retry_policy = RetryPolicy(
        max_attempts=int(retry_raw["max_attempts"]),
        initial_backoff_seconds=float(retry_raw["initial_backoff_seconds"]),
        backoff_multiplier=float(retry_raw["backoff_multiplier"]),
        max_backoff_seconds=float(retry_raw["max_backoff_seconds"]),
        retryable_status_codes=frozenset(int(x) for x in retry_raw["retryable_status_codes"]),
        fallback_on_exhaustion=bool(retry_raw["fallback_on_exhaustion"]),
    )

    return RuntimeConfig(
        workspace_root=root,
        capabilities_path=cfg_path,
        active_env=active_env,
        routing_profile=profile_name,
        deprecation_mode=deprecation_mode,
        granted_scopes=granted_scopes,
        gcp_project_id=source.get("GOOGLE_CLOUD_PROJECT", "").strip(),
        gemini_api_key=source.get("GEMINI_API_KEY", "").strip(),
        api_auth_token=source.get("REFOLD_API_AUTH_TOKEN", "").strip(),
        sdk_package=str(inter["sdk_package"]),
        min_sdk_version=str(inter["min_sdk_version"]),
        endpoint=endpoint,
        location=location,
        api_version=api_version,
        api_revision=api_revision,
        api_revision_header=str(inter["api_revision_header"]),
        forbidden_legacy_fields=frozenset(str(x) for x in inter["forbidden_legacy_fields"]),
        token_estimation_chars_per_token=int(inter["token_estimation_chars_per_token"]),
        polling_policy=polling_policy,
        retry_policy=retry_policy,
        task_class_bindings=task_bindings,
        model_tiers=model_tiers,
        speech_tier=speech_tier,
        sandbox_tier=sandbox_tier,
        workspace_skills_dirs=tuple(str(x) for x in disc["workspace_skills_dirs"]),
        declared_manifest_path=str(disc["declared_manifest_path"]),
        lockfile_path=str(disc["lockfile_path"]),
        cli_registry=tuple(str(x) for x in disc["cli_registry"]),
        cli_help_timeout_seconds=float(disc["cli_help_timeout_seconds"]),
        redaction_replacement=str(redaction["replacement"]),
        secret_key_substrings=tuple(str(x).lower() for x in redaction["secret_key_substrings"]),
    )
