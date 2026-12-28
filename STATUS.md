# STATUS.md — ReFold-Grid Current State Snapshot

- **Last Updated:** 2026-12-28T14:22:00+05:30
- **Workspace Root:** `/Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid`
- **Phase 2 Pipeline Commit SHA:** `e48b3dddfba6c729ce60298982e4a5a87e958baa` (`main`)
- **Phase 1 Engine Commit SHA:** `2c778247e0ac43bc1a1ac9d2f2808f6117d82d6b` (`main`)
- **Phase 0 Baseline Commit SHA:** `778fa624e9dd2b9dabcb242b2c81014f78cd0001` (`main`)
- **Upstream `google/skills` Commit SHA:** `d2539b36e10eaa0bdf82cd317e7c2474e36b86a1` (`Apache-2.0`)
- **Installed Science Plugin:** `antigravity-plugins-official/plugin/structural-biology` `v1.3.0` (`VERIFIED`)
- **Current Gate:** **PHASE 2 COMPLETE & VERIFIED** — deterministic replay, stage timeout/fallback, and 5-trap falsification regression suites passing (`exit_code=0`).
- **Global Path Mutation Status:** `false` (`~/.gemini/config/skills/` untouched at `86` symlinks).
- **Credentials / Secrets Stored on Disk:** `0`.

---

## 1. Phase 2 Scientific Pipeline Subsystems (`src/refold_grid/` + `config/`)
- **Non-Overlapping 5-Stage Artifact Guard (`src/refold_grid/artifacts.py` + `config/pipeline.json`):**
  1. `research_grounding` (`agent-research-grounding` -> `grounding.json`, wired with `google_search` tool & `fallback_unverified` timeout rule)
  2. `descriptor_extraction` (`agent-descriptor-extractor` -> `descriptors.json`, `fail_closed` timeout)
  3. `sandboxed_compute` (`agent-sandboxed-compute` -> `pareto_front.csv`, `pareto_front.json`, `invariants_log.json`, `compute_manifest.json`, wired with `DeclarativeSurrogateRunner` or `ManagedInteractionsSandboxRunner` `code_execution` tool, `fail_closed` timeout)
  4. `adversarial_falsification` (`agent-adversarial-falsifier` -> `falsification_report.json`, declarative rules + `background=True` `InteractionsAdversarialCritic`, `fail_closed` timeout)
  5. `verification_seal` (`agent-verification-auditor` -> `run_manifest.json` sealing SHA256 chain across all 8 artifacts)
- **Declarative Invariants & Falsification Rules:** `config/pipeline.schema.json`, `config/pipeline.json`, `config/invariants.json`, and `config/falsification_rules.json` (zero hardcoded thresholds, motifs, or model IDs in `.py`).

---

## 2. Verification & Regression Suite Metrics
| Gate / Suite | Command | Status | Exit Code | Observed Metrics |
|---|---|---|---|---:|---|
| **Gate 1 — Schema, Non-Overlap, Skill Lock & Ledger** | `python3 scripts/verify_init.py` | `VERIFIED` | `0` | `20 pass, 0 fail, 5 unverified/blocked` |
| **Gate 2 — Full Unit, Replay, Timeout & Falsification Suite** | `PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v` | `VERIFIED` | `0` | `22/22` tests passed in `0.473s` (`0` errors, `0` AST isolation or model-literal violations) |
| **Gate 3 — Offline Eval & Seeded 5-Trap Benchmark** | `python3 scripts/run_offline_evals.py` | `VERIFIED` | `0` | `4/4` cases passed (`candidates=7`, `pareto_rank1=4`, `survived=2` [`CAND-PARETO-ALPHA`, `CAND-PARETO-BETA`], `killed=5` [`TRAP-HYDRO-PATCH`, `TRAP-UNPAIRED-CYS`, `TRAP-STERIC-CLASH`, `TRAP-LOW-SOLUBILITY`, `TRAP-ASYNC-CRITIC-TRIAD`], `replay_identical=True`, `cost_usd=0.0000`) |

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
- `python:scipy` / `python:biopython` — `UNVERIFIED` (`exit_code=1`: `NOT_INSTALLED` in system Python; optional `[science]` extra)
- `antigravity-plugins-official/plugin/scientific-literature` & `boost` — `UNVERIFIED` (`exit_code=None`: optional Marketplace packs)
- Live cloud `google_search` / `code_execution` Interactions API calls (`GEMINI_API_KEY` unset) — `UNVERIFIED` (`$0.0000` spend; verified via deterministic transport & replay suites)

---

## 5. Remaining Queue
1. **[WAIT FOR USER]** Await next phase directive (e.g., Phase 3 interactive visualization / Mol* sidecar integration, live cloud deployment/IaC, or release audit).

---

## 6. Single-Command Resume Block (Account Switcher — Zero Credentials)
```bash
AGY_ACCOUNT=<account-name> agy --add-dir /Users/harshithgundela/.gemini/antigravity/scratch/ReFold-Grid -i "Read STATUS.md and PROGRESS.md first, run 'python3 scripts/verify_init.py', 'PYTHONPATH=src python3 -m unittest discover -s tests -v', and 'python3 scripts/run_offline_evals.py' to verify Phase 2 commit e48b3dddfba6c729ce60298982e4a5a87e958baa without blind trust, preserve zero-hardcoded contracts and ~/.gemini/config/skills/ isolation, and execute the next approved phase."
```
