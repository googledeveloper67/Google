# AGENTS.md — ReFold-Grid Workspace Governance & Runtime Contract

## 1. Strict Precedence Hierarchy
1. **Security, IAM & Destructive-Action Denylist (`Plan & Confirm`)** — Never apply IAM bindings, secret mutations, cloud deployments, or paid batch/eval runs without presenting the plan and receiving explicit human approval.
2. **Environment & Secret Isolation (`dev` | `eval` | `prod`)** — Never write secrets, API keys, bearer tokens, `.env` files, or account credentials into source code, git history, `STATUS.md`, or `PROGRESS.md`.
3. **Zero-Hardcoded Runtime Contract (`config/capabilities.json` + `config/capabilities.schema.json`)** — Resolve all model IDs, routing profiles, endpoints, API versions/revisions, thinking levels, and sandbox backends strictly from declarative config + environment variables.
4. **Workspace Skill Precedence (`.agents/skills/` > `.agents/skills.json` > `~/.gemini/config/` > Built-in)** — Discover skills via progressive disclosure (read frontmatter metadata first; load `SKILL.md` bodies, `references/*.md`, and `<cli> --help` on demand). Never mutate `~/.gemini/config/skills/` unless explicitly instructed.

## 2. Gemini Interactions API Invariants
- Require `google-genai >= 2.0.0`.
- Use `client.interactions.create(...)` with `previous_interaction_id` for stateful turns and `background=True` + `client.interactions.get(...)` polling for async tiers.
- Parse `interaction.steps` (`model_output` steps) — never legacy `.outputs`.
- Use polymorphic `response_format` — never top-level `response_mime_type` and never `Api-Revision: 2026-05-07`.

## 3. Handoff & Quota Resilience
- Update `STATUS.md` (snapshot + git SHA + skill digests + `UNVERIFIED`/`BLOCKED` exit-code ledger + `AGY_ACCOUNT` resume command) and append-only `PROGRESS.md` at every phase boundary and immediately on any `BLOCKED: QUOTA` (`HTTP 429`) event.
