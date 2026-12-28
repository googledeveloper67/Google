# ReFold-Grid

Zero-hardcoded, stateful scientific candidate verification, multi-objective Pareto screening, and adversarial falsification grid built on the **Gemini Interactions API** (`google-genai >= 2.0.0`) and **Live API** multimodal adapters.

> **Domain-Agnostic Descriptor Note:** Although the bundled offline benchmark screens an engineered PETase hydrolase **biocatalyst** (`PDB: 7SH6`) using structural/thermodynamic metrics (`plddt_mean`, `pae_interface`, `ddg_kcal_mol`, `solubility_score`), ReFold-Grid's Pareto engine and falsification critic are domain-agnostic—replacing [`config/invariants.json`](./config/invariants.json) and [`config/falsification_rules.json`](./config/falsification_rules.json) re-targets the exact same pipeline to solid/liquid **electrolyte** or inorganic **catalyst** screening (e.g., ionic conductivity, electrochemical stability window, overpotential, adsorption free energy) without modifying `src/refold_grid/`.

---

## 90-Second Judge Quickstart (`$0.0000` Spend / Zero Network Required)

Run the entire deterministic replay and verification stack from a clean checkout:

```bash
# 1. One-shot judge replay: 5-trap falsification + SVG Pareto state + PII redaction + 1008/prod fail-closed guards
python3 scripts/demo_replay.py

# 2. Schema, skill SHA256 lockfile, ADR, and secret-hygiene gate
python3 scripts/verify_init.py

# 3. Python AST lint, 100% public type-annotation check, zero-slop UI rules, and JS syntax check
python3 scripts/lint_and_typecheck.py

# 4. Offline evaluation & byte-identical replay suite + 29-test unit/boundary suite
python3 scripts/run_offline_evals.py
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
```

---

## Repository Layout

- [`SUBMISSION.md`](./SUBMISSION.md) — Buildathon submission dossier (architecture, non-cosmetic Gemini capabilities, `CONDITIONAL GO` honesty, telemetry deltas).
- [`STATUS.md`](./STATUS.md) & [`PROGRESS.md`](./PROGRESS.md) — Current release snapshot, `UNVERIFIED`/`BLOCKED` ledger, production remediation commands, and `AGY_ACCOUNT` handoff pointer.
- [`config/`](./config/) — JSON Schemas and declarative configs for 6 capability tiers (`capabilities.json`), provenance (`provenance_policy.json`), 5-stage pipeline (`pipeline.json`), invariants (`invariants.json`), falsification rubric (`falsification_rules.json`), zero-slop UI tokens (`design_tokens.json`), and multimodal streams (`multimodal.json`).
- [`src/refold_grid/`](./src/refold_grid/) — Frozen, audited runtime package (`14` modules, `0` hardcoded model IDs, `100%` public type annotations).
- [`.agents/skills/`](./.agents/skills/) & [`skills.lock.json`](./skills.lock.json) — `8` workspace-scoped Apache-2.0 `google/skills` (`57` files SHA256-locked).
- [`evals/`](./evals/) & [`tests/`](./tests/) — Seeded 7-candidate benchmark (`2` Pareto survivors + `5` biophysical/active-site traps), multimodal replay fixtures, and `29` deterministic unit/contract tests.
- [`docs/adrs/adrs.json`](./docs/adrs/adrs.json) — `13` machine-readable Good Cop / Bad Cop Architecture Decision Records.
