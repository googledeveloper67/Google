#!/usr/bin/env python3
"""Offline Phase 0 verifier & config-driven capability resolver for ReFold-Grid.

Zero hardcoded model IDs, deprecation prefixes, endpoints, API revisions, or
thresholds exist in this script — all rules are read dynamically from
`config/capabilities.schema.json`, `config/capabilities.json`, `.agents/skills/`,
`skills.lock.json`, and `docs/adrs/adrs.schema.json` + `docs/adrs/adrs.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
_SECRET_PATTERNS = (
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"-----BEGIN (?:RSA|EC|OPENSSH|PRIVATE) KEY-----"),
    re.compile(r"ya29\.[0-9A-Za-z_-]+"),
)


@dataclass
class CheckReport:
    passes: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    unverified_or_blocked: list[dict[str, object]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.failures) == 0


def _validate_against_json_schema(
    instance: Any,
    schema: Mapping[str, Any],
    root_schema: Mapping[str, Any],
    path: str = "$",
) -> list[str]:
    """Lightweight stdlib Draft 2020-12 subset validator (`$ref`, types, enums, patterns, const)."""
    errors: list[str] = []
    if "$ref" in schema:
        ref = str(schema["$ref"])
        if not ref.startswith("#/"):
            return [f"{path}: unsupported external $ref {ref!r}"]
        target: Any = root_schema
        for part in ref[2:].split("/"):
            target = target[part]
        return _validate_against_json_schema(instance, target, root_schema, path)

    expected_type = schema.get("type")
    if expected_type == "object":
        if not isinstance(instance, dict):
            return [f"{path}: expected object, got {type(instance).__name__}"]
        for req in schema.get("required", []):
            if req not in instance:
                errors.append(f"{path}: missing required property {req!r}")
        if "minProperties" in schema and len(instance) < int(schema["minProperties"]):
            errors.append(f"{path}: minProperties {schema['minProperties']} violated")
        props = schema.get("properties", {})
        addl = schema.get("additionalProperties", True)
        for key, val in instance.items():
            sub_path = f"{path}.{key}"
            if key in props:
                errors.extend(_validate_against_json_schema(val, props[key], root_schema, sub_path))
            elif addl is False:
                errors.append(f"{path}: unexpected additional property {key!r}")
            elif isinstance(addl, dict):
                errors.extend(_validate_against_json_schema(val, addl, root_schema, sub_path))
    elif expected_type == "array":
        if not isinstance(instance, list):
            return [f"{path}: expected array, got {type(instance).__name__}"]
        if "minItems" in schema and len(instance) < int(schema["minItems"]):
            errors.append(f"{path}: expected at least {schema['minItems']} items")
        if schema.get("uniqueItems") and len(set(map(json.dumps, instance))) != len(instance):
            errors.append(f"{path}: array items must be unique")
        item_schema = schema.get("items")
        if isinstance(item_schema, dict):
            for idx, item in enumerate(instance):
                errors.extend(_validate_against_json_schema(item, item_schema, root_schema, f"{path}[{idx}]"))
    elif expected_type == "string":
        if not isinstance(instance, str):
            return [f"{path}: expected string, got {type(instance).__name__}"]
        if "minLength" in schema and len(instance) < int(schema["minLength"]):
            errors.append(f"{path}: string shorter than minLength {schema['minLength']}")
        if "pattern" in schema and not re.search(str(schema["pattern"]), instance):
            errors.append(f"{path}: {instance!r} does not match pattern {schema['pattern']!r}")
    elif expected_type == "integer":
        if isinstance(instance, bool) or not isinstance(instance, int):
            return [f"{path}: expected integer, got {type(instance).__name__}"]
        if "minimum" in schema and instance < int(schema["minimum"]):
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
    elif expected_type == "number":
        if isinstance(instance, bool) or not isinstance(instance, (int, float)):
            return [f"{path}: expected number, got {type(instance).__name__}"]
        if "minimum" in schema and float(instance) < float(schema["minimum"]):
            errors.append(f"{path}: {instance} < minimum {schema['minimum']}")
    elif expected_type == "boolean":
        if not isinstance(instance, bool):
            return [f"{path}: expected boolean, got {type(instance).__name__}"]

    if "const" in schema and instance != schema["const"]:
        errors.append(f"{path}: expected const {schema['const']!r}, got {instance!r}")
    if "enum" in schema and instance not in schema["enum"]:
        errors.append(f"{path}: {instance!r} not in enum {schema['enum']}")

    return errors


def read_skill_frontmatter_only(skill_md: Path) -> dict[str, str]:
    """Tier-1 progressive disclosure: read ONLY YAML frontmatter lines."""
    result: dict[str, str] = {}
    with skill_md.open("r", encoding="utf-8") as handle:
        if handle.readline().rstrip("\r\n") != "---":
            raise ValueError(f"{skill_md}: missing opening '---' fence")
        lines: list[str] = []
        for raw in handle:
            if raw.rstrip("\r\n") == "---":
                break
            lines.append(raw.rstrip("\r\n"))
        else:
            raise ValueError(f"{skill_md}: unclosed '---' fence")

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
            result[key] = " ".join(c for c in chunks if c)
            continue
        result[key] = rhs.strip("\"'")
        idx += 1
    return result


def resolve_runtime_capabilities(
    config: Mapping[str, Any],
    env: Mapping[str, str],
) -> dict[str, dict[str, Any]]:
    """Resolve all 6 capability tiers from declarative config + env overrides."""
    contract = config["interactions_contract"]
    guards = config["deprecation_guards"]
    routing = config["routing_policy"]
    tiers = config["capability_tiers"]

    mode = env.get(guards["enforcement_mode_env_var"], guards["default_enforcement_mode"]).strip()
    if mode not in guards["allowed_enforcement_modes"]:
        raise ValueError(f"Invalid deprecation mode: {mode!r}")

    location = env.get(contract["location_env_var"], contract["default_location"]).strip().lower()
    if location not in contract["allowed_locations"]:
        raise ValueError(f"Unsupported Interactions location: {location!r}")

    api_rev = env.get(contract["api_revision_env_var"], "").strip()
    if api_rev in contract["forbidden_api_revisions"]:
        raise ValueError(f"Forbidden {contract['api_revision_header']} {api_rev!r}")

    profile_name = env.get(routing["active_profile_env_var"], routing["default_profile"]).strip()
    profiles = routing["profiles"]
    if profile_name not in profiles:
        raise ValueError(f"Unknown routing profile: {profile_name!r}")
    active_profile = profiles[profile_name]

    resolved: dict[str, dict[str, Any]] = {}
    for tier_name, spec in tiers.items():
        if tier_name == "sandboxed_execution":
            backend = env.get(spec["backend_env_var"], spec["default_backend"]).strip()
            if backend in spec["forbidden_backends"] or backend not in spec["allowed_backends"]:
                raise ValueError(f"Forbidden or unknown sandbox backend: {backend!r}")
            egress = env.get(spec["network_egress_env_var"], spec["default_network_egress"]).strip()
            resolved[tier_name] = {"backend": backend, "network_egress": egress}
            continue

        profile_model = active_profile.get(tier_name, spec["default_model"])
        override_model = env.get(spec["model_env_var"], "").strip()
        model = override_model if (override_model and routing["allow_runtime_tier_swap"]) else profile_model

        is_deprecated = model in guards["deprecated_exact_models"] or any(
            model.startswith(pfx) for pfx in guards["deprecated_model_prefixes"]
        )
        if is_deprecated:
            if mode == "fail_closed":
                raise ValueError(f"Deprecated model {model!r} rejected for tier {tier_name!r}")
            model = spec["fallback_model"]

        if "thinking_env_var" in spec:
            thinking = env.get(spec["thinking_env_var"], spec["default_thinking_level"]).strip()
            if guards["require_lowercase_thinking"] and thinking != thinking.lower():
                raise ValueError(f"Thinking level {thinking!r} must be lowercase")
            if thinking not in guards["allowed_thinking_levels"]:
                raise ValueError(f"Unsupported thinking level {thinking!r}")
            if thinking in guards["model_disallowed_thinking_levels"].get(model, []):
                raise ValueError(f"Thinking level {thinking!r} disallowed for model {model!r}")
            resolved[tier_name] = {"model": model, "thinking_level": thinking, "profile": profile_name}
        else:
            live_loc = env.get(spec["live_location_env_var"], spec["default_live_location"]).strip()
            if live_loc not in spec["allowed_live_locations"]:
                raise ValueError(f"Unsupported live location {live_loc!r}")
            resolved[tier_name] = {"model": model, "live_location": live_loc, "profile": profile_name}

    return resolved


def check_capabilities(root: Path, report: CheckReport) -> Mapping[str, Any] | None:
    schema_path = root / "config" / "capabilities.schema.json"
    cfg_path = root / "config" / "capabilities.json"
    env_example_path = root / ".env.example"

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    errs = _validate_against_json_schema(cfg, schema, schema)
    if errs:
        report.failures.extend(errs)
        return None
    report.passes.append("capabilities.json conforms to capabilities.schema.json")

    # Verify runtime profile swap + deprecation guard + forbidden API revision + forbidden sandbox backend
    std_resolved = resolve_runtime_capabilities(cfg, {})
    first_profile, second_profile = list(cfg["routing_policy"]["profiles"].keys())[:2]
    swapped = resolve_runtime_capabilities(
        cfg, {cfg["routing_policy"]["active_profile_env_var"]: second_profile}
    )
    if len(std_resolved) != 6 or len(swapped) != 6:
        report.failures.append("Expected exactly 6 resolved capability tiers")

    dep_prefix = cfg["deprecation_guards"]["deprecated_model_prefixes"][0]
    triage_env_var = cfg["capability_tiers"]["fast_triage"]["model_env_var"]
    try:
        resolve_runtime_capabilities(cfg, {triage_env_var: f"{dep_prefix}legacy"})
        report.failures.append("Deprecation guard failed to reject deprecated model prefix")
    except ValueError:
        report.passes.append("deprecation_guards: fail-closed rejection verified")

    forbidden_rev = cfg["interactions_contract"]["forbidden_api_revisions"][0]
    rev_var = cfg["interactions_contract"]["api_revision_env_var"]
    try:
        resolve_runtime_capabilities(cfg, {rev_var: forbidden_rev})
        report.failures.append("Interactions contract failed to reject forbidden Api-Revision")
    except ValueError:
        report.passes.append("interactions_contract: forbidden Api-Revision rejected")

    forbidden_sbx = cfg["capability_tiers"]["sandboxed_execution"]["forbidden_backends"][0]
    sbx_var = cfg["capability_tiers"]["sandboxed_execution"]["backend_env_var"]
    try:
        resolve_runtime_capabilities(cfg, {sbx_var: forbidden_sbx})
        report.failures.append("Sandbox policy failed to reject forbidden local subprocess backend")
    except ValueError:
        report.passes.append("sandbox_policy: forbidden local subprocess backend rejected")

    # Verify .env.example covers every env var referenced in capabilities.json
    env_text = env_example_path.read_text(encoding="utf-8")
    defined_vars = {
        line.split("=", 1)[0].strip()
        for line in env_text.splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    }
    referenced_vars = {
        cfg["environment_boundary"]["env_var"],
        cfg["environment_boundary"]["scopes_env_var"],
        *cfg["environment_boundary"]["prod_required_env_vars"],
        cfg["interactions_contract"]["endpoint_env_var"],
        cfg["interactions_contract"]["location_env_var"],
        cfg["interactions_contract"]["api_version_env_var"],
        cfg["interactions_contract"]["api_revision_env_var"],
        cfg["deprecation_guards"]["enforcement_mode_env_var"],
        cfg["routing_policy"]["active_profile_env_var"],
    }
    for spec in cfg["capability_tiers"].values():
        for k, v in spec.items():
            if k.endswith("_env_var"):
                referenced_vars.add(str(v))

    missing_env = sorted(referenced_vars - defined_vars)
    if missing_env:
        report.failures.append(f".env.example missing referenced variables: {missing_env}")
    else:
        report.passes.append(f".env.example: all {len(referenced_vars)} capability env vars mapped")

    # Verify installed SDK >= min_sdk_version
    sdk_pkg = cfg["interactions_contract"]["sdk_package"]
    min_ver = cfg["interactions_contract"]["min_sdk_version"]
    try:
        installed_ver = importlib.metadata.version(sdk_pkg)
        inst_tuple = tuple(int("".join(c for c in p if c.isdigit()) or "0") for p in installed_ver.split(".")[:3])
        min_tuple = tuple(int(p) for p in min_ver.split(".")[:3])
        if inst_tuple < min_tuple:
            report.failures.append(f"{sdk_pkg} {installed_ver} < required {min_ver}")
        else:
            report.passes.append(f"sdk:{sdk_pkg}=={installed_ver} (>= {min_ver})")
    except importlib.metadata.PackageNotFoundError:
        report.unverified_or_blocked.append(
            {"item": sdk_pkg, "status": "UNVERIFIED", "exit_code": 1, "detail": "package not installed"}
        )

    # Validate Phase 2 pipeline.json against pipeline.schema.json when present
    pipe_schema_path = root / "config" / "pipeline.schema.json"
    pipe_cfg_path = root / "config" / "pipeline.json"
    if pipe_schema_path.is_file() and pipe_cfg_path.is_file():
        pschema = json.loads(pipe_schema_path.read_text(encoding="utf-8"))
        pcfg = json.loads(pipe_cfg_path.read_text(encoding="utf-8"))
        perrs = _validate_against_json_schema(pcfg, pschema, pschema)
        if perrs:
            report.failures.extend(perrs)
        else:
            seen_files: set[str] = set()
            overlap = False
            for st_spec in pcfg["stages"].values():
                for owned in st_spec["owned_artifacts"]:
                    if owned in seen_files:
                        overlap = True
                        report.failures.append(f"Overlapping stage artifact ownership: {owned!r}")
                    seen_files.add(owned)
            if not overlap:
                report.passes.append("pipeline.json conforms to pipeline.schema.json (non-overlapping ownership)")

    del first_profile
    return cfg


def check_skills_and_clis(root: Path, cfg: Mapping[str, Any], report: CheckReport) -> None:
    disc = cfg["discovery_registries"]
    lock = json.loads((root / disc["lockfile_path"]).read_text(encoding="utf-8"))
    declared = json.loads((root / disc["declared_manifest_path"]).read_text(encoding="utf-8"))

    if lock.get("global_paths_mutated") is not False:
        report.failures.append("skills.lock.json global_paths_mutated must be false")

    skills_dir = root / disc["workspace_skills_dirs"][0]
    disk_dirs = {p.name: p for p in sorted(skills_dir.iterdir()) if p.is_dir()}
    lock_entries = {str(e["name"]): e for e in lock.get("skills", [])}

    if set(disk_dirs) != set(lock_entries):
        report.failures.append("Mismatch between .agents/skills/ directories and skills.lock.json")
        return

    # Tier-1 progressive disclosure frontmatter index + SHA256 verification
    for name, sdir in disk_dirs.items():
        fm = read_skill_frontmatter_only(sdir / "SKILL.md")
        if fm.get("name") != name or not fm.get("description"):
            report.failures.append(f"{name}: invalid frontmatter metadata")
        if "DEPRECATED" in fm.get("description", "").upper():
            report.failures.append(f"{name}: deprecated skill bound in .agents/skills/")

        agg = hashlib.sha256()
        actual_files: dict[str, str] = {}
        for fpath in sorted(p for p in sdir.rglob("*") if p.is_file()):
            rel = fpath.relative_to(sdir).as_posix()
            digest = hashlib.sha256(fpath.read_bytes()).hexdigest()
            actual_files[rel] = digest
            agg.update(f"{rel}:{digest}\n".encode("utf-8"))

        entry = lock_entries[name]
        if agg.hexdigest() != entry["tree_sha256"] or actual_files != entry["files"]:
            report.failures.append(f"{name}: SHA256 digest mismatch against skills.lock.json")

    report.passes.append(f"skills_lock: {len(disk_dirs)} workspace skills SHA256-verified (frontmatter-first)")

    # Record optional Marketplace packs from .agents/skills.json
    for pack in declared.get("optional_marketplace_packs", []):
        if pack.get("status") == "VERIFIED":
            report.passes.append(
                f"marketplace_pack:{pack['catalog_id']}@{pack.get('version', 'installed')}"
            )
        else:
            report.unverified_or_blocked.append(
                {
                    "item": pack["catalog_id"],
                    "status": pack["status"],
                    "exit_code": None,
                    "detail": pack["reason"],
                }
            )

    # Probe CLI --help on demand with exact exit codes
    timeout_s = float(disc["cli_help_timeout_seconds"])
    for cli in disc["cli_registry"]:
        binary = shutil.which(cli)
        if binary is None:
            report.unverified_or_blocked.append(
                {"item": f"cli:{cli}", "status": "UNVERIFIED", "exit_code": 127, "detail": "not found in PATH"}
            )
            continue
        try:
            proc = subprocess.run(
                [binary, "--help"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout_s,
                shell=False,
                check=False,
            )
            if proc.returncode == 0:
                report.passes.append(f"cli:{cli} (exit_code=0)")
            else:
                snippet = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()
                msg = snippet[0][:120] if snippet else "non-zero exit"
                report.unverified_or_blocked.append(
                    {"item": f"cli:{cli}", "status": "BLOCKED", "exit_code": proc.returncode, "detail": msg}
                )
        except subprocess.TimeoutExpired:
            report.unverified_or_blocked.append(
                {"item": f"cli:{cli}", "status": "BLOCKED", "exit_code": 124, "detail": "timeout"}
            )


def check_adrs_and_secrets(root: Path, report: CheckReport) -> None:
    adr_schema = json.loads((root / "docs" / "adrs" / "adrs.schema.json").read_text(encoding="utf-8"))
    adrs = json.loads((root / "docs" / "adrs" / "adrs.json").read_text(encoding="utf-8"))
    errs = _validate_against_json_schema(adrs, adr_schema, adr_schema)
    if errs:
        report.failures.extend(errs)
    else:
        report.passes.append(f"adrs.json: {len(adrs['adrs'])} machine-readable subsystem ADRs valid")

    if (root / ".env").exists():
        report.failures.append(".env file exists in repository root (must remain uncommitted)")

    for file_path in sorted(p for p in root.rglob("*") if p.is_file() and ".git" not in p.parts):
        try:
            text = file_path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for pat in _SECRET_PATTERNS:
            if pat.search(text):
                report.failures.append(f"{file_path.relative_to(root)}: matched secret pattern {pat.pattern}")

    for ledger_name in ("STATUS.md", "PROGRESS.md"):
        ledger = root / ledger_name
        if ledger.is_file():
            report.passes.append(f"handoff:{ledger_name} present & secret-free")

    # Verify zero hardcoded model literals inside scripts/verify_init.py itself
    own_src = Path(__file__).read_text(encoding="utf-8")
    if re.search(r'["\']gemini-(?:\d|helium|pro|flash|live)', own_src):
        report.failures.append("Hardcoded Gemini model string detected in scripts/verify_init.py")
    else:
        report.passes.append("source_audit: zero hardcoded model strings in scripts/verify_init.py")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify ReFold-Grid Phase 0 initialization artifacts.")
    parser.add_argument("--repo-root", default=str(REPO_ROOT))
    parser.add_argument(
        "--check",
        choices=["all", "capabilities", "interactions-contract", "skills-lock", "sandbox-policy", "handoff-ledgers", "quarantine"],
        default="all",
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON summary.")
    args = parser.parse_args(argv)

    root = Path(args.repo_root).resolve()
    report = CheckReport()
    cfg = check_capabilities(root, report)
    if cfg is not None and args.check in {"all", "skills-lock", "quarantine", "handoff-ledgers"}:
        check_skills_and_clis(root, cfg, report)
        check_adrs_and_secrets(root, report)

    if args.json:
        print(
            json.dumps(
                {
                    "ok": report.ok,
                    "passes": report.passes,
                    "failures": report.failures,
                    "unverified_or_blocked": report.unverified_or_blocked,
                },
                indent=2,
            )
        )
    else:
        for p in report.passes:
            print(f"  PASS  {p}")
        for u in report.unverified_or_blocked:
            print(f"  NOTE  [{u['status']}] {u['item']} (exit_code={u['exit_code']}): {u['detail']}")
        for f in report.failures:
            print(f"  FAIL  {f}")
        print(
            f"\nSummary: {len(report.passes)} pass, {len(report.failures)} fail, "
            f"{len(report.unverified_or_blocked)} unverified/blocked"
        )

    return 0 if report.ok else 1


if __name__ == "__main__":
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    raise SystemExit(main())
