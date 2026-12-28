# ReFold-Grid — Phase 0 Architecture & Good Cop / Bad Cop Gate

> Canonical machine-readable source of truth: [`docs/adrs/adrs.json`](./adrs/adrs.json) (validated by [`docs/adrs/adrs.schema.json`](./adrs/adrs.schema.json)).

## Subsystem Good Cop / Bad Cop Summary

| ADR | Subsystem | Good Cop (Upside) | Bad Cop (Failure / Cost / Security Risk) | Disposition | Concrete Mitigation |
|---|---|---|---|---|---|
| `ADR-001` | `capability-registry` | Hot-swappable 6-tier routing (`standard` / `quota_saver`) + config-only deprecation guards | Bad overrides could misroute heavy jobs or mask stale vars if fallback is silent | `ACCEPT_WITH_GUARDRAILS` | `fail_closed` default + JSON schema validation + zero hardcoded models in `.py` |
| `ADR-002` | `interactions-orchestrator` | Stateful `previous_interaction_id`, `background=True`, `steps` timeline, polymorphic `response_format` | Per-model KV cache reset on model switch; single-region or uppercase `thinking_level` -> `HTTP 400`; 7-day server store vs ZDR | `ACCEPT_WITH_GUARDRAILS` | Enforce `global`/`us`/`eu` + lowercase thinking; reject `2026-05-07`, `.outputs`, `response_mime_type` |
| `ADR-003` | `progressive-skill-binding` | Priority #1 `.agents/skills/` overrides global cleanly; frontmatter-first progressive disclosure; caught deprecated `agentic-ai-data-science-workflow` | Runtime `curl` skills drift; vendored copies need lockfile refresh on bump | `ACCEPT_WITH_GUARDRAILS` | SHA256 `skills.lock.json` pinned to `d2539b36...`; forbid runtime `curl` in CI/prod |
| `ADR-004` | `speech-translation-gateway` | Real-time lab voice/translation via `gemini-live-api` WebSockets | ADC refresh complexity, regional/global split, WebSocket drops, audio privacy | `SANDBOX_ONLY` | Quarantined until Phase 2+ audio-consent & token-refresh gates pass |
| `ADR-005` | `sandboxed-compute-grid` | Kernel/container isolation (`cloud_run_job`, `gke_batch_sandbox`, `managed_agent_remote`) | Local `python -I` has zero FS/net isolation; GPU/HPC batch cost blowup | `ACCEPT_WITH_GUARDRAILS` | Default `disabled` + `deny_all` egress; forbid `local_subprocess`; hard timeout + `Plan & Confirm` IAM |
| `ADR-006` | `science-and-ui-packs` | Official `structural-biology` / `scientific-literature` catalog integration + CSP-safe `generative_ui` | `scipy`/`biopython` not installed globally; Marketplace plugins need user install | `ACCEPT_WITH_GUARDRAILS` | Track optional packs as `UNVERIFIED`; isolate Phase 1 Python deps in `uv.lock` |
| `ADR-007` | `quota-resilient-handoff` | Zero lost state on HTTP 429 resets; single-command `AGY_ACCOUNT` resume | Credential leaks if env dumped raw; stale git SHA if unverified | `ACCEPT_WITH_GUARDRAILS` | Automated secret & ledger check in `scripts/verify_init.py` |
| `ADR-008` | `unbounded-swarms-and-copyleft` | Fast throwaway brainstorming | Multi-agent 429 exhaustion, merge drift, GPL/unlicensed contamination | `REJECT` | Block quarantined skills/assets in validator; strict Apache-2.0 `LICENSE` + `NOTICE` |
