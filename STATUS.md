# STATUS.md — ReFold-Grid Buildathon Submission & Release Audit Snapshot

- **Last Updated:** 2026-12-28T15:14:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Audited Runtime Code Commit SHA:** `f02001c33933787f4d70e3352b8354d28fec9b75` (`main`, **FROZEN** — `0` line diffs under `src/refold_grid/`)
- **Phase 4 Release Audit Ledger SHA:** `fb45a6682b9b3bc64e56b3528203432257185173` (`main`)
- **Phase 2 Pipeline Code SHA:** `e48b3dddfba6c729ce60298982e4a5a87e958baa` (`main`)
- **Phase 1 Engine Code SHA:** `2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b` (`main`)
- **Phase 0 Baseline SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED`)
- **Final Release Decision:** **`CONDITIONAL GO`**
  - **Offline / Fixture-Replay & Buildathon Demo Scope (`REFOLD_ENV=dev|eval`, `REFOLD_IO_MODE=fixture_replay`):** **`GO`** (`100% VERIFIED`, `exit_code=0` across all 5 verification & demo gates).
  - **Live Cloud Run & `live_stream` WebSocket Execution (`REFOLD_ENV=prod`, `REFOLD_IO_MODE=live_stream`):** **`BLOCKED` locally / `CONDITIONAL GO` for deployment** (`GEMINI_API_KEY=false`, `GOOGLE_CLOUD_PROJECT=false`, `REFOLD_API_AUTH_TOKEN=false`, `gcloud` ADC `exit_code=1`; zero source rework required—gated strictly on Section 6 provisioning).
- **Buildathon Submission Package:** [`SUBMISSION.md`](./SUBMISSION.md), [`README.md`](./README.md) (with domain-agnostic biocatalyst/electrolyte/catalyst clarification), and [`scripts/demo_replay.py`](./scripts/demo_replay.py).
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets / Non-Fixture PII Stored on Disk or Git History:** `0`.

---

## 1. Frozen Codebase, Provenance & Secret/PII Audit Summary
- **Runtime Freeze Proof:** `git diff f02001c33933787f4d70e3352b8354d28fec9b75 -- src/refold_grid/` is completely empty (`RUNTIME_SRC_FROZEN=true`).
- **Secret, Credential & PII Hygiene:** `0` secret regex hits across `git log -p --all` and working tree; `.env` absent (`DOTENV_ABSENT=true`); `0` personal email/phone PII in non-fixture source/docs; `56/56` JSON-referenced env vars present in `.env.example`.
- **Runtime AST & Skill Lock:** `0` hardcoded model IDs, `0` legacy `.outputs`/`response_mime_type`/`2026-05-07` references, `0` `subprocess` imports across all `13` compute/orchestration/UI modules (`skills.py:10` allowlisted `[binary, "--help"]` with `shell=False` only), and `57/57` `.agents/skills/*` files SHA256-verified against `skills.lock.json`.

---

## 2. Clean-State Verification & Buildathon Demo Stack Ledger
| Gate | Command | Status | Exit Code | Wall Time | Observed Result |
|---|---|---|---:|---:|---|
| **Gate 0 — One-Shot Buildathon Judge Replay** | `python3 scripts/demo_replay.py` | `VERIFIED` | `0` | `0.0087s` | `PASS` (`2/2` Pareto survivors, `5/5` traps killed, `7` SVG nodes, `redacted=3`, `prod` + WebSocket `1008` + HTTP `400` fail-closed) |
| **Gate 1 — Manifest, Schema, Non-Overlap, ADRs & Skill Lock** | `python3 scripts/verify_init.py` | `VERIFIED` | `0` | `0.4860s` | `20 pass, 0 fail, 5 unverified/blocked` (`13` ADRs valid) |
| **Gate 2 — Python AST Lint, Public Annotations, Zero-Slop UI & JS Syntax** | `python3 scripts/lint_and_typecheck.py` | `VERIFIED` | `0` | `0.0811s` | `PASS (0 errors)`; `100%` public fn/method annotations; `node --check workbench.js` `exit_code=0` |
| **Gate 3 — Deterministic, Auth, Negative, Multimodal, Redaction & SSE Suite** | `PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v` | `VERIFIED` | `0` | `0.7738s` | `29/29 OK` (`0.556s` runner; `0.0%` error rate) |
| **Gate 4 — Offline Eval & Seeded 5-Trap Falsification Replay** | `python3 scripts/run_offline_evals.py` | `VERIFIED` | `0` | `0.0819s` | `4/4 PASS` (`survived=2`, `killed=5`, `replay_identical=True`, `cost_usd=0.0000`) |

---

## 3. Telemetry & Regression Deltas (Fixture-Replay vs. Live-Gated Split)

### 3A. Deterministic Offline / Fixture-Replay Runs (`REFOLD_IO_MODE=fixture_replay`, `REFOLD_ENV=dev|eval`)
| Metric | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4/5 Audit | Numeric Delta (`Final - P3`) | Numeric Delta (`Final - Baseline`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`verify_init.py` Passing Checks** | `16` (`19` post-ledger) | `19` | `20` | `20` | `20` (`0` fail) | `0` (`0` regressions) | `+4` vs initial P0 |
| **Unit / Contract Test Count** | `0` | `16/16` | `22/22` | `29/29` | `29/29` | `0` | `+13` (`+81.25%`) vs P1 |
| **Test Suite Error / Failure Rate** | `N/A` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` |
| **Unit Test Runner Latency** | `N/A` | `0.410s` | `0.473s` | `2.288s` | `0.556s` (`0.7738s` wall) | `-1.732s` (`-75.7%` runner) | `+0.146s` (`+35.6%`) vs P1 |
| **Offline Eval Pass Rate & Latency** | `0` | `3/3` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`, `0.0819s`) | `0.0%` pass delta | `+1` case vs P1 |
| **Fixture Billed Tokens / Cost (USD)** | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` tokens / `$0.0000` | `$0.0000` (`16k..262k` ceilings active) |
| **Seeded Trap Falsification Catch Rate** | `N/A` | `N/A` | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `0.0%` | `0.0%` vs P2 |
| **Pareto Survivor Retention / False-Positive Rate** | `N/A` | `N/A` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `0.0%` | `0.0%` vs P2 |

### 3B. Live-Gated / Production Provisioning Checks (Explicitly `BLOCKED` Without Credentials — Never Faked)
| Live Target | Credential / IAM Probe Result | Runtime Guard Behavior | Live Execution Status | Billed Spend |
|---|---|---|---|---:|
| **Live Cloud Run (`REFOLD_ENV=prod`)** | `GOOGLE_CLOUD_PROJECT=false`, `GEMINI_API_KEY=false`, `REFOLD_API_AUTH_TOKEN=false`, `gcloud` ADC `exit_code=1` | **`VERIFIED FAIL-CLOSED`** (`MissingCredentialOrScopeError`) | **`BLOCKED`** (missing live credentials + sandbox `gcloud` block) | `$0.0000` |
| **Live WebSocket `BidiGenerateContent` (`REFOLD_IO_MODE=live_stream`)** | `GEMINI_API_KEY=false`, `GOOGLE_APPLICATION_CREDENTIALS=false` | **`VERIFIED FAIL-CLOSED`** (`MultimodalTransportError`, `close_code=1008`) | **`BLOCKED` / `QUARANTINED`** (`ADR-004` consent + missing credentials) | `$0.0000` |
| **Batch / Managed Agent Compute (`cloud_run_job`, `gke_batch_sandbox`)** | `REFOLD_SANDBOX_BACKEND=disabled` (`deny_all` egress default) | **`GATED`** (`forbidden_backends` rejects local subprocess) | **`BLOCKED`** locally (`gcloud` `exit_code=1`) | `$0.0000` |

---

## 4. Final Good Cop / Bad Cop Adjudication (`ADR-001`..`ADR-013`)
- **`MERGED / VERIFIED` (`11/13`):** `ADR-001`..`ADR-003`, `ADR-005`..`ADR-007`, `ADR-009`..`ADR-013` (all schema, AST, replay, redaction, and UI/SSE contract checks `exit_code=0`).
- **`QUARANTINED (Enforced)` (`1/13`):** `ADR-004` (Live WebSocket audio disabled by default; fails closed with `close_code=1008` without credentials + consent).
- **`REJECTED (Enforced)` (`1/13`):** `ADR-008` (Unbounded session swarms, unpinned remote skill scripts, and copyleft/unlicensed external code blocked).

---

## 5. 90-Second Offline-Replay Demo Checklist (`$0.0000` Quota / Zero Network)
1. **`[00s–20s]` One-Shot 4-Pillar Judge Replay (`~0.01s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && python3 scripts/demo_replay.py
   ```
   *Verifies:* `2/2` Pareto survivors (`CAND-PARETO-ALPHA`, `CAND-PARETO-BETA`), `5/5` traps killed with exact `kill_codes`, byte-identical CSV `SHA256`, `7` accessible SVG nodes (`circle [PASS]` vs `cross [KILL]`), `3` PII/secret redactions across TTS/SSE, and fail-closed `prod` + WebSocket `1008` + HTTP `400` traversal guards.
2. **`[20s–45s]` Schema, Skill SHA256 Lock, ADRs & Zero-Slop AST/JS Lint (`~0.6s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && python3 scripts/verify_init.py && python3 scripts/lint_and_typecheck.py
   ```
3. **`[45s–70s]` Offline Eval & Seeded Trap Falsification Suite (`~0.1s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && python3 scripts/run_offline_evals.py
   ```
4. **`[70s–90s]` Full 29-Test Deterministic Unit, Negative-Auth & Wire-Protocol Suite (`~0.8s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
   ```

---

## 6. Exact Production Remediation Commands (To Unblock Live Cloud `GO`)
1. **Provision Isolated Virtualenv with Scientific Extras & External Static Analyzers (`ruff`, `mypy`, `scipy`, `biopython`):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && uv venv .venv && uv pip install --python .venv/bin/python -e ".[genai,science,dev]" ruff mypy && .venv/bin/ruff check src tests scripts && .venv/bin/mypy --strict src/refold_grid && .venv/bin/pytest -q
   ```
2. **Verify Unsandboxed `gcloud` & Inject Secret Manager Runtime Scopes (`REFOLD_ENV=prod`):**
   ```bash
   gcloud auth application-default print-access-token >/dev/null && REFOLD_ENV=prod GOOGLE_CLOUD_PROJECT=<gcp-project-id> REFOLD_API_AUTH_TOKEN=<secret-manager-ref> GEMINI_API_KEY=<secret-manager-ref> REFOLD_GRANTED_SCOPES="interactions:read_write,provenance:verify,telemetry:write" PYTHONPATH=src python3 -c "from refold_grid.config import load_runtime_config; load_runtime_config(); print('PROD_CONFIG_OK')"
   ```
3. **Opt-In Live Multimodal Stream Gate (`ADR-004` Quarantine Lift — Only After Explicit Audio Privacy Consent):**
   ```bash
   REFOLD_ENV=eval REFOLD_IO_MODE=live_stream REFOLD_SPEECH_ENABLED=true GEMINI_API_KEY=<eval-key-ref> PYTHONPATH=src python3 -m unittest tests/test_redaction_and_multimodal.py -v
   ```

---

## 7. Explicit `UNVERIFIED` & `BLOCKED` Ledger (With Exact Exit Codes)
- **Live Cloud Run & `live_stream` WebSocket Execution** — **`BLOCKED`** (`GEMINI_API_KEY=false`, `GOOGLE_CLOUD_PROJECT=false`, `REFOLD_API_AUTH_TOKEN=false`, `gcloud auth application-default print-access-token` `exit_code=1`).
- `cli:ruff` / `cli:mypy` / `cli:tsc` / `cli:pyright` / `cli:eslint` / `cli:flake8` / `cli:codex` — **`UNVERIFIED`** (`exit_code=127`: not installed in `PATH`).
- `cli:gcloud` — **`BLOCKED`** (`exit_code=1`: `ERROR: gcloud failed to load` in local sandbox).
- `cli:gh` — **`BLOCKED`** (`exit_code=1`: sandbox `EPERM` on `~/.config/gh/config.yml`).
- `python:scipy` / `python:biopython` — **`UNVERIFIED`** (`exit_code=1`: `NOT_INSTALLED` in system Python).
- `antigravity-plugins-official/plugin/scientific-literature` & `boost` — **`UNVERIFIED`** (`exit_code=None`: optional user-installed Marketplace packs).

---

## 8. Active Workspace-Scoped Skill Digests (`.agents/skills/`)
- `gemini-interactions-api`: `5e1eba02749ac7d02069dcf036409e0c9140971114eef87d73a5d98c1d760ef7`
- `gemini-live-api`: `97dd713842054e97f65854fbca5d93ad0522ed0f486d7d6f5eead58127b444ee`
- `gemini-agents-api`: `c40863f8bb840041d3b58872bba185caa9ef3ac9da1b09918b829414e82fc7e2`
- `gemini-api`: `5d0cf5bb24cc78b94b97ae3a503c1f91395b58e9ec5db694403fae5cdad15b12`
- `gke-batch-hpc`: `3c92cb74b5a291dd6a6271d5a0341980227ae6844dccc12ad59e48c3b1287fce`
- `cloud-run-basics`: `9954204a5bf90c1e010a08b16b0501c88227dc2db47cac3f14896195ef81ce7d`
- `iam-helper-for-policy-management`: `2b88f63d4a8c2310e5db5390a5ea334dbaddc307c3f1919c5e1725292c1acfa5`
- `agent-platform-eval-flywheel`: `d4e20ecb18e912d926aeb2b4b8a254c6d241caf19ccef743d1de570e8a738ac8`

---

## 9. Single-Command Resume Pointer (Account Switcher — Zero Credentials)
```bash
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md, SUBMISSION.md, and PROGRESS.md first, verify 'git diff f02001c33933787f4d70e3352b8354d28fec9b75 -- src/refold_grid/' is empty, and run 'python3 scripts/demo_replay.py', 'python3 scripts/verify_init.py', 'python3 scripts/lint_and_typecheck.py', 'python3 scripts/run_offline_evals.py', and 'PYTHONPATH=src python3 -m unittest discover -s tests -p \"test_*.py\" -v' without blind trust (Release Decision CONDITIONAL GO; live Cloud Run/WebSocket BLOCKED pending credentials), then execute live cloud provisioning or judge demonstration."
```
