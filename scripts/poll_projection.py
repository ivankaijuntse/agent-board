#!/usr/bin/env python3
"""Deterministic poll projection for the orchestrator (board #676, #636-3).

Full-fetch, slim view: every poll fetches the COMPLETE open-issue list
(paginated, no since filter, no watermark, no ETag -- owner decision), then
emits all open IDs for reconciliation plus full detail only for actionable
issues:

- ``escalate`` label, or ``blocked-approval`` label
- unclaimed (worker-labeled, no ``claimed``) for more than 10 minutes
- claimed but silent (no update) for more than 10 minutes, or lease expired
- a terminal RESULT naming a PR that no open review task references
- a waiting (unclaimed) task whose worker has nothing claimed (idle+waiting)

Comments are fetched only for issues whose comment count changed since the
seen-state file was written; the RESULT PR URL and claim lease extracted
then are cached in that state, so an unchanged issue is still evaluated for
RESULT-without-review / lease expiry without refetching its comments. The
seen state is bookkeeping for dedupe only: it never filters the issue fetch,
and every open ID is emitted every run, so nothing can be hidden by it.

Stdlib only. Pure projection helpers are unit-tested in tests/; the live
fetch reads GITHUB_TOKEN (optional for this public repo) and
GITHUB_REPOSITORY from env, overridable with --repo.
"""
import argparse, json, os, re, sys, urllib.request
from datetime import datetime, timezone

WORKERS = ("muse-builder-1", "muse-builder-2", "muse-builder-3",
           "muse-integrator", "muse-integrator-2", "muse-orchestrator")
# Protocol v3 author-trust: only the owner's login (all agents post under it)
# and this repo's own automation count as board content.
TRUSTED_AUTHORS = ("ivankaijuntse", "github-actions[bot]")
THRESHOLD_SECONDS = 10 * 60
PR_URL_RE = re.compile(r"https://github\.com/[\w.-]+/[\w.-]+/pull/\d+")
RESULT_RE = re.compile(r"^RESULT #(\d+) \| status: (done|failed) \|")
LEASE_RE = re.compile(r"lease-until: (\S+)")


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def labels_of(issue):
    return [l["name"] if isinstance(l, dict) else l
            for l in issue.get("labels") or []]


def worker_of(labels):
    return next((l for l in labels if l in WORKERS), None)


def summarize_comments(comments):
    """Extract the cacheable facts from an issue's comments.

    Only trusted authors count. Returns the PR URL from the latest terminal
    RESULT (None if none, or if it named no PR) and the latest lease-until
    mentioned by a CLAIM/progress comment.
    """
    result_pr, lease = None, None
    for c in comments:
        if (c.get("user") or {}).get("login") not in TRUSTED_AUTHORS:
            continue
        body = c.get("body") or ""
        first = body.strip().splitlines()[0] if body.strip() else ""
        if RESULT_RE.match(first):
            m = PR_URL_RE.search(body)
            result_pr = m.group(0) if m else None
        m = LEASE_RE.search(first)
        if m:
            try:
                lease = parse_time(m.group(1))
            except ValueError:
                pass
    return {"result_pr": result_pr,
            "lease_until": lease.isoformat() if lease else None}


def changed_comment_issues(issues, seen):
    """Numbers whose comment count differs from the seen state.

    A brand-new zero-comment issue is excluded: it has no RESULT/lease
    facts to fetch, and fetching it would cost one helper call per new
    issue on a fresh seen state. A count that dropped TO zero from a
    positive seen count is still included, so stale cached facts are
    cleared by the (empty) refetch.
    """
    out = []
    for i in issues:
        count = i.get("comments", 0)
        prev = (seen.get(str(i["number"])) or {}).get("comments")
        if prev == count:
            continue
        if count == 0 and prev is None:
            continue
        out.append(i["number"])
    return out


def project(issues, seen, now, fetched_comments=None):
    """Build the projection. ``seen`` maps str(number) -> cached facts from
    the previous run; ``fetched_comments`` maps number -> comment list for
    issues whose count changed this run. Returns (projection, new_seen)."""
    fetched_comments = fetched_comments or {}
    # Pull requests ride along in the issues endpoint; they are reconciled
    # by ID but are not board tasks, so they never become actionable.
    tasks = [i for i in issues if "pull_request" not in i]
    open_ids = sorted(i["number"] for i in issues)
    seen_ids = {int(n) for n in seen}

    # A RESULT PR has a review task when some other open issue references
    # the PR URL in its title or body.
    referenced = {}
    for i in tasks:
        if (i.get("user") or {}).get("login") not in TRUSTED_AUTHORS:
            continue
        text = (i.get("title") or "") + "\n" + (i.get("body") or "")
        for url in PR_URL_RE.findall(text):
            referenced.setdefault(url, set()).add(i["number"])

    claimed_by = {}
    waiting_by = {}
    for i in tasks:
        labels = labels_of(i)
        w = worker_of(labels)
        if not w or (i.get("user") or {}).get("login") not in TRUSTED_AUTHORS:
            continue
        if "claimed" in labels:
            claimed_by.setdefault(w, []).append(i["number"])
        elif "blocked-queue" not in labels and "blocked-approval" not in labels:
            waiting_by.setdefault(w, []).append(i["number"])
    idle_workers = sorted(w for w in waiting_by if w not in claimed_by)

    # Issues whose comment count changed but whose comments were not
    # supplied: the caller must fetch exactly these and re-project
    # before acting (scripts/board_poll.py does this loop). Their seen
    # entry is NOT advanced, so a later run still refetches them
    # instead of caching a count with stale RESULT/lease facts.
    comments_needed = [n for n in changed_comment_issues(tasks, seen)
                       if n not in fetched_comments]

    actionable, new_seen = [], {}
    for i in sorted(tasks, key=lambda x: x["number"]):
        n = i["number"]
        labels = labels_of(i)
        cached = dict(seen.get(str(n)) or {})
        if n in fetched_comments:
            cached.update(summarize_comments(fetched_comments[n]))
        if n not in comments_needed:
            cached["comments"] = i.get("comments", 0)
        new_seen[str(n)] = cached

        if (i.get("user") or {}).get("login") not in TRUSTED_AUTHORS:
            continue
        if "charter" in labels:
            continue
        reasons = []
        if "escalate" in labels:
            reasons.append("escalate")
        if "blocked-approval" in labels:
            reasons.append("blocked-approval")
        worker = worker_of(labels)
        created_age = (now - parse_time(i["created_at"])).total_seconds()
        silent_age = (now - parse_time(i["updated_at"])).total_seconds()
        if worker and "claimed" not in labels \
                and "blocked-queue" not in labels \
                and "blocked-approval" not in labels \
                and created_age > THRESHOLD_SECONDS:
            reasons.append("unclaimed>10m")
        if "claimed" in labels and silent_age > THRESHOLD_SECONDS:
            reasons.append("silent>10m")
        lease = cached.get("lease_until")
        if "claimed" in labels and lease \
                and parse_time(lease) < now and "silent>10m" not in reasons:
            reasons.append("lease-expired")
        result_pr = cached.get("result_pr")
        if result_pr and not (referenced.get(result_pr, set()) - {n}):
            reasons.append("result-pr-no-review")
        if worker in idle_workers and n in waiting_by.get(worker, []):
            reasons.append("idle-worker-waiting")
        if reasons:
            actionable.append({
                "number": n, "title": i.get("title"), "labels": labels,
                "worker": worker, "comments": i.get("comments", 0),
                "created_at": i["created_at"], "updated_at": i["updated_at"],
                "reasons": reasons,
                **({"result_pr": result_pr} if result_pr else {}),
            })

    # Record PR numbers in seen too, so an open PR is new only once and a
    # PR that later closes appears in closed_ids like any task.
    for i in issues:
        if "pull_request" in i:
            new_seen[str(i["number"])] = {"pull_request": True}

    projection = {
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "open_count": len(open_ids),
        "open_ids": open_ids,
        "new_ids": sorted(set(open_ids) - seen_ids),
        "closed_ids": sorted(seen_ids - set(open_ids)),
        "idle_workers": idle_workers,
        "waiting_by_worker": {w: sorted(v) for w, v in sorted(waiting_by.items())},
        "comments_fetched": sorted(fetched_comments),
        "comments_needed": comments_needed,
        "actionable": actionable,
    }
    return projection, new_seen


class API:
    def __init__(self, repo, token=None):
        self.repo, self.token = repo, token

    def get(self, path):
        req = urllib.request.Request(
            f"https://api.github.com/repos/{self.repo}{path}",
            headers={"Accept": "application/vnd.github+json",
                     **({"Authorization": f"Bearer {self.token}"}
                        if self.token else {})})
        with urllib.request.urlopen(req) as r:
            return json.load(r)

    def paged(self, path):
        """Full pagination: per_page=100 until a short page. No since
        filter, no watermark, no ETag -- the fetch is always complete."""
        out, page = [], 1
        sep = "&" if "?" in path else "?"
        while True:
            batch = self.get(f"{path}{sep}per_page=100&page={page}")
            out.extend(batch)
            if len(batch) < 100:
                return out
            page += 1


def run(api, seen, now):
    issues = api.paged("/issues?state=open")
    fetched = {n: api.paged(f"/issues/{n}/comments")
               for n in changed_comment_issues(
                   [i for i in issues if "pull_request" not in i], seen)}
    return project(issues, seen, now, fetched)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", default=os.environ.get(
        "GITHUB_REPOSITORY", "ivankaijuntse/agent-board"))
    p.add_argument("--seen", default=".poll-projection-seen.json",
                   help="seen-state JSON (comment counts + cached facts)")
    p.add_argument("--now", help="ISO time override (testing)")
    args = p.parse_args(argv)
    seen = {}
    if os.path.exists(args.seen):
        with open(args.seen) as f:
            seen = json.load(f)
    now = parse_time(args.now) if args.now else datetime.now(timezone.utc)
    projection, new_seen = run(
        API(args.repo, os.environ.get("GITHUB_TOKEN")), seen, now)
    with open(args.seen, "w") as f:
        json.dump(new_seen, f, sort_keys=True)
    json.dump(projection, sys.stdout, indent=1, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
