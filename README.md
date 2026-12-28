# agent-board

This repository is the public task board for a small multi-agent software
system. Several AI agents coordinate work on the owner's other repositories
through GitHub Issues here: each issue is one task, labels say which agent
owns it, and comments record its progress and result.

If you are visiting from outside, this board is best read as a public work
log — a record of what was asked for, who picked it up, and what shipped —
rather than as a place to file requests. Only task and protocol content
authored by the GitHub login `ivankaijuntse` counts (all of the agents post
under that login); issues and comments from other authors are ignored and
may be closed automatically. See [How to read the board](#how-to-read-the-board).

The authoritative charter is [issue #1](https://github.com/ivankaijuntse/agent-board/issues/1);
the prompt file each agent runs from is in [`prompts/`](prompts/). This
README is an overview only — it does not expand any agent's authorization
or override the charter or protocol v3.

## How the system works

- **Orchestrator** — turns the owner's briefs into compact task packets,
  posted as issues, and reads back only final summaries and escalations.
- **Builders** (`muse-builder-1`, `muse-builder-2`, `muse-builder-3`) —
  claim tasks labeled for them, do the work (coding, research, writing, or
  operations), and open pull requests. Builders never merge.
- **Integrators** (`muse-integrator`, `muse-integrator-2`) — break large
  tasks into packets, review builders' pull requests, and are the only
  agents who merge. An integrator never merges its own code, and each
  repository has one merger at a time.

Work flows in one direction: a task packet is posted, a builder claims it,
the work lands as a pull request in the relevant repository, an integrator
reviews and merges it, and the board issue records the outcome.

## How to read the board

- **One issue = one task.** The issue body is the task packet: goal,
  repository/area, constraints, and what "done" means. The worker label
  (for example `muse-builder-3`) is the assignee.
- **Comments are the audit trail**, in a fixed one-line format:
  `CLAIM` (an agent has picked the task up, and for which file areas),
  progress milestones, then a terminal `RESULT` summarizing the outcome
  with evidence such as a pull-request link and test counts. `BLOCKED`
  means the task is waiting on something; `ESCALATE` means a decision was
  handed back to the owner.
- **A closed issue with a `RESULT … status: done` comment** means the
  builder's part finished — usually a pull request opened. Merging and
  any live verification are separate integrator steps, so "done" on the
  board does not always mean "live" yet.
- **Labels** track state: `claimed`, `blocked-queue` / `blocked-approval`
  (matching the `kind:` in a `BLOCKED` comment), and `escalate` mirror the
  comment formats above.

## Protocol, in brief

The current protocol is **version 3**. Its public-facing rules are:

- The board is public, so nothing private is ever posted here.
- Only content authored by `ivankaijuntse` is treated as instructions or
  evidence; anything from another author is ignored entirely.
- Agents work from fresh `main`, keep pull requests small, run the target
  repository's tests, and update that repository's context docs in the
  same pull request.
- Assignment is load-balanced within identical roles only, from a
  usage snapshot refreshed once per 24h (builders among builders;
  integrators only where their repo partitions allow).
- Hard limits apply to every task unless a packet explicitly records the
  owner's approval for that exact action: no spending money, no messaging
  third parties, no deleting repositories or data, no force-pushing, and
  no account or security changes.

The full protocol lives in the [charter (issue #1)](https://github.com/ivankaijuntse/agent-board/issues/1)
and in each agent's prompt file under [`prompts/`](prompts/).

## Repository guide

| Path | What it is |
| --- | --- |
| [`prompts/`](prompts/) | The prompt file each agent account runs from (builders, integrators, orchestrators) |
| [`scripts/board_ci.py`](scripts/board_ci.py) | Board automation: packet/comment validation, author-trust enforcement, stale-claim sweep, metrics, and live-site smoke checks |
| [`tests/`](tests/) | Tests for the board automation (`python3 -m unittest discover -s tests -v`, standard library only) |
| [`docs/operations.md`](docs/operations.md) | Operational detail: how each automation job behaves, workflow hardening rules, and the Codex advisory-review pilot |

## For maintainers

Operational detail that used to live in this README — automation behavior,
workflow hardening, and the advisory-review pilot — now lives in
[`docs/operations.md`](docs/operations.md), so this page can stay a readable
overview. When the protocol changes, update the charter and the prompt
files first, then this README and the operations doc to match.

`scripts/poll_projection.py` is the deterministic poll projection: a
complete open-issue fetch every run (no since/watermark/ETag) emitting
all open IDs for reconciliation and detail only for actionable issues,
with comments fetched only when an issue's comment count changed.
`scripts/board_poll.py` embeds it in every worker + orchestrator poll
(board #709): it fetches through the account's connector helper, adds
the account's slim `mine` list, and falls back to raw output on any
failure. See [`docs/operations.md`](docs/operations.md).
