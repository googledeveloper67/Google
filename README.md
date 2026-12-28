# ReFold-Grid (Phase 0 Initialization Gate)

Zero-hardcoded agentic architecture & scientific verification workspace initialized at Phase 0.

## Initialized Artifacts
- **Capability Registry & Schema:** [`config/capabilities.schema.json`](./config/capabilities.schema.json), [`config/capabilities.json`](./config/capabilities.json), and [`.env.example`](./.env.example) mapping all 6 capability tiers (`fast_triage`, `interactive_coding`, `orchestration`, `deep_async_verification`, `speech_translation`, `sandboxed_execution`) with runtime profile swapping (`standard` / `quota_saver`) and fail-closed deprecation guards.
- **Workspace-Scoped Skills (Priority #1 & #2):** 8 Apache-2.0 `google/skills` bound under `.agents/skills/` and SHA256-locked in [`skills.lock.json`](./skills.lock.json) + [`.agents/skills.json`](./.agents/skills.json) without mutating `~/.gemini/config/skills/`.
- **Good Cop / Bad Cop Subsystem Review & Machine-Readable ADRs:** [`docs/adrs/adrs.json`](./docs/adrs/adrs.json), [`docs/adrs/adrs.schema.json`](./docs/adrs/adrs.schema.json), and [`docs/ARCHITECTURE_GATE.md`](./docs/ARCHITECTURE_GATE.md).
- **Quota-Safe Handoff Ledgers:** [`STATUS.md`](./STATUS.md) and [`PROGRESS.md`](./PROGRESS.md).

## Offline Verification Commands (Zero Cloud or Paid LLM Spend)
```bash
python3 scripts/verify_init.py
python3 scripts/verify_init.py --json
git status
```

> **Gate:** Phase 0 stops here. No Phase 1 domain/application code will be written until explicit approval is granted.
