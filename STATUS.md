# STATUS.md — ReFold-Grid Current State Snapshot

- **Last Updated:** 2026-12-28T14:15:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Phase 1 Engine Commit SHA:** `2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b` (`main`)
- **Phase 0 Baseline Commit SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED`)
- **Current Gate:** **PHASE 1 COMPLETE & VERIFIED** — awaiting explicit approval before Phase 2 (isolated batch/container compute & live evaluation flywheel).
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets Stored on Disk:** `0`.

---

## 1. Phase 1 Delivered Engine Modules (`src/refold_grid/`)
- `src/refold_grid/errors.py` — Typed fail-closed runtime, auth/scope, deprecation, interaction, concurrency, token-ceiling, retry, and provenance exceptions.
- `src/refold_grid/config.py` — Declarative loader for `config/capabilities.json` + `.env`/env (`40/40` env vars mapped in `.env.example`), enforcing fail-closed `REFOLD_GRANTED_SCOPES` & prod credentials, deprecation guards (`fail_closed` / `substitute_fallback`), and recursive secret redaction.
- `src/refold_grid/interactions.py` — Typed `InteractionsClientWrapper` (`google-genai >= 2.0.0`, verified `2.7.0`) supporting synchronous turns, `previous_interaction_id` chaining with turn-scoped parameter preservation, `background=True` exponential-backoff polling + timeout + cooperative `CancellationToken` (`client.interactions.cancel`), `steps` timeline normalization (`NormalizedStep`, `InteractionTimeline`), and polymorphic `response_format`.
- `src/refold_grid/router.py` — Policy-driven `ModelRouter` binding `task_class` -> `capability_tier` -> profile/env models with zero `if/else` model-name literals, per-tier `BoundedSemaphore` concurrency caps, pre-flight input/output token ceilings, and declarative retry backoff + automatic `fallback_model` promotion.
- `src/refold_grid/provenance.py` — Externalized `ProvenanceValidator` driven by `config/provenance.schema.json` + `config/provenance_policy.json`, requiring structured `evidence_refs` on every claim and rejecting malformed accessions or `VERIFIED` claims citing `UNVERIFIED`/`BLOCKED` sources.
- `src/refold_grid/skills.py` — Runtime-isolated 3-tier progressive skill & CLI store (`0` imports from `scripts/`, `tests/`, or `evals/` enforced by AST test).

---

## 2. Phase 1 Verification Ledger (Grounded Execution)
| Gate | Command | Status | Exit Code | Observed Result |
|---|---|---|---:|---|
| **Gate 1 — Schema, Skill Lockfile & Ledger Audit** | `python3 scripts/verify_init.py` | `VERIFIED` | `0` | `19 pass, 0 fail, 5 unverified/blocked` (`40/40` env vars mapped; 8 SHA256-locked skills; 8 ADRs) |
| **Gate 2 — Unit, Auth, Routing, Provenance & AST Isolation Suite** | `PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v` | `VERIFIED` | `0` | `Ran 16 tests in 0.410s — OK` (sync/chained/async/cancel `steps`, scope fail-closed, concurrency/token caps, retry+fallback, AST zero-import & zero-model-literal checks) |
| **Gate 3 — Dev-Only Offline Eval Fixture Suite** | `python3 scripts/run_offline_evals.py` | `VERIFIED` | `0` | `PASS (3 cases, cost_usd=0.0000)` (`fixture_sha256: 882ff361a2d0887b8757bf832f35067933b9723cd2db7e8ed1cfc6830466dc44`) |

---

## 3. Active Workspace-Scoped Skill Digests (`.agents/skills/`)
- `gemini-interactions-api`: `5e1eba02749ac7d02069dcf036409e0c9140971114eef87d73a5d98c1d760ef7`
- `gemini-live-api`: `97dd713842054e97f65854fbca5d93ad0522ed0f486d7d6f5eead58127b444ee`
- `gemini-agents-api`: `c40863f8bb840041d3b58872bba185caa9ef3ac9da1b09918b829414e82fc7e2`
- `gemini-api`: `5d0cf5bb24cc78b94b97ae3a503c1f91395b58e9ec5db694403fae5cdad15b12`
- `gke-batch-hpc`: `3c92cb74b5a291dd6a6271d5a0341980227ae6844dccc12ad59e48c3b1287fce`
- `cloud-run-basics`: `9954204a5bf90c1e010a08b16b0501c88227dc2db47cac3f14896195ef81ce7d`
- `iam-helper-for-policy-management`: `2b88f63d4a8c2310e5db5390a5ea334dbaddc307c3f1919c5e1725292c1acfa5`
- `agent-platform-eval-flywheel`: `d4e20ecb18e912d926aeb2b4b8a254c6d241caf19ccef743d1de570e8a738ac8`

---

## 4. `UNVERIFIED` & `BLOCKED` Ledger (With Exact Exit Codes)
- `cli:codex` — `UNVERIFIED` (`exit_code=127`: binary not installed in `PATH`)
- `cli:gcloud` — `BLOCKED` (`exit_code=1`: `ERROR: gcloud failed to load` inside local sandbox)
- `cli:gh` — `BLOCKED` (`exit_code=1`: sandbox `EPERM` opening `~/.config/gh/config.yml`)
- `python:scipy` / `python:biopython` — `UNVERIFIED` (`exit_code=1`: `NOT_INSTALLED` in system Python; declared in `pyproject.toml` optional `[science]` extra)
- `antigravity-plugins-official/plugin/scientific-literature` & `boost` — `UNVERIFIED` (`exit_code=None`: optional Marketplace packs)
- Live cloud `client.interactions.create` calls (`GEMINI_API_KEY` unset) — `UNVERIFIED` (`$0.0000` spend; exercised offline via transport protocol & fixtures)

---

## 5. Remaining Queue (Requires Explicit Phase 2 Approval)
1. **[WAIT FOR USER]** Await approval for Phase 2 (`sandboxed_execution` Cloud Run Job / GKE Batch adapter, structural-biology workflow adapters with Mol* sidecar links, and live budgeted eval flywheel).

---

## 6. Single-Command Resume Block (Account Switcher — Zero Credentials)
```bash
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md and PROGRESS.md first, run 'python3 scripts/verify_init.py', 'PYTHONPATH=src python3 -m unittest discover -s tests -v', and 'python3 scripts/run_offline_evals.py' to verify Phase 1 commit 2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b without blind trust, preserve zero-hardcoded contracts and ~/.gemini/config/skills/ isolation, and proceed only on approved Phase 2 items."
```
