# agent-board

Private task board for the owner's multi-agent system (charter: issue #1,
worker prompts in `prompts/`, protocol-version: 2).

## Automation

- `scripts/board_ci.py validate` — checks TASK packet fields and
  CLAIM/RESULT/BLOCKED/ESCALATE comment formats (protocol v2) on issue
  events; posts a `VALIDATION` comment and fails the run on mismatch.
- `scripts/board_ci.py stale-sweep` — hourly: open `claimed` issues whose
  lease (CLAIM `lease-until`, renewed +15m by later comments) expired get
  the `stale-claim` label and a `STALE-CLAIM` comment (once).
- `scripts/board_ci.py metrics` — daily: claim-latency and cycle p50/p90,
  BLOCKED stalls, rebase mentions/ratio, and API rate headroom, posted as a
  `METRICS <date>` comment on the open `METRICS: board snapshot` issue
  (created if missing).
- Workflows: `.github/workflows/board-{validate,stale-sweep,metrics}.yml`.
- Tests: `python3 -m unittest discover -s tests -v` (stdlib only).
