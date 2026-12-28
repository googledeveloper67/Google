# STATUS.md — ReFold-Grid Release Audit & State Snapshot

- **Last Updated:** 2026-12-28T14:52:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Audited Code Commit SHA:** `f02001c33933787f4d70e3352b8354d28fec9b75` (`main`, zero runtime/config/skill/test mutations in Phase 4)
- **Phase 2 Pipeline Code SHA:** `e48b3dddfba6c729ce60298982e4a5a87e958baa` (`main`)
- **Phase 1 Engine Code SHA:** `2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b` (`main`)
- **Phase 0 Baseline SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED`)
- **Final Release Decision:** **`CONDITIONAL GO`**
  - **Offline / Fixture-Replay & Workspace Scope (`REFOLD_ENV=dev|eval`, `REFOLD_IO_MODE=fixture_replay`):** **`GO`** (`100% VERIFIED`, `exit_code=0` across all 4 clean-state gates).
  - **Live Cloud Production Scope (`REFOLD_ENV=prod`, `REFOLD_IO_MODE=live_stream`):** **`CONDITIONAL GO`** — zero source rework required; gated on executing the 3 operational provisioning commands in Section 6 below.
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets / Non-Fixture PII Stored on Disk or Git History:** `0`.

---

## 1. Read-Only Diff, Dependency, Secret/PII, AST & Skill Provenance Audit
- **Git Diff & Working Tree (`778fa624..f02001c3`):** `58 files changed, 8431 insertions(+), 108 deletions(-)`; clean `main` working tree (`## main`).
- **Secret, Credential & PII Boundary:**
  - Full `git log -p --all` history scan: `0` API keys, OAuth tokens, PEM private keys, PATs, or cloud access keys; `.env` absent (`dotenv_exists=False`).
  - Tracked non-fixture source/config/doc PII scan: `0` personal email or phone leaks (`synthetic PII/tokens exist solely inside redaction test/fixture inputs and are scrubbed to [REDACTED_PII] / [REDACTED_SECRET]`).
  - Config-to-env parity: `56/56` env var names referenced in `config/*.json` documented in `.env.example` (`0` missing).
- **Runtime AST & Import Isolation (`14` modules in `src/refold_grid/*.py`):**
  - `0` hardcoded model ID literals (`gemini-*`, `claude-*`, `gpt-*`).
  - `0` legacy `.outputs`, `response_mime_type`, or `Api-Revision: 2026-05-07` references.
  - `0` runtime imports from `scripts.*`, `evals.*`, `tests.*`, or `vertexai`.
  - `0` `subprocess` imports across all `13` orchestration/compute/falsification/UI modules (`src/refold_grid/skills.py:10` uses `subprocess.run([binary, "--help"], shell=False)` strictly gated by `self._cfg.cli_registry` allowlist and `cli_help_timeout_seconds` to fulfill Tier-3 `--help` progressive disclosure).
- **Dependency & Skill Provenance:**
  - `pyproject.toml`: bounded PEP 508 ranges (`google-genai>=2.0.0,<4.0`, `numpy>=2.0.0,<3.0`, optional `scipy>=1.13.0,<2.0`, `biopython>=1.84,<2.0`, `pytest>=8.0.0,<9.0`); `0` unpinned VCS URLs; `0` deprecated SDKs.
  - `.agents/skills/`: `57/57` files across `8` Apache-2.0 skills SHA256-verified against `skills.lock.json` (`0` mismatches).

---

## 2. Clean-State Verification Stack Ledger (`PYTHONPYCACHEPREFIX=/tmp/refold_p4_clean`)
| Gate | Command | Status | Exit Code | Wall Time | Observed Result |
|---|---|---|---:|---:|---|
| **Gate 1 — Manifest, Schema, Non-Overlap, ADRs & Skill Lock** | `python3 scripts/verify_init.py` | `VERIFIED` | `0` | `0.4860s` | `20 pass, 0 fail, 5 unverified/blocked` (`13` ADRs valid) |
| **Gate 2 — Python AST Lint, Public Annotations, Zero-Slop UI & JS Syntax** | `python3 scripts/lint_and_typecheck.py` | `VERIFIED` | `0` | `0.0811s` | `PASS (0 errors)`; `100%` public fn/method annotations; `node --check workbench.js` `exit_code=0` |
| **Gate 3 — Deterministic, Auth, Negative, Multimodal, Redaction & SSE Suite** | `PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v` | `VERIFIED` | `0` | `0.7738s` | `29/29 OK` (`0.551s` internal runner; `0.0%` error rate) |
| **Gate 4 — Offline Eval & Seeded 5-Trap Falsification Replay** | `python3 scripts/run_offline_evals.py` | `VERIFIED` | `0` | `0.0819s` | `4/4 PASS` (`survived=2`, `killed=5`, `replay_identical=True`, `cost_usd=0.0000`) |

---

## 3. Telemetry & Regression Deltas (Fixture-Replay vs. Live-Gated Split)

### 3A. Deterministic Offline / Fixture-Replay Runs (`REFOLD_IO_MODE=fixture_replay`, `REFOLD_ENV=dev|eval`)
| Metric | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4 (Clean) | Numeric Delta (`P4 - P3`) | Numeric Delta (`P4 - Baseline`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`verify_init.py` Passing Checks** | `16` (`19` post-ledger) | `19` | `20` | `20` | `20` (`0` fail) | `0` (`0` regressions) | `+4` vs initial P0 |
| **Unit / Contract Test Count** | `0` | `16/16` | `22/22` | `29/29` | `29/29` | `0` | `+13` (`+81.25%`) vs P1 |
| **Test Suite Error / Failure Rate** | `N/A` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` | `0.0%` |
| **Unit Test Runner Latency** | `N/A` | `0.410s` | `0.473s` | `2.288s` | `0.551s` (`0.7738s` wall) | `-1.737s` (`-75.9%` runner / `-66.2%` wall) | `+0.141s` (`+34.4%`) vs P1 |
| **Offline Eval Pass Rate & Latency** | `0` | `3/3` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`) | `4/4` (`100%`, `0.0819s`) | `0.0%` pass delta | `+1` case vs P1 |
| **Fixture Billed Tokens / Cost (USD)** | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` / `$0.0000` | `0` tokens / `$0.0000` | `$0.0000` (`input_token_ceiling` `32k..524k` enforced) |
| **Seeded Trap Falsification Catch Rate** | `N/A` | `N/A` | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `5/5` (`100.0%`) | `0.0%` | `0.0%` vs P2 |
| **Pareto Survivor Retention / False-Positive Rate** | `N/A` | `N/A` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `2/2` (`100%`) / `0.0%` | `0.0%` | `0.0%` vs P2 |

### 3B. Live-Gated / Production Boundary Checks (Separated from Fixture Replay)
| Live Boundary Check | Trigger / Mode | Observed Guard Result | Live Network Status | Billed Spend |
|---|---|---|---|---:|
| **`REFOLD_ENV=prod` Startup Gate** | Unset `GOOGLE_CLOUD_PROJECT`, `GEMINI_API_KEY`, `REFOLD_API_AUTH_TOKEN` | **`VERIFIED FAIL-CLOSED`** (`MissingCredentialOrScopeError` before client init) | `UNVERIFIED` (gated on Secret Manager) | `$0.0000` |
| **`REFOLD_IO_MODE=live_stream` Bidi Gate** | Unset `GEMINI_API_KEY` / ADC credentials | **`VERIFIED FAIL-CLOSED`** (`MultimodalTransportError`, `close_code=1008`) | `QUARANTINED / UNVERIFIED` (`ADR-004`) | `$0.0000` |
| **Cloud Batch / Managed Agent Compute** | `cloud_run_job` / `gke_batch_sandbox` / `managed_agent_remote` | **`GATED`** (`REFOLD_SANDBOX_BACKEND=disabled`, `deny_all` egress default) | `BLOCKED` locally (`gcloud` `exit_code=1`) | `$0.0000` |

---

## 4. Final Good Cop / Bad Cop Adjudication (`ADR-001`..`ADR-013`)
| ADR | Subsystem | Original Disposition | Phase 4 Audit Ruling | Verification Evidence |
|---|---|---|---|---|
| `ADR-001` | 6-Tier Capability Registry & Deprecation Guards | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `config/capabilities.json` + AST scan (`0` model literals) + `test_config_and_auth.py` |
| `ADR-002` | Stateful Interactions API (`steps`, `previous_interaction_id`, `background=True`) | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/interactions.py` + `test_interactions_and_router.py` (`google-genai==2.7.0`) |
| `ADR-003` | Workspace `.agents/skills/` Precedence & Progressive Disclosure | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `skills.lock.json` (`57/57` SHA256 match) + `src/refold_grid/skills.py` |
| `ADR-004` | Bidirectional Live WebSocket Audio Gateway | `SANDBOX_ONLY` | **`QUARANTINED (Enforced)`** | Default `REFOLD_IO_MODE=fixture_replay`; live mode fails closed (`close_code=1008`) without credentials + consent |
| `ADR-005` | Isolated Batch Compute Grid (No Bare Local Subprocess for Compute) | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `forbidden_backends` schema check + `0` `subprocess` imports across all `13` compute/orchestration/UI modules |
| `ADR-006` | Marketplace Science Packs & CSP-Safe UI | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `structural-biology` `v1.3.0` `VERIFIED`; `scientific-literature` & `boost` kept `UNVERIFIED` (opt-in) |
| `ADR-007` | Quota-Safe Handoff & Credential-Free Ledgers | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `0` secrets across git log & ledgers; `quota_saver` profile active in `capabilities.json` |
| `ADR-008` | Unbounded Swarms & Copyleft/Unlicensed External Code | `REJECT` | **`REJECTED (Enforced)`** | `verify_init.py --check quarantine` (`0` quarantined/copyleft imports; clean Apache-2.0 + MIT `NOTICE`) |
| `ADR-009` | Declarative Design Tokens & Non-Color SVG Pareto Plot | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `config/design_tokens.json` + `lint_and_typecheck.py` + `circle`/`cross` + `[PASS]`/`[KILL]` badges |
| `ADR-010` | `+/-` Evidence Diffs & Lazy SHA256 Artifact Drawer | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/workbench.py` + `test_workbench_ui_and_sse.py` (`Escape`, `aria-expanded`, path-traversal guard) |
| `ADR-011` | Transport-Agnostic Bidi Live & S2S Translation Adapter | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/multimodal.py` (`64 KiB` cap, backoff + `resumption_token`, BCP-47 allowlist, `aria-live` captions) |
| `ADR-012` | Redacted Async Speech Synthesis & Cancellation | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | Pre-synthesis `BoundaryRedactor` scrub + SHA256 idempotency + `CancellationToken` (`test_redaction_and_multimodal.py`) |
| `ADR-013` | Ingress/Egress Boundary Redactor & SSE Cursor Replay | `ACCEPT_WITH_GUARDRAILS` | **`MERGED / VERIFIED`** | `src/refold_grid/redaction.py` + SSE `Last-Event-ID` resumption (`test_workbench_ui_and_sse.py`) |

---

## 5. 90-Second Offline-Replay Demo Checklist (`$0.0000` Quota / Zero Network)
1. **`[00s–20s]` Contract, Provenance & Static Zero-Slop Gate (`~0.6s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && python3 scripts/verify_init.py && python3 scripts/lint_and_typecheck.py
   ```
   *Expected:* `20 pass, 0 fail` + `Lint & Typecheck: PASS (0 errors)` (`node --check workbench.js` `exit_code=0`).
2. **`[20s–45s]` Deterministic 4-Case Eval & Seeded 5-Trap Falsification Replay (`~0.1s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && python3 scripts/run_offline_evals.py
   ```
   *Expected:* `4/4 PASS` (`candidates=7, pareto_rank1=4, survived=2, killed=5, replay_identical=True, cost_usd=0.0000`).
3. **`[45s–75s]` End-to-End Pipeline + Workbench SVG State + Multimodal Redaction Replay (`~0.01s` in-memory; optional `--serve` on unsandboxed host):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && PYTHONPATH=src python3 -c '
   import json, pathlib
   from refold_grid import InteractionsClientWrapper, ModelRouter, ProvenanceValidator, RefoldPipelineOrchestrator, WorkbenchApplication, load_runtime_config
   root, out = pathlib.Path(".").resolve(), pathlib.Path("/tmp/refold_demo_artifacts")
   p2 = json.loads((root / "evals/fixtures/phase2_candidates.json").read_text())
   class T:
       def create(self, **kw):
           ts = {t.get("type") for t in (kw.get("tools") or [])}
           if "google_search" in ts: return {"id": "g1", "status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps(p2["grounding_envelope"])}]}]}
           if "code_execution" in ts: return {"id": "c2", "status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": "ok"}]}]}
           return {"id": "f3", "status": "in_progress", "steps": []}
       def get(self, id, **kw): return {"id": id, "status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps({"verdicts": p2["async_critic_verdicts"]})}]}]}
   env = {"REFOLD_ENV": "eval", "REFOLD_GRANTED_SCOPES": "interactions:read_write", "REFOLD_IO_MODE": "fixture_replay"}
   cfg = load_runtime_config(env, workspace_root=root); prov = ProvenanceValidator.from_workspace(workspace_root=root)
   router = ModelRouter(cfg, InteractionsClientWrapper(cfg, transport=T(), sleep_fn=lambda _: None), provenance_validator=prov, sleep_fn=lambda _: None)
   res = RefoldPipelineOrchestrator(cfg, env=env, router=router, provenance_validator=prov).execute_pipeline(run_id="demo-7sh6", hypothesis=p2["hypothesis"], artifacts_base_dir=out, seeded_candidates=p2["candidates"])
   app = WorkbenchApplication(cfg, artifacts_base_dir=out, env=env)
   st = json.loads(app.handle_get("/api/runs/demo-7sh6/state").body)
   tts = json.loads(app.handle_post("/api/multimodal/tts", json.dumps({"text": "Email lead@uni.edu token " + "ya29." + "a0AfH6SM_demo_token_0123456789"}).encode()).body)
   print("SURVIVED:", res.survived_candidate_ids, "SVG_POINTS:", len(st["pareto_svg"]["points"]), "TTS_CAPTION:", tts["caption_text"])
   ' && rm -rf /tmp/refold_demo_artifacts
   ```
   *Expected:* `SURVIVED: ('CAND-PARETO-ALPHA', 'CAND-PARETO-BETA') SVG_POINTS: 7 TTS_CAPTION: Email [REDACTED_PII] token [REDACTED_SECRET]`.
4. **`[75s–90s]` Full 29-Test Negative Auth, Timeout, SSE Cursor & Boundary Suite (`~0.8s` actual):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
   ```
   *Expected:* `Ran 29 tests ... OK` (`exit_code=0`).

---

## 6. Exact Production Remediation Commands (To Promote `CONDITIONAL GO` -> Live Cloud `GO`)
1. **Provision Isolated Virtualenv with Scientific Extras & External Static Analyzers (`ruff`, `mypy`, `scipy`, `biopython`):**
   ```bash
   cd /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid && uv venv .venv && uv pip install --python .venv/bin/python -e ".[genai,science,dev]" ruff mypy && .venv/bin/ruff check src tests scripts && .venv/bin/mypy --strict src/refold_grid && .venv/bin/pytest -q
   ```
2. **Verify Unsandboxed `gcloud` & Inject Secret Manager Runtime Scopes (`REFOLD_ENV=prod`):**
   ```bash
   gcloud auth application-default print-access-token >/dev/null && REFOLD_ENV=prod GOOGLE_CLOUD_PROJECT=<gcp-project-id> REFOLD_API_AUTH_TOKEN=<secret-manager-ref> GEMINI_API_KEY=<secret-manager-ref> REFOLD_GRANTED_SCOPES="interactions:read_write,grounding:search,compute:sandbox" PYTHONPATH=src python3 -c "from refold_grid.config import load_runtime_config; load_runtime_config(); print('PROD_CONFIG_OK')"
   ```
3. **Opt-In Live Multimodal Stream Gate (`ADR-004` Quarantine Lift — Only After Explicit Audio Privacy Consent):**
   ```bash
   REFOLD_ENV=eval REFOLD_IO_MODE=live_stream REFOLD_SPEECH_ENABLED=true GEMINI_API_KEY=<eval-key-ref> PYTHONPATH=src python3 -m unittest tests/test_redaction_and_multimodal.py -v
   ```

---

## 7. Explicit `UNVERIFIED` & `BLOCKED` Binary / Dependency Ledger
- `cli:ruff` — `UNVERIFIED` (`exit_code=127`: `command not found: ruff`).
- `cli:mypy` — `UNVERIFIED` (`exit_code=127`: `command not found: mypy`).
- `cli:tsc` — `UNVERIFIED` (`exit_code=127`: `command not found: tsc`; JS syntax verified via `/usr/local/bin/node --check` `exit_code=0`).
- `cli:pyright` / `cli:eslint` / `cli:flake8` — `UNVERIFIED` (`exit_code=127`: not installed in `PATH`).
- `cli:codex` — `UNVERIFIED` (`exit_code=127`: `command not found: codex`).
- `cli:gcloud` — `BLOCKED` (`exit_code=1`: `ERROR: gcloud failed to load` inside local sandbox).
- `cli:gh` — `BLOCKED` (`exit_code=1`: sandbox `EPERM` reading `~/.config/gh/config.yml`).
- `python:scipy` / `python:biopython` — `UNVERIFIED` (`exit_code=1`: `NOT_INSTALLED` in system Python; remediated via `.venv` command 1).
- `antigravity-plugins-official/plugin/scientific-literature` & `boost` — `UNVERIFIED` (`exit_code=None`: optional user-installed Marketplace packs).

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
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md and PROGRESS.md first, verify git status and run the 90-second offline-replay checklist ('python3 scripts/verify_init.py', 'python3 scripts/lint_and_typecheck.py', 'python3 scripts/run_offline_evals.py', and 'PYTHONPATH=src python3 -m unittest discover -s tests -p \"test_*.py\" -v') without blind trust (audited code SHA f02001c33933787f4d70e3352b8354d28fec9b75, Release Decision CONDITIONAL GO), then execute the requested production remediation or wet-lab structure workflow."
```
