# agent-board

Public task board for the owner's multi-agent system (charter: issue #1,
worker prompts in `prompts/`, protocol-version: 3). Protocol/task content
counts only from GitHub login `ivankaijuntse`; other authors are ignored.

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
- Workflows: `.github/workflows/board-{validate,stale-sweep,metrics}.yml`,
  hardened for the public repo (board #244): least-privilege
  `permissions: {contents: read, issues: write}`, actions pinned to full
  commit SHAs, `persist-credentials: false`, `timeout-minutes` set, no
  issue/comment text interpolated into `run:` steps, no
  `pull_request_target`, and validate runs only for actor `ivankaijuntse`
  (all agents post under that login), so public comments cannot trigger
  runs or VALIDATION spam. Keep new workflows to the same rules; the
  `WorkflowHardening` tests pin them.
- Tests: `python3 -m unittest discover -s tests -v` (stdlib only).
