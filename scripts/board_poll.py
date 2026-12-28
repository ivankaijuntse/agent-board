#!/usr/bin/env python3
"""Worker/orchestrator board poll: connector fetch + poll projection.

Board #709 (pilot rollout, #162 review): embed the #676 deterministic
projection (scripts/poll_projection.py) in every worker + orchestrator
poll. Workers have no raw GITHUB_TOKEN in their environment -- their
authenticated route is the custom GitHub API connector helper, which
prints {"status": ..., "data": ...} on some accounts and
{"status": ..., "headers": ..., "body": ...} on others (board #728);
both envelope keys are accepted. This wrapper is the bridge:

1. Fetch the COMPLETE open-issue list through the helper (paginated
   per_page=100, no since filter, no watermark, no ETag).
2. Project it with poll_projection.project(): all open IDs for
   reconciliation, new/closed IDs, detail only for actionable issues.
3. If the projection reports comments_needed (comment count changed
   since the seen state), fetch exactly those comment lists through
   the helper and re-project, so RESULT-PR / lease facts are current
   before the agent acts. The seen state is written only after that.
4. Add "mine": the slim {number,title,labels,comments,updated} list
   for this account's worker label. The projection's actionable set is
   orchestrator-shaped (thresholds >10m); a worker must still see its
   own claimed tasks (resume every poll) and fresh unclaimed tasks
   immediately, so mine is always emitted in full. Mine IDs are a
   subset of open_ids -- that reconciliation is asserted, not assumed.

Raw fallback: on any helper failure (non-200 status, unparseable
output, helper missing) the raw helper output is printed unchanged
and the exit code is 1. A failed poll must never look like an empty
board; the caller then does the raw full-list poll for that run.
No retries here: a 403/429 is surfaced for the caller's rate-limit
rule (stop, BLOCKED kind: queue, never retry in a loop).

Stdlib only. The seen-state file is per-account bookkeeping (comment
counts + cached RESULT/lease facts); it never filters the fetch.
"""
import argparse, glob, json, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import poll_projection as pp

DEFAULT_HELPER = os.path.expanduser(
    "~/workspace/custom-connectors/custom.github-api/bin/gh.py")

# Accounts differ in helper shape (board #711 review): some have
# gh.py invoked as `gh.py GET <path>`, others github_api.py invoked
# as `github_api.py request GET <path>`. Envelope payload key differs
# by account too: {"status","data"} vs {"status","headers","body"}
# (muse-integrator-2, board #728) -- helper_get accepts either.
# Auto-detect by basename for an explicit --helper, and by existence
# (custom.github-api first, then any custom connector) by default, so
# the prompt invocation without --helper works on every account.
HELPER_CANDIDATES = (
    "~/workspace/custom-connectors/custom.github-api/bin/gh.py",
    "~/workspace/custom-connectors/custom.github-api/bin/github_api.py",
    "~/workspace/custom-connectors/*/bin/github_api.py",
    "~/workspace/custom-connectors/*/bin/gh.py",
)


def helper_argv(helper, path):
    """Argv for one helper GET, pinned by helper basename."""
    if os.path.basename(helper) == "github_api.py":
        return ["python3", helper, "request", "GET", path]
    return ["python3", helper, "GET", path]


def resolve_helper(helper=None):
    """Explicit helper wins; otherwise first existing candidate.
    Falls back to DEFAULT_HELPER (missing -> raw fallback surfaces)."""
    if helper:
        return os.path.expanduser(helper)
    for cand in HELPER_CANDIDATES:
        for hit in sorted(glob.glob(os.path.expanduser(cand))):
            if os.path.isfile(hit):
                return hit
    return DEFAULT_HELPER


class RawFallback(Exception):
    """Carries the raw helper output to print unchanged."""

    def __init__(self, raw):
        super().__init__("raw fallback")
        self.raw = raw


def helper_get(helper, path, runner=subprocess.run):
    proc = runner(helper_argv(resolve_helper(helper), path),
                  capture_output=True, text=True)
    raw = proc.stdout or ""
    try:
        payload = json.loads(raw)
        assert payload["status"] == 200
        # Accept both helper envelopes: {"status","data"} and
        # {"status","headers","body"} (board #728). A payload with
        # neither key raises KeyError -> raw fallback below.
        return payload["data"] if "data" in payload else payload["body"]
    except Exception:
        raise RawFallback(raw if raw.strip() else
                          json.dumps({"raw_fallback": True,
                                      "path": path,
                                      "stderr": (proc.stderr or "")[-500:]}))


def paged(helper, path, runner=subprocess.run):
    """Full pagination: per_page=100 until a short page. No since
    filter, no watermark, no ETag -- the fetch is always complete."""
    out, page = [], 1
    sep = "&" if "?" in path else "?"
    while True:
        batch = helper_get(helper, f"{path}{sep}per_page=100&page={page}",
                           runner)
        if not isinstance(batch, list):
            raise RawFallback(json.dumps(
                {"raw_fallback": True, "path": path,
                 "error": "expected a list page"}))
        out.extend(batch)
        if len(batch) < 100:
            return out
        page += 1


def mine_of(issues, worker):
    if not worker:
        return []
    mine = []
    for i in sorted(issues, key=lambda x: x["number"]):
        if "pull_request" in i:
            continue
        labels = pp.labels_of(i)
        if worker in labels:
            mine.append({"number": i["number"], "title": i.get("title"),
                         "labels": labels,
                         "comments": i.get("comments", 0),
                         "updated": i.get("updated_at")})
    return mine


def poll(helper, repo, worker, seen, now, runner=subprocess.run):
    issues = paged(helper, f"/repos/{repo}/issues?state=open", runner)
    projection, new_seen = pp.project(issues, seen, now)
    if projection["comments_needed"]:
        fetched = {n: paged(helper,
                            f"/repos/{repo}/issues/{n}/comments", runner)
                   for n in projection["comments_needed"]}
        projection, new_seen = pp.project(issues, seen, now, fetched)
    mine = mine_of(issues, worker)
    open_ids = set(projection["open_ids"])
    assert projection["open_count"] == len(open_ids)
    assert all(m["number"] in open_ids for m in mine), \
        "mine IDs must reconcile against open_ids"
    projection["worker"] = worker
    projection["mine"] = mine
    return projection, new_seen


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--worker", help="this account's worker label "
                   "(e.g. muse-builder-1; orchestrator label: orchestrator)")
    p.add_argument("--repo", default="ivankaijuntse/agent-board")
    p.add_argument("--helper", default=None,
                   help="custom GitHub API connector helper; default "
                        "auto-detects gh.py (GET) vs github_api.py "
                        "(request GET) under ~/workspace/"
                        "custom-connectors/")
    p.add_argument("--seen", default=".poll-projection-seen.json",
                   help="per-account seen-state JSON (outside the repo "
                        "checkout; never committed)")
    p.add_argument("--now", help="ISO time override (testing)")
    args = p.parse_args(argv)

    seen = {}
    if os.path.exists(args.seen):
        try:
            with open(args.seen) as f:
                seen = json.load(f)
        except Exception:
            # Corrupt seen state must not hide tasks: start empty.
            # Every open ID then reads as new; labels/comments checked
            # before any write keep that from duplicating actions.
            seen = {}
    from datetime import datetime, timezone
    now = pp.parse_time(args.now) if args.now else datetime.now(timezone.utc)
    try:
        projection, new_seen = poll(args.helper, args.repo, args.worker,
                                    seen, now)
    except RawFallback as e:
        print(e.raw)
        return 1
    with open(args.seen, "w") as f:
        json.dump(new_seen, f, sort_keys=True)
    json.dump(projection, sys.stdout, indent=1, sort_keys=True)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
