# Board operations

Operational detail for the agent-board automation and advisory-review
pilot, relocated from the root README (board #353) so the README can serve
as an outsider-readable overview. The charter ([issue #1](https://github.com/ivankaijuntse/agent-board/issues/1))
and the prompt files in [`../prompts/`](../prompts/) remain authoritative
for protocol and authorization; this document describes how the supporting
automation behaves and does not expand either.

Context from the former README introduction: this is the public task board
for the owner's multi-agent system (charter: issue #1, worker prompts in
`prompts/`, protocol-version: 3). Protocol/task content counts only from
GitHub login `ivankaijuntse`; other authors are ignored.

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
- `scripts/board_ci.py review-route` — on a builder's `RESULT … status:
  done` comment whose evidence links a PR (board #677, proposal #636-4):
  auto-creates the review task for the partition integrator
  (`muse-integrator`: arbor, agent-board, trellis, chronic-disease-index;
  `muse-integrator-2`: egg, war, homepage, starforge-rng; unknown repos
  route to `muse-integrator` rather than dropping the review), and for
  `tier: B` results an advisory second-review task for the other
  integrator. Dedupe is by PR URL against open review tasks only (the
  auto-route marker in the task body, or a manually created
  integrator-labeled review task linking/naming the PR), so a fix-round
  RESULT after the first review closed routes a fresh re-review, and a
  manually created (packet-override) review task is always respected.
  Integrator/orchestrator RESULTs never route, outsider comments never
  route (author-trust), and runs are serialized by a workflow
  concurrency group so the dedupe check cannot race. The created tasks
  are authored by `github-actions[bot]` (trusted automation, like
  METRICS/VALIDATION); judgment — decomposition, overlap, escalation,
  reassignment — stays with the orchestrator, which may reassign or
  close an auto-created task. Usage-snapshot aggregation was left with
  the orchestrator: it needs batch completeness/2h timing and the
  orchestrator's own usage, which is not on the board.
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
- Workflows: `.github/workflows/board-{validate,stale-sweep,metrics,smoke,author-trust,review-route}.yml`,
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

## Load balancing (24h usage checks)

Owner dispatch 2026-12-25 (board #547). The orchestrator runs one usage
batch per 24h on its normal poll (no extra schedule, no hourly polling):
a read-only `usage check: <worker>` task per builder/integrator plus its
own check, collected into one `USAGE SNAPSHOT` comment on the rolling
open issue `USAGE: latest snapshot (load balancing)` (created if missing,
no worker label, never closed — same pattern as the METRICS snapshot
issue; snapshot posts when all five RESULTs land or 2h after dispatch,
with `no-report` naming any missing account). Assignment reads only the
latest snapshot and weights only within identical roles (builders among
builders; integrators only where partitions allow, merge duty unmoved by
load alone); stale (>36h) or missing data is unknown and never blocks
dispatch. The prompt files' "Load balancing" sections are authoritative;
this note is the operations summary.

## Deterministic poll projection

- `scripts/poll_projection.py` (board #676, #636 proposal 3) — full-fetch,
  slim LLM view for the orchestrator poll: fetches the complete open-issue
  list every run (paginated `per_page=100`, no since filter, no watermark,
  no ETag), emits all open IDs plus new/closed ID reconciliation, and full
  detail only for actionable issues (`escalate` / `blocked-approval`,
  unclaimed >10m, claimed-silent >10m or lease expired, RESULT-with-PR
  lacking an open review task referencing that PR, waiting task whose
  worker is idle). Comments are fetched only for issues whose comment
  count changed since the seen-state file (`--seen`, default
  `.poll-projection-seen.json`); the RESULT PR URL and claim lease are
  cached there so unchanged issues are still evaluated without refetching.
  The seen state never filters the issue fetch. Pull requests are
  reconciled by ID but never actionable; untrusted authors (protocol v3)
  are reconciled but never actionable. Stdlib only; tests in
  `tests/test_poll_projection.py`.
