#!/usr/bin/env python3
"""Batch dispatch: create/label board packet issues from one dispatch table.

Board #678 (#636 proposal 5): the orchestrator emits one compact table
instead of N separately-reasoned issue creations. Stdlib only.

Input: a JSON file (list of row objects, or {"tasks": [...]}) or a Markdown
pipe table with a header row. Row fields (aliases in parentheses):

  title, worker (label/assignee), goal, repo/area (area), context,
  constraints, done-when (done_when), priority (P0/P1/P2, default P2),
  parent, depends-on (depends_on), attempt (default 1), tier (e.g. B),
  template (review|usage|lane, fills defaults from templates/<name>.md),
  labels (extra labels, comma-separated or list), speculative (bool)

Any other field is available to templates as {field}. Template files hold
`key: value` lines; row values override template defaults, and {field}
placeholders in template values are substituted from the row.

Guards (fail the whole batch, create nothing):
  - worker must be a known board worker; priority P0/P1/P2.
  - title/goal/repo/area/constraints/done-when required (after template).
  - speculative duplicates (same title assigned to 2+ workers, or
    speculative: true) are allowed only for P0 or tier B.
  - duplicate title+worker rows in one batch are rejected.
Dedupe: with --existing-titles FILE (one open title per line) or --apply /
--check-open (fetches open issues), rows whose title is already open are
skipped and reported, never recreated.

Modes:
  (default)      dry-run: print one JSON plan line per row, create nothing.
  --emit-helper  print shell commands using the custom GitHub API connector
                 helper (gh.py) that create each non-skipped issue; the
                 orchestrator runs them unattended, no new auth.
  --apply        create via the GitHub API with GITHUB_TOKEN from env
                 (e.g. GitHub Actions); GITHUB_REPOSITORY or --repo sets
                 the board repo. Stops on 403/429 (rate limit), no retry.

Usage:
  python3 scripts/batch_dispatch.py dispatch.json
  python3 scripts/batch_dispatch.py dispatch.md --emit-helper | sh
"""
import argparse, json, os, re, shlex, sys, urllib.error, urllib.request

WORKERS = ("muse-builder-1", "muse-builder-2", "muse-builder-3",
           "muse-integrator", "muse-integrator-2", "muse-orchestrator")
REQUIRED = ("title", "worker", "goal", "repo/area", "constraints", "done-when")
ALIASES = {"label": "worker", "assignee": "worker", "area": "repo/area",
           "repo_area": "repo/area", "done_when": "done-when",
           "depends_on": "depends-on"}
TEMPLATES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "templates")
HELPER = "~/workspace/custom-connectors/custom.github-api/bin/gh.py"


class DispatchError(ValueError):
    pass


def _norm_key(k):
    k = str(k).strip().lower().replace(" ", "_")
    return ALIASES.get(k, k.replace("_", "-") if k in
                       ("done-when", "depends-on") else k)


def normalize_row(row):
    out = {}
    for k, v in row.items():
        key = _norm_key(k)
        if isinstance(v, str):
            v = v.strip()
        if v in ("", None):
            continue
        out[key] = v
    return out


def parse_markdown_table(text):
    rows = []
    header = None
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(re.fullmatch(r":?-{3,}:?", c or "---") for c in cells):
            continue
        if len(cells) != len(header):
            raise DispatchError(
                f"table row has {len(cells)} cells, header {len(header)}: {line[:100]}")
        rows.append(dict(zip(header, cells)))
    if header is None:
        raise DispatchError("no markdown table found")
    return rows


def parse_dispatch(text):
    text = text.strip()
    if text.startswith(("[", "{")):
        data = json.loads(text)
        rows = data.get("tasks", []) if isinstance(data, dict) else data
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise DispatchError("JSON dispatch must be a list of row objects")
        return rows
    return parse_markdown_table(text)


def load_template(name, templates_dir=TEMPLATES_DIR):
    if not re.fullmatch(r"[a-z0-9_-]+", name or ""):
        raise DispatchError(f"bad template name: {name!r}")
    path = os.path.join(templates_dir, name + ".md")
    if not os.path.isfile(path):
        raise DispatchError(f"unknown template: {name} ({path} not found)")
    defaults = {}
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise DispatchError(f"template {name}: bad line {line[:80]!r}")
        k, v = line.split(":", 1)
        defaults[_norm_key(k)] = v.strip()
    return defaults


def _truthy(v):
    return v is True or (isinstance(v, str) and v.lower() in ("true", "yes", "1"))


def expand_row(row, templates_dir=TEMPLATES_DIR):
    row = normalize_row(row)
    if row.get("template"):
        merged = load_template(str(row["template"]), templates_dir)
        merged.update(row)
        row = merged
    # Substitute {field} placeholders from the row itself (template values).
    for k, v in list(row.items()):
        if isinstance(v, str) and "{" in v:
            row[k] = re.sub(r"\{([a-z0-9_/-]+)\}",
                            lambda m: str(row.get(_norm_key(m.group(1)),
                                                  m.group(0))), v)
    row.setdefault("priority", "P2")
    row.setdefault("attempt", 1)
    row.setdefault("context", "none")
    return row


def packet_body(row):
    parts = [f"TASK | goal: {row['goal']} | repo/area: {row['repo/area']}",
             f"context: {row.get('context', 'none')}",
             f"constraints: {row['constraints']}",
             f"done-when: {row['done-when']}",
             "report: RESULT format"]
    if row.get("parent"):
        p = str(row["parent"])
        parts.append(f"parent: {p if p.startswith('#') else '#' + p}")
    parts.append(f"priority: {row['priority']}")
    if row.get("depends-on"):
        d = str(row["depends-on"])
        parts.append(f"depends-on: {d if d.startswith('#') or d == 'none' else '#' + d}")
    parts.append(f"attempt: {row.get('attempt', 1)}")
    parts.append("sensitivity: public")
    return " | ".join(parts)


def row_labels(row):
    labels = [row["worker"]]
    extra = row.get("labels") or []
    if isinstance(extra, str):
        extra = [s.strip() for s in extra.split(",") if s.strip()]
    for lab in extra:
        if lab not in labels:
            labels.append(lab)
    return labels


def validate_rows(rows):
    errors = []
    seen = {}
    by_work = {}
    for i, row in enumerate(rows, 1):
        for f in REQUIRED:
            if not row.get(f):
                errors.append(f"row {i}: missing {f}")
        if row.get("worker") and row["worker"] not in WORKERS:
            errors.append(f"row {i}: unknown worker {row['worker']!r}")
        for f in ("goal", "repo/area", "context", "constraints", "done-when"):
            if " | " in str(row.get(f, "")) or "\n" in str(row.get(f, "")):
                errors.append(f"row {i}: {f} must be one line without ' | '")
        if row.get("priority") not in ("P0", "P1", "P2"):
            errors.append(f"row {i}: bad priority {row.get('priority')!r}")
        key = (str(row.get("title", "")).lower(), row.get("worker"))
        if key in seen:
            errors.append(f"row {i}: duplicate of row {seen[key]} (title+worker)")
        seen[key] = i
        # Same title to 2+ workers = speculative duplicate. (Same goal
        # alone is not: e.g. a usage batch repeats one goal per worker.)
        work = str(row.get("title") or "").lower()
        by_work.setdefault(work, []).append((i, row))
    for work, group in by_work.items():
        workers = {r.get("worker") for _, r in group}
        speculative = len(workers) > 1 or any(_truthy(r.get("speculative"))
                                              for _, r in group)
        if speculative and work:
            for i, row in group:
                if row.get("priority") != "P0" and str(row.get("tier", "")).upper() != "B":
                    errors.append(
                        f"row {i}: speculative duplicate assignment is "
                        f"P0/Tier B only (priority {row.get('priority')}, "
                        f"tier {row.get('tier', 'none')})")
    return errors


def plan(rows, existing_titles=()):
    """Return (creates, skips): issue payloads to create, rows skipped."""
    errors = validate_rows(rows)
    if errors:
        raise DispatchError("; ".join(errors))
    existing = {t.strip().lower() for t in existing_titles}
    creates, skips = [], []
    for row in rows:
        if row["title"].strip().lower() in existing:
            skips.append(row)
            continue
        creates.append({"title": row["title"], "body": packet_body(row),
                        "labels": row_labels(row)})
    return creates, skips


def helper_commands(creates, repo):
    cmds = []
    for c in creates:
        payload = json.dumps(c)
        cmds.append(f"python3 {HELPER} POST /repos/{repo}/issues "
                    f"{shlex.quote(payload)}")
    return cmds


def _api(method, path, token, payload=None):
    req = urllib.request.Request(
        "https://api.github.com" + path, method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={"Authorization": f"Bearer {token}",
                 "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        return json.load(resp)


def fetch_open_titles(repo, token):
    titles, page = [], 1
    while True:
        data = _api("GET", f"/repos/{repo}/issues?state=open&per_page=100"
                           f"&page={page}", token)
        titles += [i["title"] for i in data if "pull_request" not in i]
        if len(data) < 100:
            return titles
        page += 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dispatch", help="dispatch table file (JSON or markdown), - for stdin")
    ap.add_argument("--repo", default=os.environ.get(
        "GITHUB_REPOSITORY", "ivankaijuntse/agent-board"))
    ap.add_argument("--templates-dir", default=TEMPLATES_DIR)
    ap.add_argument("--existing-titles", help="file of open issue titles, one per line")
    ap.add_argument("--check-open", action="store_true",
                    help="fetch open titles via GITHUB_TOKEN to dedupe")
    ap.add_argument("--emit-helper", action="store_true",
                    help="print gh.py helper commands instead of a dry-run plan")
    ap.add_argument("--apply", action="store_true",
                    help="create issues via GITHUB_TOKEN (default: dry-run)")
    args = ap.parse_args(argv)

    text = sys.stdin.read() if args.dispatch == "-" else \
        open(args.dispatch, encoding="utf-8").read()
    try:
        rows = [expand_row(r, args.templates_dir) for r in parse_dispatch(text)]
        existing = []
        if args.existing_titles:
            existing = open(args.existing_titles, encoding="utf-8").read().splitlines()
        if args.check_open or args.apply:
            token = os.environ.get("GITHUB_TOKEN")
            if not token:
                raise DispatchError("--apply/--check-open need GITHUB_TOKEN in env")
            existing += fetch_open_titles(args.repo, token)
        creates, skips = plan(rows, existing)
    except (DispatchError, json.JSONDecodeError) as e:
        print(f"batch_dispatch: {e}", file=sys.stderr)
        return 2
    for row in skips:
        print(f"SKIP already open: {row['title']}", file=sys.stderr)
    if args.emit_helper:
        for cmd in helper_commands(creates, args.repo):
            print(cmd)
    elif args.apply:
        token = os.environ["GITHUB_TOKEN"]
        for c in creates:
            try:
                made = _api("POST", f"/repos/{args.repo}/issues", token, c)
            except urllib.error.HTTPError as e:
                print(f"batch_dispatch: HTTP {e.code} creating "
                      f"{c['title']!r}; stopping (no retry)", file=sys.stderr)
                return 1
            print(f"created #{made['number']} {c['title']}")
    else:
        for c in creates:
            print(json.dumps(c))
        print(f"dry-run: {len(creates)} to create, {len(skips)} skipped",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
