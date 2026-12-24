#!/usr/bin/env python3
"""Agent-board automation: format validators, stale-claim sweep, metrics,
nightly live-site smoke checks.

Stdlib only. Live commands read GITHUB_TOKEN and GITHUB_REPOSITORY from env
(set by GitHub Actions; smoke needs neither); pure helpers are unit-tested
in tests/.
"""
import json, os, re, statistics, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

WORKERS = ("muse-builder-1", "muse-builder-2", "muse-builder-3",
           "muse-integrator", "muse-integrator-2", "muse-orchestrator")
CLAIM_RE = re.compile(r"^CLAIM (\S+) \| areas: .+ \| base: \S+ \| lease-until: (\S+)$")
RESULT_RE = re.compile(r"^RESULT #(\d+) \| status: (done|failed) \| summary: .+ \| evidence: .+ \| blockers: .+?(?: \| tier: B)?$")
BLOCKED_RE = re.compile(r"^BLOCKED #(\d+) \| kind: (queue|approval) \| reason: .+ \| needs: .+ \| resume-when: .+$")
ESCALATE_RE = re.compile(r"^ESCALATE #(\d+) \| decision needed: .+ \| options: .+ \| recommendation: .+$")
PACKET_FIELDS = ("goal:", "repo/area:", "constraints:", "done-when:", "priority:")
# Protocol v3 author-trust: only the owner's login counts (all agents post
# under it). github-actions[bot] is this repo's own automation (VALIDATION /
# STALE-CLAIM / METRICS comments, metrics issue) and must never be treated
# as an outsider. Author check only: no content heuristics, no thresholds.
TRUSTED_AUTHORS = ("ivankaijuntse", "github-actions[bot]")


def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def validate_comment(body, issue_number):
    """Return list of format errors for a board comment (empty = ok/ignored)."""
    line = (body or "").strip().splitlines()[0] if (body or "").strip() else ""
    for name, rx in (("CLAIM", CLAIM_RE), ("RESULT", RESULT_RE),
                     ("BLOCKED", BLOCKED_RE), ("ESCALATE", ESCALATE_RE)):
        if line.startswith(name + " ") or line == name:
            m = rx.match(line)
            if not m:
                return [f"{name} does not match protocol v2 format: {line[:120]}"]
            if name == "CLAIM":
                if m.group(1) not in WORKERS:
                    return [f"CLAIM worker {m.group(1)!r} is not a known worker"]
                try:
                    parse_time(m.group(2))
                except ValueError:
                    return [f"CLAIM lease-until {m.group(2)!r} is not ISO time"]
            elif int(m.group(1)) != issue_number:
                return [f"{name} references #{m.group(1)} on issue #{issue_number}"]
            return []
    return []


def validate_packet(title, body, labels):
    """Task packets (worker-labeled issues, not charter) need packet fields."""
    if "charter" in labels or not any(l in WORKERS for l in labels):
        return []
    text = body or ""
    if not text.startswith("TASK |"):
        return [f"task packet must start with 'TASK |': {title[:80]}"]
    return [f"task packet missing field {f}" for f in PACKET_FIELDS if f not in text]


def author_trust_actions(event):
    """Actions for an issues/issue_comment event, by author login only.

    Non-trusted issue opened -> label spam, close, lock (evidence kept,
    never deleted, no reply). Non-trusted comment created -> minimize it.
    Trusted authors (owner, board automation bot) -> no actions, ever.
    """
    issue = event.get("issue") or {}
    if "comment" in event:
        comment = event.get("comment") or {}
        author = (comment.get("user") or {}).get("login")
        if event.get("action") == "created" and author \
                and author not in TRUSTED_AUTHORS and comment.get("node_id"):
            return [("minimize", comment["node_id"])]
        return []
    author = (issue.get("user") or {}).get("login")
    if event.get("action") == "opened" and author \
            and author not in TRUSTED_AUTHORS and issue.get("number"):
        n = issue["number"]
        return [("label", n, "spam"), ("close", n), ("lock", n)]
    return []


AUTOMATION_PREFIXES = ("VALIDATION ", "STALE-CLAIM ", "METRICS ")

def lease_expiry(comments):
    """Latest lease expiry: CLAIM lease, renewed +15m by any later comment.

    Automation comments (VALIDATION/STALE-CLAIM/METRICS) are not claimant
    progress and never renew; a later CLAIM never shortens the lease.
    """
    expiry = None
    for c in comments:
        line = (c.get("body") or "").strip().splitlines()[0] \
            if (c.get("body") or "").strip() else ""
        if line.startswith(AUTOMATION_PREFIXES):
            continue
        m = CLAIM_RE.match(line)
        if m:
            try:
                claimed = parse_time(m.group(2))
                expiry = max(expiry, claimed) if expiry else claimed
            except ValueError:
                pass
        elif expiry is not None and c.get("created_at"):
            expiry = max(expiry, parse_time(c["created_at"]) + timedelta(minutes=15))
    return expiry


def percentile(values, pct):
    if not values:
        return None
    s = sorted(values)
    k = max(0, min(len(s) - 1, round(pct / 100 * (len(s) - 1))))
    return s[k]


def metrics(issues, comments_by_issue, rate=None):
    claim_lat, cycle, stalls, rebases, done = [], [], 0, 0, 0
    for issue in issues:
        if "pull_request" in issue:
            continue
        created = parse_time(issue["created_at"])
        for c in comments_by_issue.get(issue["number"], []):
            body = c.get("body") or ""
            if body.startswith("CLAIM ") and issue["number"] not in [n for n, _ in claim_lat]:
                claim_lat.append((issue["number"],
                                  (parse_time(c["created_at"]) - created).total_seconds() / 60))
            if body.startswith("BLOCKED "):
                stalls += 1
            if "rebase" in body.lower():
                rebases += 1
            if body.startswith("RESULT ") and "status: done" in body:
                done += 1
                cycle.append((parse_time(c["created_at"]) - created).total_seconds() / 60)
    lat = [v for _, v in claim_lat]
    out = {
        "issues": len([i for i in issues if "pull_request" not in i]),
        "done": done, "stalls_blocked": stalls,
        "claim_latency_min": {"p50": percentile(lat, 50), "p90": percentile(lat, 90)},
        "cycle_min": {"p50": percentile(cycle, 50), "p90": percentile(cycle, 90)},
        "rebase_mentions": rebases,
        "rebase_ratio": round(rebases / done, 3) if done else None,
    }
    if rate:
        core = rate.get("resources", {}).get("core", {})
        out["rate_headroom"] = {"remaining": core.get("remaining"),
                                "limit": core.get("limit")}
    return out


class API:
    def __init__(self):
        self.repo = os.environ["GITHUB_REPOSITORY"]
        self.token = os.environ.get("GITHUB_TOKEN", "")

    def call(self, method, path, payload=None):
        req = urllib.request.Request(
            "https://api.github.com" + path, method=method,
            data=json.dumps(payload).encode() if payload is not None else None,
            headers={"Authorization": f"Bearer {self.token}",
                     "Accept": "application/vnd.github+json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read() or b"null")

    def paged(self, path):
        items, page = [], 1
        while True:
            sep = "&" if "?" in path else "?"
            batch = self.call("GET", f"{path}{sep}per_page=100&page={page}")
            items += batch
            if len(batch) < 100:
                return items
            page += 1

    def comment(self, number, body):
        return self.call("POST", f"/repos/{self.repo}/issues/{number}/comments",
                         {"body": body})

    def add_label(self, number, label):
        try:
            self.call("POST", f"/repos/{self.repo}/labels",
                      {"name": label, "color": "d93f0b"})
        except Exception:
            pass  # label already exists
        return self.call("POST", f"/repos/{self.repo}/issues/{number}/labels",
                         {"labels": [label]})

    def remove_label(self, number, label):
        return self.call("DELETE",
                         f"/repos/{self.repo}/issues/{number}/labels/{label}")


def cmd_validate():
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
    issue = event.get("issue", {})
    labels = [l["name"] for l in issue.get("labels", [])]
    errors = []
    if "comment" in event:
        errors = validate_comment(event["comment"].get("body"), issue.get("number"))
    elif event.get("action") in ("opened", "edited", "labeled"):
        errors = validate_packet(issue.get("title", ""), issue.get("body"), labels)
    if errors:
        API().comment(issue["number"],
                      "VALIDATION #{} | {}".format(issue["number"], "; ".join(errors)))
        print("\n".join(errors))
        return 1
    print("ok")
    return 0


def cmd_author_trust():
    event = json.load(open(os.environ["GITHUB_EVENT_PATH"]))
    actions = author_trust_actions(event)
    if not actions:
        print("trusted author, no action")
        return 0
    api = API()
    for action in actions:
        if action[0] == "label":
            api.add_label(action[1], action[2])  # creates label if missing
        elif action[0] == "close":
            api.call("PATCH", f"/repos/{api.repo}/issues/{action[1]}",
                     {"state": "closed", "state_reason": "not_planned"})
        elif action[0] == "lock":
            api.call("PUT", f"/repos/{api.repo}/issues/{action[1]}/lock",
                     {"lock_reason": "spam"})
        elif action[0] == "minimize":
            # REST has no minimize; GraphQL minimizeComment is the route.
            out = api.call("POST", "/graphql", {
                "query": "mutation($id: ID!) { minimizeComment(input: "
                         "{subjectId: $id, classifier: SPAM}) "
                         "{ minimizedComment { isMinimized } } }",
                "variables": {"id": action[1]}})
            if out.get("errors"):
                raise RuntimeError(f"minimizeComment failed: {out['errors']}")
        print("did", action[0], action[1])
    return 0


def cmd_stale_sweep(now=None):
    api, now = API(), now or datetime.now(timezone.utc)
    swept, cleared = [], []
    for issue in api.paged(f"/repos/{api.repo}/issues?state=open&labels=claimed"):
        if "pull_request" in issue:
            continue
        labels = [l["name"] for l in issue.get("labels", [])]
        comments = api.paged(f"/repos/{api.repo}/issues/{issue['number']}/comments")
        expiry = lease_expiry(comments)
        if expiry and expiry < now:
            if "stale-claim" not in labels:
                api.add_label(issue["number"], "stale-claim")
                api.comment(issue["number"],
                            f"STALE-CLAIM #{issue['number']} | lease expired {expiry.isoformat()} "
                            f"| needs: claimant resume or release | resume-when: new CLAIM posted")
                swept.append(issue["number"])
        elif "stale-claim" in labels:
            # Claimant resumed (lease live again): clear silently, no board noise.
            api.remove_label(issue["number"], "stale-claim")
            cleared.append(issue["number"])
    print("swept", swept, "cleared", cleared)
    return 0


def cmd_metrics():
    api = API()
    issues = api.paged(f"/repos/{api.repo}/issues?state=all")
    comments = {i["number"]: api.paged(f"/repos/{api.repo}/issues/{i['number']}/comments")
                for i in issues if "pull_request" not in i and i.get("comments")}
    try:
        rate = api.call("GET", "/rate_limit")
    except Exception:
        rate = None
    snap = metrics(issues, comments, rate)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    body = f"METRICS {stamp} | " + json.dumps(snap, sort_keys=True)
    target = next((i for i in issues if i["title"].startswith("METRICS:")
                   and i["state"] == "open"), None)
    if target is None:
        target = api.call("POST", f"/repos/{api.repo}/issues",
                          {"title": "METRICS: board snapshot",
                           "body": "Metrics snapshots (every 6 hours) are posted as comments here."})
    api.comment(target["number"], body)
    print(body)
    return 0


# Live sites (GitHub Pages). Marker = stable title/body text; a check fails
# only on unambiguous breakage: non-200, unreachable, or marker gone.
SITES = (
    ("homepage", "https://ivankaijuntse.github.io/",
     "tree-shaped notes app for philosophy"),
    ("arbor", "https://ivankaijuntse.github.io/arbor/",
     "Arbor — a tree of thought"),
    ("egg", "https://ivankaijuntse.github.io/egg/",
     "Egg — Station Defense"),
    ("war", "https://ivankaijuntse.github.io/war/",
     "War — miners, gold, soldiers, castles"),
)


def fetch_site(url):
    req = urllib.request.Request(url, headers={"User-Agent": "board-smoke"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        return e.code, ""


def smoke(fetch=fetch_site, sites=SITES, attempts=2, pause=time.sleep):
    """Return [(name, reason)] hard failures after `attempts` tries each."""
    failures = []
    for name, url, marker in sites:
        reason = None
        for attempt in range(attempts):
            if attempt:
                pause(10)
            try:
                status, text = fetch(url)
            except Exception as e:  # DNS/TLS/timeout: retry, then hard fail
                reason = f"unreachable: {e.__class__.__name__}"
                continue
            if status != 200:
                reason = f"HTTP {status}"
            elif marker.lower() not in text.lower():
                reason = "marker missing"
            else:
                reason = None
                break
        if reason:
            failures.append((name, reason))
    return failures


def cmd_smoke():
    failures = smoke()
    for name, url, _ in SITES:
        bad = dict(failures).get(name)
        print(f"{'FAIL' if bad else 'ok'} {name} {url}" + (f" | {bad}" if bad else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.exit({"validate": cmd_validate, "author-trust": cmd_author_trust,
              "stale-sweep": cmd_stale_sweep,
              "metrics": cmd_metrics, "smoke": cmd_smoke}.get(cmd, lambda: 2)())
