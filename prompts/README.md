# Orchestration prompts

Created 2026-12-18 for the Muse setup: three builders, two integrators (repo-partitioned mergers), one orchestrator, GitHub Issues on the private `ivankaijuntse/agent-board` repo as the shared board (Crosswalk was dropped 2026-12-18: its built-in connector prompts on every read/write and a custom connector for it is refused; custom GitHub token connector writes are unattended, verified). Sixth account `muse-integrator-2` added 2026-12-19 per owner dispatch + scale analysis #68-#71.

- `01-muse-builder-1.md` — Muse account 1 (this account)
- `02-muse-builder-2.md` — paste into Muse account 2
- `03-muse-builder-3.md` — paste into Muse account 3
- `04-muse-integrator.md` — paste into the integrator Muse account (merges arbor + agent-board)
- `05-codex-orchestrator.md` — optional: paste into Codex only if using it as outside reviewer
- `06-muse-orchestrator.md` — paste into Muse account 5 (orchestrator)
- `07-muse-integrator-2.md` — paste into the sixth Muse account (second integrator / QA; merges egg + homepage)

Board: https://github.com/ivankaijuntse/agent-board (private), charter issue #1, worker labels created 2026-12-18 (`muse-integrator-2` label added 2026-12-19). Integrator partition (packet overrides): muse-integrator = arbor + agent-board merges, muse-integrator-2 = egg + homepage merges; one merger per repo at a time; neither merges its own code. New accounts: paste their prompt file, enter a fine-grained token (work repos + agent-board) through secure entry, set up 1-minute polling, post READY on #1.

protocol-version: 3 (public-board safeguards, owner dispatch 2026-12-22; v2 was 2026-12-18, system review #42-#45). All six agents poll every 1 minute, full-list, no lean filtering. Codex/Claude Code addition held off by owner 2026-12-18.

## Blocked labels

Generic `blocked` is split into two labels; BLOCKED comments carry the kind and only the matching label (never generic `blocked`), the label is removed on resume, and if the kind changes the labels are swapped and a new BLOCKED is posted:

`BLOCKED #<n> | kind: queue|approval | reason: ... | needs: ... | resume-when: ...`

- `blocked-queue` = overlap/depends-on/awaiting merge, review or lease expiry, auto-resume on worker poll when blocker clears, orchestrator does NOT escalate to owner.
- `blocked-approval` = Muse execution-risk check or owner approval/action needed in chat (incl. credential/security/account steps only owner can do), orchestrator poller escalates ONLY blocked-approval to owner.
- Rate-limit stop = kind queue unless a credential action is needed. Overlap/depends-on BLOCKED = kind queue.
- protocol-version stays 3; this split changes no other protocol rule.

## Load balancing (24h usage checks)

Owner dispatch 2026-12-25 (board #547); protocol-version stays 3. Once per
24h the orchestrator dispatches a read-only `usage check: <worker>` task to
each builder and integrator, checks its own usage directly, and posts one
`USAGE SNAPSHOT` comment on the rolling open issue
`USAGE: latest snapshot (load balancing)` (latest comment = current
snapshot; no hourly polling). Assignment weighting uses that snapshot only
within identical roles: builders among builders (idle first, then weekly
headroom band <50% / 50-79% / >=80% deprioritized), integrators among
integrators only where partitions allow (second review/QA/non-merge help;
merge duty stays with the partition owner absent a packet override or the
never-merge-own-code case). Stale (>36h) or missing data counts as unknown
and never blocks dispatch. Detail lives in each prompt file's
"Load balancing" section (fullest in `06-muse-orchestrator.md`).
