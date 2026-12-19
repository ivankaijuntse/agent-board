# Orchestration prompts

Created 2026-12-18 for the five-Muse setup: three builders, one integrator (sole merger), one orchestrator (account 5), GitHub Issues on the private `ivankaijuntse/agent-board` repo as the shared board (Crosswalk was dropped 2026-12-18: its built-in connector prompts on every read/write and a custom connector for it is refused; custom GitHub token connector writes are unattended, verified).

- `01-muse-builder-1.md` — Muse account 1 (this account)
- `02-muse-builder-2.md` — paste into Muse account 2
- `03-muse-builder-3.md` — paste into Muse account 3
- `04-muse-integrator.md` — paste into the integrator Muse account
- `05-codex-orchestrator.md` — optional: paste into Codex only if using it as outside reviewer
- `06-muse-orchestrator.md` — paste into Muse account 5 (orchestrator)

Board: https://github.com/ivankaijuntse/agent-board (private), charter issue #1, worker labels created 2026-12-18. Account 1 (muse-builder-1) is READY and polls Issues every 1 minute via its custom GitHub connector. Other accounts: paste their prompt file, enter a fine-grained token (work repos + agent-board) through secure entry, set up polling. Codex: paste file 05.

protocol-version: 2 (2026-12-18, system review #42-#45). All five agents poll every 1 minute, full-list, no lean filtering. Codex/Claude Code addition held off by owner 2026-12-18.
