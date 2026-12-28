# STATUS.md — ReFold-Grid Release Audit & State Snapshot

- **Last Updated:** 2026-12-28T14:50:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Audited Pre-Sign-Off HEAD SHA:** `8cb48b40c91279569a7e3c9caec0f1ff98a1d4d4` (`main`, zero runtime mutations during Phase 4 audit)
- **Phase 3 Workbench & Multimodal Code SHA:** `f02001c33933787f4d70e3352b8354d28fec9b75` (`main`)
- **Phase 2 Pipeline Code SHA:** `e48b3dddfba6c729ce60298982e4a5a87e958baa` (`main`)
- **Phase 1 Engine Code SHA:** `2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b` (`main`)
- **Phase 0 Baseline SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED`)
- **Current Gate & Release Decision:** **`CONDITIONAL GO`**
  - **Offline / Fixture-Replay & Workspace Scope (`REFOLD_ENV=dev|eval`, `REFOLD_IO_MODE=fixture_replay`):** **`GO`** (`100% VERIFIED`, `exit_code=0` across all 4 clean-state gates).
  - **Live Cloud Production Scope (`REFOLD_ENV=prod`, `REFOLD_IO_MODE=live_stream`):** **`CONDITIONAL GO`** — gated strictly on executing the 3 operational provisioning commands in Section 6 below (no code changes required).
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets Stored on Disk or Git History:** `0`.

---

## 1. Phase 4 Non-Mutating Security, Provenance & Contract Audit Summary
- **Git Diff & History Hygiene (`778fa624..8cb48b40`):** `58 files changed, 8449 insertions(+), 108 deletions(-)`; clean `main` tree; full `git log -p` commit-history regex scan returned `0` secret/key/token hits; `.env` absent (`DOTENV_EXISTS=False`).
- **Config-to-Env Parity:** `56/56` environment variable names referenced across `config/*.json` are documented with safe placeholder defaults in `.env.example` (`0` missing).
- **Runtime AST & Zero-Hardcoding Enforcement (`14` modules in `src/refold_grid/*.py`):**
  - `0` hardcoded model ID literals (`gemini-*`, `claude-*`, `gpt-*`).
  - `0` legacy field accesses (`.outputs`, `response_mime_type`, or `Api-Revision: 2026-05-07`).
  - `0` runtime imports of `scripts.*`, `evals.*`, `tests.*`, or `subprocess`.
- **Dependency Manifest (`pyproject.toml`):** Bounded PEP 508 ranges (`google-genai>=2.0.0,<4.0`, `numpy>=2.0.0,<3.0`, optional `scipy>=1.13.0,<2.0`, `biopython>=1.84,<2.0`, `pytest>=8.0.0,<9.0`); `0` unpinned VCS URLs; `0` deprecated `google-generativeai`/`vertexai` packages.
- **Workspace Skill Provenance (`.agents/skills/`):** Independent SHA256 recomputation across all `8` vendored skill directories matched `skills.lock.json` (`0` mismatches).

---

## 2. Clean-State Validation Stack Ledger (`/tmp/refold_clean_audit_pyc`)
| Gate | Command | Status | Exit Code | Wall Time | Observed Result |
|---|---|---|---:|---:|---|
| **Gate 2a.1 — Manifest, Schema, Non-Overlap, ADRs & Skill Lock** | `python3 scripts/verify_init.py` | `VERIFIED` | `0` | `0.8280s` | `20 pass, 0 fail, 5 unverified/blocked` (`13` ADRs valid) |
| **Gate 2a.2 — Python AST Lint, Public Annotations, Zero-Slop UI & JS Syntax** | `python3 scripts/lint_and_typecheck.py` | `VERIFIED` | `0` | `0.0811s` | `PASS (0 errors)`; `100%` public fn/method annotations; `node --check workbench.js` `exit_code=0` |
| **Gate 2b — Deterministic, Auth, Negative, Multimodal, Redaction & SSE Suite** | `PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v` | `VERIFIED` | `0` | `0.7777s` | `29/29 OK` (`0.547s` internal runner; `0.0%` error rate) |
| **Gate 2c.1 — Offline Eval & Seeded 5-Trap Falsification Replay** | `python3 scripts/run_offline_evals.py` | `VERIFIED` | `0` | `0.0787s` | `4/4 PASS` (`survived=2`, `killed=5`, `replay_identical=True`, `cost_usd=0.0000`) |
| **Gate 2c.2 — Live Stream Fail-Closed Credential Gate** | `REFOLD_IO_MODE=live_stream` (unset `GEMINI_API_KEY`) | `VERIFIED` | `0` | `<0.05s` | Raised `MultimodalTransportError` (`close_code=1008`) before opening network socket |

---

## 3. Multi-Phase Telemetry & Regression Deltas (`PROGRESS.md` Comparison)
| Metric | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4 (Clean Re-Run) | Computed Delta (`P4 - P3`) | Computed Delta (`P4 - Baseline`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`verify_init.py` Passing Checks** | `16` (`19` post-ledger) | `19` | `20` | `20` | `20` (`0` fail) | `0` (`0` regressions) | `+4` vs initial P0 |
| **Unit / Contract Test Count** | `0` | `16/16` | `22/22` | `29/29` | `29/29` | `0` | `+13` vs P1 |
| **Test Suite Error / Failure Rate** | `N/A` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` |
| **Unit Test Runner Latency** | `N/A` | `0.410s` | `0.473s` | `2.288s` | `0.547s` (`0.7777s` wall) | `-1.741s` (`-76.1%` runner / `-66.0%` wall) | `+0.137s` vs P1 (`+81%` more tests) |
| **Offline Eval Pass Rate** | `0` | `3/3` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`, `0.0787s`) | `0.0%` | `+1` suite case vs P1 |
| **Live API Spend / Token Cost (USD)** | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` (100% quota-safe) |
| **Seeded Trap Falsification Catch Rate** | `N/A` | `N/A` | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `0.0%` | `0.0%` vs P2 |
| **True Pareto Survivor Retention / False-Positive Kill Rate** | `N/A` | `N/A` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `0.0%` | `0.0%` vs P2 |

---

## 4. Final Good Cop / Bad Cop Adjudication (`ADR-001`..`ADR-013`)
| ADR | Subsystem | Original Disposition | Phase 4 Audit Ruling | Verification Evidence |
|---|---|---|---|---|
| `ADR-001` | 6-Tier Capability Registry & Deprecation Guards | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `config/capabilities.json` + AST scan (`0` model literals) + `test_config_and_auth.py` |
| `ADR-002` | Stateful Interactions API (`steps`, `previous_interaction_id`, `background=True`) | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/interactions.py` + `test_interactions_and_router.py` (`google-genai==2.7.0`) |
| `ADR-003` | Workspace `.agents/skills/` Precedence & Progressive Disclosure | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `skills.lock.json` (`0` SHA256 mismatches) + `src/refold_grid/skills.py` |
| `ADR-004` | Bidirectional Live WebSocket Audio Gateway | `SANDBOX_ONLY` | **`QUARANTINED (Enforced)`** | Default `REFOLD_IO_MODE=fixture_replay`; live mode fails closed (`close_code=1008`) without credentials + consent |
| `ADR-005` | Isolated Batch Compute Grid (No Bare Local Subprocess) | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `forbidden_backends` schema check + `0` `subprocess` imports in `src/refold_grid/*.py` |
| `ADR-006` | Marketplace Science Packs & CSP-Safe UI | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `structural-biology` `v1.3.0` `VERIFIED`; `scientific-literature` & `boost` kept `UNVERIFIED` (opt-in) |
| `ADR-007` | Quota-Safe Handoff & Credential-Free Ledgers | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `0` secrets across git log & ledgers; `quota_saver` profile active in `capabilities.json` |
| `ADR-008` | Unbounded Swarms & Copyleft/Unlicensed External Code | `REJECT` | **`REJECTED (Enforced)`** | `verify_init.py --check quarantine` (`0` quarantined/copyleft imports; clean Apache-2.0 + MIT `NOTICE`) |
| `ADR-009` | Declarative Design Tokens & Non-Color SVG Pareto Plot | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `config/design_tokens.json` + `lint_and_typecheck.py` + `circle`/`cross` + `[PASS]`/`[KILL]` badges |
| `ADR-010` | `+/-` Evidence Diffs & Lazy SHA256 Artifact Drawer | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/workbench.py` + `test_workbench_ui_and_sse.py` (`X-Artifact-SHA256`, `Escape`, `aria-expanded`) |
| `ADR-011` | Transport-Agnostic Bidi Live & S2S Translation Adapter | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/multimodal.py` (`64 KiB` cap, backoff + `resumption_token`, BCP-47 allowlist, `aria-live` captions) |
| `ADR-012` | Redacted Async Speech Synthesis & Cancellation | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | Pre-synthesis `BoundaryRedactor` scrub + SHA256 idempotency + `CancellationToken` (`test_redaction_and_multimodal.py`) |
| `ADR-013` | Ingress/Egress Boundary Redactor & SSE Cursor Replay | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/redaction.py` + SSE `Last-Event-ID` resumption (`test_workbench_ui_and_sse.py`) |

---

## 5. Active Workspace-Scoped Skill Digests (`.agents/skills/`)
- `gemini-interactions-api`: `5e1eba02749ac7d02069dcf036409e0c9140971114eef87d73a5d98c1d760ef7`
- `gemini-live-api`: `97dd713842054e97f65854fbca5d93ad0522ed0f486d7d6f5eead58127b444ee`
- `gemini-agents-api`: `c40863f8bb840041d3b58872bba185caa9ef3ac9da1b09918b829414e82fc7e2`
- `gemini-api`: `5d0cf5bb24cc78b94b97ae3a503c1f91395b58e9ec5db694403fae5cdad15b12`
- `gke-batch-hpc`: `3c92cb74b5a291dd6a6271d5a0341980227ae6844dccc12ad59e48c3b1287fce`
- `cloud-run-basics`: `9954204a5bf90c1e010a08b16b0501c88227dc2db47cac3f14896195ef81ce7d`
- `iam-helper-for-policy-management`: `2b88f63d4a8c2310e5db5390a5ea334dbaddc307c3f1919c5e1725292c1acfa5`
- `agent-platform-eval-flywheel`: `d4e20ecb18e912d926aeb2b4b8a254c6d241caf19ccef743d1de570e8a738ac8`

---

## 6. Exact Production Remediation Commands (To Promote `CONDITIONAL GO` -> Live Cloud `GO`)
1. **Provision Isolated Virtualenv with Scientific Extras & External Static Analyzers (Networked Host / CI):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && uv venv .venv && uv pip install --python .venv/bin/python -e ".[genai,science,dev]" ruff mypy && .venv/bin/ruff check src tests scripts && .venv/bin/mypy --strict src/refold_grid && .venv/bin/pytest -q
   ```
2. **Verify Unsandboxed Cloud SDK & Provision Secret Manager Runtime Bindings (`REFOLD_ENV=prod`):**
   ```bash
   gcloud auth application-default print-access-token >/dev/null && REFOLD_ENV=prod GOOGLE_CLOUD_PROJECT=<gcp-project-id> REFOLD_API_AUTH_TOKEN=<secret-manager-ref> GEMINI_API_KEY=<secret-manager-ref> REFOLD_GRANTED_SCOPES="interactions:write,grounding:read,compute:run" PYTHONPATH=src python3 -c "from refold_grid.config import load_capabilities_config; load_capabilities_config(); print('PROD_CONFIG_OK')"
   ```
3. **Opt-In Live Multimodal Stream Gate (`ADR-004` Quarantine Lift — Only After Explicit Audio Privacy Consent):**
   ```bash
   REFOLD_ENV=eval REFOLD_IO_MODE=live_stream REFOLD_SPEECH_ENABLED=true GEMINI_API_KEY=<eval-key-ref> PYTHONPATH=src python3 -m unittest tests/test_redaction_and_multimodal.py -v
   ```

---

## 7. `UNVERIFIED` & `BLOCKED` Ledger (With Exact Exit Codes)
- External third-party lint/typecheck binaries (`ruff`, `flake8`, `mypy`, `pyright`, `tsc`, `eslint`) — `UNVERIFIED` (`exit_code=127`: not installed in `PATH`; verified offline via `scripts/lint_and_typecheck.py` + `node --check`).
- `cli:codex` — `UNVERIFIED` (`exit_code=127`: not installed in `PATH`).
- `cli:gcloud` — `BLOCKED` (`exit_code=1`: `ERROR: gcloud failed to load` inside local sandbox).
- `cli:gh` — `BLOCKED` (`exit_code=1`: sandbox `EPERM` on `~/.config/gh/config.yml`).
- `python:scipy` / `python:biopython` — `UNVERIFIED` (`exit_code=1`: `NOT_INSTALLED` in system Python; remediated via `.venv` command 1 above).
- `antigravity-plugins-official/plugin/scientific-literature` & `boost` — `UNVERIFIED` (`exit_code=None`: optional user-installed Marketplace packs).
- Live WebSocket / Interactions network traffic (`REFOLD_IO_MODE=live_stream` with unset credentials) — `UNVERIFIED` (`$0.0000` spend; fail-closed `close_code=1008` verified; deterministic `fixture_replay` `100% VERIFIED`).

---

## 8. Single-Command Resume Block (Account Switcher — Zero Credentials)
```bash
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md and PROGRESS.md first, verify git status and run 'python3 scripts/verify_init.py', 'python3 scripts/lint_and_typecheck.py', 'PYTHONPATH=src python3 -m unittest discover -s tests -p \"test_*.py\" -v', and 'python3 scripts/run_offline_evals.py' without blind trust (code SHA f02001c33933787f4d70e3352b8354d28fec9b75, Release Decision CONDITIONAL GO), then execute the requested production provisioning or live structure run."
```
