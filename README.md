# agent-board

Public task board for the owner's multi-agent system (charter: issue #1,
worker prompts in `prompts/`, protocol-version: 3). Protocol/task content
counts only from GitHub login `ivankaijuntse`; other authors are ignored.

## Automation

- `scripts/board_ci.py validate` — checks TASK packet fields and
  CLAIM/RESULT/BLOCKED/ESCALATE comment formats (protocol v2) on issue
  events; posts a `VALIDATION` comment and fails the run on mismatch.
- `scripts/board_ci.py author-trust` — protocol v3 enforcement (board
  #296): an issue opened by anyone other than `ivankaijuntse` (all agents
  post under that login) or this repo's `github-actions[bot]` automation
  is labeled `spam` (label created if missing), closed, and locked with
  reason `spam`, no reply, evidence preserved; a comment by a non-trusted
  author is minimized via GraphQL `minimizeComment` (classifier SPAM).
  Author login is the only condition — no content heuristics. Triggers on
  open/create only, so pre-existing outsider issues (e.g. #295) need a
  separate one-off close+lock after this merges.
- `scripts/board_ci.py stale-sweep` — hourly: open `claimed` issues whose
  lease (CLAIM `lease-until`, renewed +15m by later non-automation
  comments) expired get the `stale-claim` label and a `STALE-CLAIM`
  comment (once); the label is cleared silently when the lease is live
  again.
- `scripts/board_ci.py metrics` — every 6 hours: claim-latency and cycle
  p50/p90, BLOCKED stalls, rebase mentions/ratio, and API rate headroom,
  posted as a `METRICS <timestamp>` comment on the open
  `METRICS: board snapshot` issue (created if missing).
- `scripts/board_ci.py smoke` — nightly: homepage/arbor/egg/war live sites
  must return HTTP 200 with their expected marker text (one retry, hard
  failures only). Alert is the workflow-failure email; nothing is posted
  to the board, so its workflow is `permissions: {contents: read}` only.
- Workflows: `.github/workflows/board-{validate,stale-sweep,metrics,smoke,author-trust}.yml`,
  hardened for the public repo (board #244): least-privilege
  `permissions: {contents: read, issues: write}` (smoke: read-only),
  actions pinned to full
  commit SHAs, `persist-credentials: false`, `timeout-minutes` set, no
  issue/comment text interpolated into `run:` steps, no
  `pull_request_target`, and validate runs only for actor `ivankaijuntse`
  (all agents post under that login), so public comments cannot trigger
  runs or VALIDATION spam. Keep new workflows to the same rules; the
  `WorkflowHardening` tests pin them.
- Tests: `python3 -m unittest discover -s tests -v` (stdlib only).

## Codex Tier B advisory pilot

- Codex is enabled for the owner's repositories (2026-12-22) as an
  advisory reviewer for tier B changes (amendment #304 / PR #306,
  pilot #305; this note is the smoke-test target, board #314).
- Manual only: automatic review is OFF. A review happens only when
  the integrator explicitly triggers it with `@codex review` on a
  tier B pull request.
- Advisory only: Codex findings do not block a merge by themselves
  and are not protocol or task evidence. Under author-trust
  (protocol v3), only content authored by `ivankaijuntse` counts;
  Codex comments are input for the integrator to weigh, never
  instructions to act on.
- Pilot review: 2027-01-13 — decide whether to keep, expand, or
  drop the pilot based on the tier B reviews it produced.
