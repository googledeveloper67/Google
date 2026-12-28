# ReFold-Grid — Buildathon Submission Dossier

- **Audited Runtime Code Commit:** `f02001c33933787f4d70e3352b8354d28fec9b75` (`main`, frozen — zero post-audit edits to `src/refold_grid/`)
- **Release Audit Verdict:** **`CONDITIONAL GO`** (`GO` for deterministic offline/fixture-replay & workspace integration; `CONDITIONAL GO` for live Cloud Run / WebSocket `live_stream` pending Secret Manager credentials and unsandboxed `gcloud` IAM — see [STATUS.md](./STATUS.md) and [PROGRESS.md](./PROGRESS.md)).
- **One-Command Judge Verification (`< 0.1s`, `$0.0000` spend):**
  ```bash
  python3 scripts/demo_replay.py
  ```

---

## 1. Problem Statement & Domain-Agnostic Scope

Computational screening pipelines for functional molecules routinely fail in wet-lab validation because single-pass LLM wrappers optimize a single scalar score, hallucinate literature citations, silently drop biophysical/electrochemical constraints, and conflate prose fluency with physical validity.

**ReFold-Grid** replaces prose-driven candidate ranking with a **zero-hardcoded, 5-stage stateful verification & adversarial falsification grid**:
1. Grounded literature/structure evidence extraction with fail-closed provenance checking.
2. Canonical descriptor extraction under strict non-overlapping stage artifact ownership.
3. Multi-objective Pareto front computation emitting versioned CSV/JSON/manifest artifacts (zero prose).
4. Asynchronous adversarial falsification actively attempting to **kill** top-ranked candidates against declarative rules + async critic turns.
5. Zero-slop tabular/SVG scientific workbench with ingress/egress PII & secret scrubbing and multimodal lab adapters.

> **Domain-Agnostic Clarification (Biocatalyst vs. Electrolyte / Heterogeneous Catalyst Metrics):** Although the bundled offline benchmark screens an engineered PETase hydrolase **biocatalyst** (`PDB: 7SH6`) using folding/stability descriptors (`plddt_mean`, `pae_interface`, `ddg_kcal_mol`, `solubility_score`), ReFold-Grid's Pareto sorter and falsification engine are completely domain-agnostic—swapping [`config/invariants.json`](./config/invariants.json) and [`config/falsification_rules.json`](./config/falsification_rules.json) re-targets the exact same pipeline to liquid/solid **electrolyte** or inorganic **catalyst** descriptors (e.g., ionic conductivity, oxidative stability window, overpotential, adsorption $\Delta G$) with zero Python code changes.

---

## 2. System Architecture & Non-Overlapping Ownership

```mermaid
flowchart LR
    H["Hypothesis + Seeded Candidates"] --> S1["Stage 1: Research Grounding\n(google_search + ProvenanceValidator)\nowns: grounding.json"]
    S1 --> S2["Stage 2: Descriptor Extraction\n(Canonical + Bounds Check)\nowns: descriptors.json"]
    S2 --> S3["Stage 3: Surrogate Compute\n(code_execution + Pareto Rank)\nowns: pareto_front.csv/.json, invariants.log"]
    S3 --> S4["Stage 4: Async Falsification\n(background=True + Rule Rubric)\nowns: falsification_report.json"]
    S4 --> S5["Stage 5: Verification Auditor\n(SHA256 Manifest + Replay Gate)\nowns: run_manifest.json"]
    S5 --> WB["Zero-Slop Workbench & BoundaryRedactor\n(SVG Frontier + +/-/= Diffs + SSE + Bidi/S2S/TTS)"]
```

- **Zero Hardcoded Logic:** Every model ID, routing profile (`standard` vs. `quota_saver`), thinking budget, concurrency cap, input token ceiling (`16k..262k`), invariant threshold, design token, and redaction regex is loaded from validated JSON schemas under [`config/`](./config/) + environment variables documented in [`.env.example`](./.env.example).
- **Workspace-Scoped Skill Precedence:** `8` non-deprecated Apache-2.0 skills from `google/skills` (`d2539b36e10eaa0bdf82cd317e7c2474e36b86a1`) are vendored into `.agents/skills/` (`57/57` files SHA256-locked in [`skills.lock.json`](./skills.lock.json)) without mutating global `~/.gemini/config/skills/`.

---

## 3. Why Every Gemini Capability Is Structurally Non-Cosmetic

| Capability / API Primitive | Bound Tier & Config | Structural Role in ReFold-Grid (What Breaks Without It) |
|---|---|---|
| **Interactions API (`client.interactions.create`, `steps`, polymorphic `response_format`)** | Tiers 1–4 (`google-genai >= 2.0.0`, verified `2.7.0`) | Parses typed `thought` vs. `model_output` vs. tool steps into schema-validated provenance claims; rejects legacy `.outputs` and `response_mime_type` fail-closed. |
| **Server-Managed State (`previous_interaction_id`)** | `orchestration` & `deep_async_verification` | Chains multi-stage grounding context into structural critique turns without re-serializing multi-megabyte candidate transcripts or invalidating prefix caches. |
| **Async Background Execution (`background=True` + `interactions.get` backoff polling)** | `deep_async_verification` (`Stage 4` critic) | Prevents HTTP gateway timeouts during multi-candidate catalytic-triad / active-site falsification; supports deterministic poll caps and cancellation. |
| **Grounded Search (`google_search`) + Fail-Closed Provenance** | `Stage 1` (`agent-research-grounding`) | Anchors baseline accessions (`UniProt P0DOW4`, `PDB 7SH6`); `ProvenanceValidator` raises `ProvenanceValidationError` if any `VERIFIED` claim cites an `UNVERIFIED` locator. |
| **Sandboxed Quantitative Runner (`code_execution` / Isolated Batch Grid)** | `Stage 3` (`sandboxed_execution`) | Enforces `ADR-005` (`forbidden_backends: [local_subprocess, python_isolated_flag, host_shell]`) while computing deterministic multi-objective dominance ranks. |
| **Live WebSocket `BidiGenerateContent` + S2S Translation + Async TTS** | `speech_translation` (`multimodal.py`) | Enables hands-free wet-lab/glovebox voice queries (`64 KiB` frame cap, barge-in, `resumption_token` reconnect), BCP-47 multilingual lab translation (`<= 600ms` budget), and PII-scrubbed spoken summaries with mandatory `aria-live="polite"` captions. |

---

## 4. Radical `CONDITIONAL GO` Honesty

We do not claim live production readiness where credentials or host binaries are absent:
- **`GO` (100% Verified Offline & In-Memory Wire Protocol):**
  - `20/20` schema, skill-lock, ADR, and secret checks (`python3 scripts/verify_init.py` -> `exit_code=0`).
  - `0` AST/annotation/zero-slop errors + `node --check workbench.js` (`python3 scripts/lint_and_typecheck.py` -> `exit_code=0`).
  - `29/29` unit, negative-auth, timeout, SSE `Last-Event-ID`, multimodal, and PII/secret redaction tests (`exit_code=0` in `0.551s`).
  - `4/4` offline eval cases + `5/5` (`100.0%`) seeded trap falsification catch rate + `2/2` (`100.0%`) Pareto survivor retention (`python3 scripts/run_offline_evals.py` -> `exit_code=0`).
- **`BLOCKED` / `UNVERIFIED` / `QUARANTINED` (Explicitly Logged, Never Faked):**
  - **Live Cloud Run & `live_stream` WebSocket Execution:** **`BLOCKED`** in the uncredentialed local sandbox (`GEMINI_API_KEY` / `GOOGLE_CLOUD_PROJECT` unset; `gcloud` `exit_code=1`). Verified fail-closed: `REFOLD_ENV=prod` raises `MissingCredentialOrScopeError` and `REFOLD_IO_MODE=live_stream` raises `MultimodalTransportError` (`close_code=1008`).
  - **Optional External Static Analyzers (`ruff`, `mypy`, `tsc`) & Scientific Extras (`scipy`, `biopython`):** **`UNVERIFIED`** (`exit_code=127` / `NOT_INSTALLED` in system Python; exact `uv venv` remediation command provided in [`STATUS.md`](./STATUS.md)).

---

## 5. Multi-Phase Telemetry, Cost & Catch-Rate Ledger

| Metric | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4/5 Clean Audit | Delta (`Final - P3`) |
|---|---:|---:|---:|---:|---:|---:|
| **`verify_init.py` Passing Checks** | `16` (`19` post-ledger) | `19` | `20` | `20` | `20` (`0` fail) | `0` (`0` regressions) |
| **Unit / Contract Test Suite** | `0` | `16/16` | `22/22` | `29/29` | `29/29` (`0.0%` err) | `0` failures |
| **Unit Runner Latency** | `N/A` | `0.410s` | `0.473s` | `2.288s` | `0.551s` (`0.7738s` wall) | `-1.737s` (`-75.9%`) |
| **Offline Eval Suite** | `0` | `3/3` | `4/4` | `4/4` | `4/4` (`0.0819s`) | `0.0%` error delta |
| **One-Shot `demo_replay.py`** | `N/A` | `N/A` | `N/A` | `N/A` | `PASS` (`<0.05s`) | All 4 pillars verified |
| **Seeded Trap Falsification Catch Rate** | `N/A` | `N/A` | `5/5` (`100%`) | `5/5` (`100%`) | `5/5` (`100.0%`) | `0.0%` (`0.0%` false-positive kill rate) |
| **Live Cloud / LLM Spend (USD)** | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` | `$0.0000` (`quota_saver` ready) |

---

## 6. Traceability Links
- **Live Release State, 90s Replay Checklist, Remediation & `AGY_ACCOUNT` Resume Pointer:** [`STATUS.md`](./STATUS.md)
- **Chronological Phase 0–5 Execution & Audit Log:** [`PROGRESS.md`](./PROGRESS.md)
- **Machine-Readable Good Cop / Bad Cop Subsystem ADRs (`ADR-001`..`ADR-013`):** [`docs/adrs/adrs.json`](./docs/adrs/adrs.json)
- **UI & Multimodal Latency/Reconnect/Accessibility Review:** [`docs/UI_AND_MULTIMODAL_REVIEW.md`](./docs/UI_AND_MULTIMODAL_REVIEW.md)
