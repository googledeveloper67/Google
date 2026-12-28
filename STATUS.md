# STATUS.md — ReFold-Grid Current State Snapshot

- **Last Updated:** 2026-12-28T14:08:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Phase 0 Baseline Git SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED` — 18 skills incl. `alphafold3`, `alphafold-database-fetch-and-analyze`, `foldseek-structural-search`, `pdb-database`, `uniprot-database`, and interactive Mol* `biomolecular-structure-viewer` sidecar)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Current Gate:** **STOPPED AT PHASE 0 GATE** — awaiting explicit user approval before Phase 1 implementation.
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets Stored on Disk:** `0` (verified by `scripts/verify_init.py`).

---

## 1. Capability Registry & Runtime Contract Snapshot
- **Schema & Config:** `config/capabilities.schema.json` + `config/capabilities.json` + `.env.example` (`31/31` referenced env vars mapped; zero hardcoded models, deprecation prefixes, endpoints, API revisions, or thresholds in `.py` files).
- **Interactions API Contract:** `google-genai==2.7.0` (`>= 2.0.0` verified), `client.interactions.create` + `client.interactions.get`, `previous_interaction_id`, `background=True`, `steps` timeline parsing, polymorphic `response_format`, `Api-Revision: 2026-05-07` rejected fail-closed.
- **Six Configured Capability Tiers (`standard` & `quota_saver` profiles):**
  1. `fast_triage` (`REFOLD_TIER_FAST_TRIAGE_*`)
  2. `interactive_coding` (`REFOLD_TIER_INTERACTIVE_CODING_*`)
  3. `orchestration` (`REFOLD_TIER_ORCHESTRATION_*`)
  4. `deep_async_verification` (`REFOLD_TIER_DEEP_ASYNC_VERIFICATION_*`)
  5. `speech_translation` (`REFOLD_TIER_SPEECH_TRANSLATION_*` — `SANDBOX_ONLY` until Phase 2 audio/ADC gate)
  6. `sandboxed_execution` (`REFOLD_SANDBOX_*` — defaults to `disabled` + `deny_all` egress; local `python -I` subprocess forbidden)

---

## 2. Active Workspace-Scoped Skill Digests (`.agents/skills/` — Priority #1)
| Skill Name | Files | `tree_sha256` | Bound Capability Tiers |
|---|---:|---|---|
| `gemini-interactions-api` | 6 | `5e1eba02749ac7d02069dcf036409e0c9140971114eef87d73a5d98c1d760ef7` | `fast_triage`, `interactive_coding`, `orchestration`, `deep_async_verification` |
| `gemini-live-api` | 8 | `97dd713842054e97f65854fbca5d93ad0522ed0f486d7d6f5eead58127b444ee` | `speech_translation` |
| `gemini-agents-api` | 2 | `c40863f8bb840041d3b58872bba185caa9ef3ac9da1b09918b829414e82fc7e2` | `deep_async_verification`, `sandboxed_execution` |
| `gemini-api` | 12 | `5d0cf5bb24cc78b94b97ae3a503c1f91395b58e9ec5db694403fae5cdad15b12` | `fast_triage`, `speech_translation` |
| `gke-batch-hpc` | 2 | `3c92cb74b5a291dd6a6271d5a0341980227ae6844dccc12ad59e48c3b1287fce` | `sandboxed_execution` |
| `cloud-run-basics` | 9 | `9954204a5bf90c1e010a08b16b0501c88227dc2db47cac3f14896195ef81ce7d` | `sandboxed_execution` |
| `iam-helper-for-policy-management` | 4 | `2b88f63d4a8c2310e5db5390a5ea334dbaddc307c3f1919c5e1725292c1acfa5` | `orchestration`, `sandboxed_execution` |
| `agent-platform-eval-flywheel` | 14 | `d4e20ecb18e912d926aeb2b4b8a254c6d241caf19ccef743d1de570e8a738ac8` | `deep_async_verification` |

---

## 3. Subsystem Good Cop / Bad Cop Dispositions (`docs/adrs/adrs.json`)
- `ADR-001` (`capability-registry`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-002` (`interactions-orchestrator`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-003` (`progressive-skill-binding`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-004` (`speech-translation-gateway`): `SANDBOX_ONLY`
- `ADR-005` (`sandboxed-compute-grid`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-006` (`science-and-ui-packs`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-007` (`quota-resilient-handoff`): `ACCEPT_WITH_GUARDRAILS`
- `ADR-008` (`unbounded-swarms-and-copyleft-sources`): `REJECT`

---

## 4. `UNVERIFIED` & `BLOCKED` Ledger (With Exact Exit Codes)
| Target / Dependency | Status | Exit Code | Detail |
|---|---|---:|---|
| `cli:codex` | `UNVERIFIED` | `127` | Binary not installed in `PATH` |
| `cli:gcloud` | `BLOCKED` | `1` | `ERROR: gcloud failed to load` inside local sandbox |
| `cli:gh` | `BLOCKED` | `1` | Sandbox `EPERM` opening `~/.config/gh/config.yml` |
| `python:scipy` / `python:biopython` | `UNVERIFIED` | `1` | `NOT_INSTALLED` in system Python (`numpy==2.4.6` present); isolate via `uv` in Phase 1 |
| `python:fastapi` / `uvicorn` / `pytest` | `UNVERIFIED` | `1` | `NOT_INSTALLED` in system Python (`pydantic==2.13.4`, `httpx==0.28.1`, `PyYAML==6.0.3` present) |
| `antigravity-plugins-official/plugin/scientific-literature` | `UNVERIFIED` | `None` | Optional Marketplace plugin; requires explicit user installation |
| `antigravity-plugins-official/plugin/boost` | `UNVERIFIED` | `None` | Optional Marketplace plugin; requires explicit user installation |
| `GEMINI_API_KEY` / `REFOLD_API_AUTH_TOKEN` | `UNVERIFIED` | `None` | Unset in Phase 0; no paid live Interactions or Live API calls executed (`$0.00` spend) |

---

## 5.Remaining Queue (Post-Gate — Requires Explicit Phase 1 Approval)
1. **[WAIT FOR USER]** Receive explicit Phase 1 approval (and optional selection of Marketplace `structural-biology` plugin or `REFOLD_ROUTING_PROFILE`).
2. **[Phase 1]** Scaffold core `ReFold-Grid` config loader, progressive skill router, and stateful `Interactions` orchestrator (`client.interactions.create` + `steps` + polymorphic `response_format`) with isolated `uv` lockfile and offline contract tests.
3. **[Phase 2]** Wire isolated `sandboxed_execution` job runner (`cloud_run_job` / `gke_batch_sandbox`) and `agent-platform-eval-flywheel` regression suite.

---

## 6. Single-Command Resume Block (Account Switcher — Zero Credentials)
```bash
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md and PROGRESS.md first, run 'python3 scripts/verify_init.py' and 'git status' to verify disk state against commit 778fa624e9dd2b9dabcb242b2c81014f78cd0001 without blind trust, preserve zero-hardcoded config and ~/.gemini/config/skills/ isolation, and await or execute the approved Phase 1 queue."
```
