import glob, os, pathlib, re, sys, unittest
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import board_ci as b

class Validate(unittest.TestCase):
    def test_claim_ok(self):
        self.assertEqual([], b.validate_comment(
            "CLAIM muse-builder-3 | areas: arbor js/ | base: abc123 | lease-until: 2026-12-19T07:39:35Z", 52))
    def test_claim_no_lease(self):
        self.assertTrue(b.validate_comment(
            "CLAIM muse-builder-3 | areas: arbor | base: abc", 52))
    def test_claim_unknown_worker(self):
        self.assertTrue(b.validate_comment(
            "CLAIM nobody | areas: x | base: abc | lease-until: 2026-12-19T07:39:35Z", 52))
    def test_result_terminal_only(self):
        self.assertEqual([], b.validate_comment(
            "RESULT #52 | status: done | summary: s | evidence: PR | blockers: none", 52))
        self.assertTrue(b.validate_comment(
            "RESULT #52 | status: blocked | summary: s | evidence: PR | blockers: x", 52))
    def test_claim_integrator2_and_result_tier_b(self):
        self.assertEqual([], b.validate_comment(
            "CLAIM muse-integrator-2 | areas: egg PR #1 | base: abc | lease-until: 2026-12-19T07:39:35Z", 52))
        self.assertEqual([], b.validate_comment(
            "RESULT #52 | status: done | summary: s | evidence: PR | blockers: none | tier: B", 52))
    def test_result_wrong_issue(self):
        self.assertTrue(b.validate_comment(
            "RESULT #51 | status: done | summary: s | evidence: PR | blockers: none", 52))
    def test_blocked_escalate(self):
        self.assertEqual([], b.validate_comment(
            "BLOCKED #52 | kind: queue | reason: r | needs: owner | resume-when: merged", 52))
        self.assertEqual([], b.validate_comment(
            "BLOCKED #52 | kind: approval | reason: r | needs: owner | resume-when: approved", 52))
        # Pre-#504 format (no kind) and unknown kinds are malformed.
        self.assertTrue(b.validate_comment(
            "BLOCKED #52 | reason: r | needs: owner | resume-when: merged", 52))
        self.assertTrue(b.validate_comment(
            "BLOCKED #52 | kind: other | reason: r | needs: owner | resume-when: merged", 52))
        self.assertTrue(b.validate_comment(
            "BLOCKED #51 | kind: queue | reason: r | needs: owner | resume-when: merged", 52))
        self.assertEqual([], b.validate_comment(
            "ESCALATE #52 | decision needed: d | options: A/B | recommendation: A", 52))
    def test_plain_comment_ignored(self):
        self.assertEqual([], b.validate_comment("looks good, thanks", 52))
    def test_packet(self):
        good = "TASK | goal: g | repo/area: r | constraints: c | done-when: d | priority: P1"
        self.assertEqual([], b.validate_packet("t", good, ["muse-builder-3"]))
        self.assertTrue(b.validate_packet("t", "TASK | goal: g", ["muse-builder-3"]))
        self.assertEqual([], b.validate_packet("charter", "anything", ["charter"]))

class Lease(unittest.TestCase):
    def test_renewal(self):
        comments = [
            {"body": "CLAIM muse-builder-3 | areas: x | base: a | lease-until: 2026-12-19T07:15:00Z",
             "created_at": "2026-12-19T07:00:00Z"},
            {"body": "progress", "created_at": "2026-12-19T07:20:00Z"}]
        self.assertEqual(datetime(2026, 12, 19, 7, 35, tzinfo=timezone.utc),
                         b.lease_expiry(comments))
    def test_no_claim(self):
        self.assertIsNone(b.lease_expiry([{"body": "hi", "created_at": "2026-12-19T07:00:00Z"}]))
    def test_automation_comments_do_not_renew(self):
        comments = [
            {"body": "CLAIM muse-builder-3 | areas: x | base: a | lease-until: 2026-12-19T07:15:00Z",
             "created_at": "2026-12-19T07:00:00Z"},
            {"body": "VALIDATION #1 | task packet missing field priority:",
             "created_at": "2026-12-19T07:14:00Z"},
            {"body": "STALE-CLAIM #1 | lease expired x | needs: y | resume-when: z",
             "created_at": "2026-12-19T07:20:00Z"}]
        self.assertEqual(datetime(2026, 12, 19, 7, 15, tzinfo=timezone.utc),
                         b.lease_expiry(comments))
    def test_later_claim_never_shortens(self):
        comments = [
            {"body": "CLAIM muse-builder-3 | areas: x | base: a | lease-until: 2026-12-19T08:00:00Z",
             "created_at": "2026-12-19T07:00:00Z"},
            {"body": "CLAIM muse-builder-3 | areas: x | base: a | lease-until: 2026-12-19T07:30:00Z",
             "created_at": "2026-12-19T07:10:00Z"}]
        self.assertEqual(datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc),
                         b.lease_expiry(comments))

class Metrics(unittest.TestCase):
    def test_snapshot(self):
        issues = [{"number": 1, "created_at": "2026-12-19T07:00:00Z"},
                  {"number": 2, "created_at": "2026-12-19T07:00:00Z", "pull_request": {}}]
        comments = {1: [
            {"body": "CLAIM muse-builder-3 | areas: x | base: a | lease-until: 2026-12-19T07:25:00Z",
             "created_at": "2026-12-19T07:10:00Z"},
            {"body": "BLOCKED #1 | kind: queue | reason: r | needs: n | resume-when: w",
             "created_at": "2026-12-19T07:20:00Z"},
            {"body": "RESULT #1 | status: done | summary: s | evidence: e | blockers: none",
             "created_at": "2026-12-19T08:00:00Z"}]}
        m = b.metrics(issues, comments, {"resources": {"core": {"remaining": 4000, "limit": 5000}}})
        self.assertEqual(1, m["issues"]); self.assertEqual(1, m["done"])
        self.assertEqual(1, m["stalls_blocked"])
        self.assertEqual(10.0, m["claim_latency_min"]["p50"])
        self.assertEqual(60.0, m["cycle_min"]["p50"])
        self.assertEqual(4000, m["rate_headroom"]["remaining"])
    def test_percentile_empty(self):
        self.assertIsNone(b.percentile([], 50))

class Smoke(unittest.TestCase):
    SITES = (("a", "https://a/", "Alpha"), ("b", "https://b/", "Beta"))
    def run_smoke(self, pages):
        calls = []
        def fetch(url):
            calls.append(url)
            page = pages[url]
            if isinstance(page, list):
                page = page.pop(0)
            if isinstance(page, Exception):
                raise page
            return page
        return b.smoke(fetch=fetch, sites=self.SITES, pause=lambda s: None), calls
    def test_ok_and_one_retry_recovers(self):
        failures, calls = self.run_smoke({
            "https://a/": (200, "<title>alpha</title>"),
            "https://b/": [OSError("boom"), (200, "Beta")]})
        self.assertEqual([], failures)
        self.assertEqual(3, len(calls))
    def test_hard_failures_after_retry(self):
        failures, calls = self.run_smoke({
            "https://a/": (404, ""),
            "https://b/": (200, "something else")})
        self.assertEqual([("a", "HTTP 404"), ("b", "marker missing")], failures)
        self.assertEqual(4, len(calls))  # exactly one retry each
    def test_sites_cover_four_live_sites(self):
        self.assertEqual(["homepage", "arbor", "egg", "war"],
                         [name for name, _, _ in b.SITES])

class AuthorTrust(unittest.TestCase):
    # Protocol v3 (board #296): author login is the only condition.
    def issue_event(self, login, action="opened", number=295):
        return {"action": action,
                "issue": {"number": number, "user": {"login": login}}}
    def comment_event(self, login, action="created"):
        return {"action": action, "issue": {"number": 1},
                "comment": {"node_id": "IC_x", "user": {"login": login}}}
    def test_outsider_issue_labeled_closed_locked(self):
        self.assertEqual([("label", 295, "spam"), ("close", 295),
                          ("lock", 295)],
                         b.author_trust_actions(self.issue_event("etse1288")))
    def test_outsider_comment_minimized(self):
        self.assertEqual([("minimize", "IC_x")],
                         b.author_trust_actions(self.comment_event("etse1288")))
    def test_trusted_authors_never_touched(self):
        for login in ("ivankaijuntse", "github-actions[bot]"):
            self.assertEqual([], b.author_trust_actions(
                self.issue_event(login)), login)
            self.assertEqual([], b.author_trust_actions(
                self.comment_event(login)), login)
    def test_other_actions_and_missing_fields_ignored(self):
        self.assertEqual([], b.author_trust_actions(
            self.issue_event("etse1288", action="edited")))
        self.assertEqual([], b.author_trust_actions(
            self.comment_event("etse1288", action="edited")))
        self.assertEqual([], b.author_trust_actions({"action": "opened"}))
        self.assertEqual([], b.author_trust_actions(
            {"action": "created", "comment": {"user": {"login": "x"}}}))

class ReviewRoute(unittest.TestCase):
    # Board #677 (#636-4): builder RESULT done + PR link auto-creates the
    # partition integrator's review task; Tier B adds a second review.
    def event(self, body, labels=("muse-builder-3",), number=677,
              login="ivankaijuntse", action="created", issue_body=""):
        return {"action": action,
                "issue": {"number": number, "body": issue_body,
                          "labels": [{"name": l} for l in labels]},
                "comment": {"body": body, "user": {"login": login}}}
    def result(self, url="https://github.com/ivankaijuntse/arbor/pull/9",
               number=677, tier=""):
        return (f"RESULT #{number} | status: done | summary: s | "
                f"evidence: {url} CI green | blockers: none{tier}")
    def test_primary_partition_both_integrators(self):
        plan = b.plan_review_route(self.event(self.result()), [])
        self.assertEqual(1, len(plan))
        title, body, labels = plan[0]
        self.assertEqual(["muse-integrator"], labels)  # arbor partition
        self.assertEqual("review: arbor PR #9 (board #677)", title)
        self.assertEqual([], b.validate_packet(title, body, labels))
        self.assertIn("auto-review-route: "
                      "https://github.com/ivankaijuntse/arbor/pull/9 "
                      "| role: primary", body)
        egg = b.plan_review_route(self.event(self.result(
            "https://github.com/ivankaijuntse/egg/pull/3")), [])
        self.assertEqual(["muse-integrator-2"], egg[0][2])
        unknown = b.plan_review_route(self.event(self.result(
            "https://github.com/ivankaijuntse/newrepo/pull/1")), [])
        self.assertEqual(["muse-integrator"], unknown[0][2])  # never drop
    def test_tier_b_adds_second_review_other_integrator(self):
        plan = b.plan_review_route(
            self.event(self.result(tier=" | tier: B")), [])
        self.assertEqual(2, len(plan))
        self.assertEqual(["muse-integrator"], plan[0][2])
        self.assertEqual(["muse-integrator-2"], plan[1][2])
        self.assertTrue(plan[1][0].startswith("second review: arbor PR #9"))
        self.assertEqual([], b.validate_packet(*plan[1][:2], plan[1][2]))
    def test_no_route_cases(self):
        cases = [
            # Integrator's own review RESULT must not route itself.
            self.event(self.result(), labels=("muse-integrator",)),
            self.event(self.result(), labels=("muse-orchestrator",)),
            self.event(self.result().replace("done", "failed")),
            self.event("RESULT #677 | status: done | summary: s | "
                       "evidence: no PR here | blockers: none"),
            # PR link only in summary, not evidence: not routed.
            self.event("RESULT #677 | status: done | summary: follows "
                       "https://github.com/ivankaijuntse/arbor/pull/9 | "
                       "evidence: notes | blockers: none"),
            # Other owner's PR, wrong issue, outsider author, edit event.
            self.event(self.result("https://github.com/other/arbor/pull/9")),
            self.event(self.result(number=676)),
            self.event(self.result(), login="etse1288"),
            self.event(self.result(), action="edited"),
            self.event("CLAIM muse-builder-3 | areas: x | base: a | "
                       "lease-until: 2026-12-26T23:09:00Z"),
        ]
        for ev in cases:
            self.assertEqual([], b.plan_review_route(ev, []), ev)
    def test_dedupe_open_manual_and_auto(self):
        url = "https://github.com/ivankaijuntse/arbor/pull/9"
        manual = {"number": 700, "state": "open",
                  "title": "review: arbor PR #9 (board #677)",
                  "body": f"TASK | goal: review {url}",
                  "labels": [{"name": "muse-integrator"}]}
        self.assertEqual([], b.plan_review_route(
            self.event(self.result()), [manual]))
        # Title-only reference (no URL in body) also dedupes.
        title_only = dict(manual, body="TASK | goal: review it")
        self.assertEqual([], b.plan_review_route(
            self.event(self.result()), [title_only]))
        # Closed review does not block a fix-round re-review.
        closed = dict(manual, state="closed")
        self.assertEqual(1, len(b.plan_review_route(
            self.event(self.result()), [closed])))
        # A builder fix task linking the PR is not a review task.
        fix = dict(manual, title="fix: arbor PR #9 defects",
                   labels=[{"name": "muse-builder-1"}])
        self.assertEqual(1, len(b.plan_review_route(
            self.event(self.result()), [fix])))
    def test_dedupe_roles_do_not_cross_satisfy(self):
        url = "https://github.com/ivankaijuntse/arbor/pull/9"
        second = {"number": 701, "state": "open",
                  "title": "second review: arbor PR #9 (board #677, Tier B)",
                  "body": f"auto-review-route: {url} | role: second",
                  "labels": [{"name": "muse-integrator-2"}]}
        plan = b.plan_review_route(
            self.event(self.result(tier=" | tier: B")), [second])
        self.assertEqual(1, len(plan))  # primary still created
        self.assertTrue(plan[0][0].startswith("review:"))
        primary = dict(second, number=702, title="review: arbor PR #9",
                       body=f"auto-review-route: {url} | role: primary",
                       labels=[{"name": "muse-integrator"}])
        plan = b.plan_review_route(
            self.event(self.result(tier=" | tier: B")), [primary])
        self.assertEqual(1, len(plan))  # second still created
        self.assertTrue(plan[0][0].startswith("second review:"))
    def test_priority_inherited_and_multiple_prs(self):
        ev = self.event(
            "RESULT #677 | status: done | summary: s | evidence: "
            "https://github.com/ivankaijuntse/egg/pull/3 and "
            "https://github.com/ivankaijuntse/egg/pull/3 plus "
            "https://github.com/ivankaijuntse/war/pull/4 | blockers: none",
            issue_body="TASK | goal: g | priority: P0")
        plan = b.plan_review_route(ev, [])
        self.assertEqual(2, len(plan))  # duplicate URL deduped
        self.assertIn("| priority: P0 |", plan[0][1])
        self.assertEqual(["muse-integrator-2"], plan[1][2])  # war partition

class WorkflowHardening(unittest.TestCase):
    # Public repo: workflows must not let issue/comment text reach a shell,
    # must stay least-privilege, pinned, and time-bounded (board #244,
    # guard gaps from advisory #249).
    def workflows(self, root=None):
        root = root or os.path.join(os.path.dirname(__file__), "..",
                                    ".github", "workflows")
        # Both extensions: a *.yaml workflow must not evade these checks.
        files = sorted(glob.glob(os.path.join(root, "*.yml")) +
                       glob.glob(os.path.join(root, "*.yaml")))
        return {os.path.basename(f): pathlib.Path(f).read_text() for f in files}
    def scalars(self, text, key):
        # Values of `key:` entries, including indented block scalars
        # (run: | / > and block env:), as (inline_value, block_text).
        lines, out = text.splitlines(), []
        for i, line in enumerate(lines):
            m = re.match(r"^(\s*)(- )?['\"]?" + key + r"['\"]?\s*:\s*(.*?)\s*$", line)
            if not m:
                continue
            # Block content is indented past the key; for "- run:" the key
            # starts two columns after the dash, so sibling keys (env:)
            # at that column end the block.
            indent = len(m.group(1)) + (2 if m.group(2) else 0)
            value, block = m.group(3), []
            # Block-scalar headers: |/> with chomping (+/-) and/or an
            # indentation digit in either order, plus optional comment
            # (run: |2, >+2, |- # comment) must still scan the block.
            if value == "" or re.fullmatch(
                    r"[|>](?:[+-]?\d?|\d[+-]?)\s*(?:#.*)?", value):
                for nxt in lines[i + 1:]:
                    if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                        break
                    block.append(nxt)
            out.append((value, "\n".join(block)))
        return out
    def check_workflow(self, name, text):
        # Exactly one permissions:, at top level: a job-level permissions:
        # would override (and could escalate) the least-privilege default.
        perms = re.findall(r"(?m)^([ \t]*)permissions\s*:(.*)$", text)
        self.assertEqual(1, len(re.findall(r"['\"]?permissions['\"]?\s*:", text)), name)
        allowed = (" {contents: read}" if name == "board-smoke.yml"
                   else " {contents: read, issues: write}")
        self.assertEqual([("", allowed)], perms, name)
        self.assertIn("timeout-minutes:", text, name)
        self.assertIn("persist-credentials: false", text, name)
        self.assertNotIn("pull_request_target", text, name)
        # Quoted/spaced/flow uses keys ("uses":, uses :, {uses: ...})
        # must not evade the full-SHA pin check.
        for uses in re.findall(
                r"(?:^[\s-]*|[{,]\s*)['\"]?uses['\"]?\s*:\s*['\"]?([^\s'\"},#]+)",
                text, re.M):
            self.assertRegex(uses, r"@[0-9a-f]{40}$", name + " " + uses)
        # No interpolation into a shell, single-line or multiline block.
        for value, block in self.scalars(text, "run"):
            self.assertNotIn("${{", value + "\n" + block, name)
        # Flow-style steps (- {run: "echo ${{ ... }}"}) evade the
        # anchored run: scan; reject interpolation on flow run lines.
        for line in text.splitlines():
            if re.search(r"[{,]\s*['\"]?run['\"]?\s*:", line):
                self.assertNotIn("${{", line, name)
        # env: is the one place interpolation is needed; only the token.
        for value, block in self.scalars(text, "env"):
            env = value + "\n" + block
            exprs = re.findall(r"\$\{\{(.*?)\}\}", env)
            self.assertEqual(env.count("${{"), len(exprs), name)
            for expr in exprs:
                self.assertEqual("github.token", expr.strip(), name)
    def test_all_workflows_hardened(self):
        wfs = self.workflows()
        # Known workflows must exist; new ones (either extension) are
        # checked below rather than rejected by a fixed count.
        self.assertLessEqual({"board-validate.yml", "board-stale-sweep.yml",
                              "board-metrics.yml", "board-smoke.yml",
                              "board-author-trust.yml",
                              "board-review-route.yml"}, set(wfs))
        for name, text in wfs.items():
            self.check_workflow(name, text)
    def test_author_trust_triggers(self):
        wf = self.workflows()["board-author-trust.yml"]
        self.assertIn("issues: {types: [opened]}", wf)
        self.assertIn("issue_comment: {types: [created]}", wf)
        self.assertIn("scripts/board_ci.py author-trust", wf)
        # No actor gate: the script's author check is the invariant, and
        # it must also see (and spare) owner/bot events.
        self.assertNotIn("github.actor", wf)
    def test_validate_owner_only(self):
        self.assertIn("if: github.actor == 'ivankaijuntse'",
                      self.workflows()["board-validate.yml"])
    def test_review_route_triggers(self):
        wf = self.workflows()["board-review-route.yml"]
        self.assertIn("issue_comment: {types: [created]}", wf)
        self.assertIn("if: github.actor == 'ivankaijuntse'", wf)
        self.assertIn("scripts/board_ci.py review-route", wf)
        # Serialized runs: dedupe check cannot race a second RESULT.
        self.assertIn("concurrency: board-review-route", wf)
    def test_schedules(self):
        wfs = self.workflows()
        self.assertIn('cron: "23 */6 * * *"', wfs["board-metrics.yml"])  # every 6h
        self.assertIn('cron: "41 9 * * *"', wfs["board-smoke.yml"])      # nightly
        self.assertIn("scripts/board_ci.py smoke", wfs["board-smoke.yml"])
        self.assertNotIn("issues: write", wfs["board-smoke.yml"])
    # Synthetic evasions the guards above must reject (advisory #249).
    GOOD = ("permissions: {contents: read, issues: write}\njobs:\n  j:\n"
            "    timeout-minutes: 5\n    steps:\n"
            "      - uses: actions/checkout@" + "a" * 40 + "\n"
            "        with: {persist-credentials: false}\n"
            "      - run: python3 scripts/board_ci.py validate\n"
            "        env: {GITHUB_TOKEN: \"${{ github.token }}\"}\n")
    def test_yaml_extension_included(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "extra.yaml").write_text(self.GOOD)
            self.assertEqual(["extra.yaml"], list(self.workflows(d)))
    def test_multiline_run_interpolation_rejected(self):
        bad = self.GOOD.replace(
            "run: python3 scripts/board_ci.py validate",
            "run: |\n          echo ok\n          echo ${{ github.event.issue.title }}")
        with self.assertRaises(AssertionError):
            self.check_workflow("bad.yml", bad)
        # A clean block run followed by sibling env: token stays allowed.
        clean = self.GOOD.replace(
            "run: python3 scripts/board_ci.py validate",
            "run: |\n          echo ok\n          python3 scripts/board_ci.py validate")
        self.check_workflow("good.yml", clean)
    def test_env_interpolation_rejected(self):
        for bad in (self.GOOD.replace("github.token", "github.event.issue.title"),
                    self.GOOD.replace(
                        'env: {GITHUB_TOKEN: "${{ github.token }}"}',
                        "env:\n          TITLE: ${{ github.event.issue.title }}")):
            with self.assertRaises(AssertionError):
                self.check_workflow("bad.yml", bad)
        self.check_workflow("good.yml", self.GOOD)  # token env stays allowed
    def test_block_scalar_header_variants_rejected(self):
        # Indentation/chomping/comment header variants (advisory #257):
        # run: |2, >+2, |- # comment, |2-, >-2 must still scan the block.
        for header in ("|2", ">+2", "|- # comment", "|2-", ">-2",
                       ">2 # note", "|+9"):
            bad = self.GOOD.replace(
                "run: python3 scripts/board_ci.py validate",
                "run: %s\n          echo ${{ github.event.issue.title }}"
                % header)
            with self.assertRaises(AssertionError, msg=header):
                self.check_workflow("bad.yml", bad)
            clean = self.GOOD.replace(
                "run: python3 scripts/board_ci.py validate",
                "run: %s\n          python3 scripts/board_ci.py validate"
                % header)
            self.check_workflow("good.yml", clean)
    def test_flow_style_run_interpolation_rejected(self):
        # Flow mapping steps evade the anchored run: scan (advisory #257).
        for step in ('- {run: "echo ${{ github.event.issue.title }}"}',
                     "- {name: x, run: 'echo ${{ github.event.issue.title }}'}",
                     '- {"run": "echo ${{ github.event.issue.title }}"}'):
            bad = self.GOOD.replace(
                "- run: python3 scripts/board_ci.py validate", step)
            with self.assertRaises(AssertionError, msg=step):
                self.check_workflow("bad.yml", bad)
        clean = self.GOOD.replace(
            "- run: python3 scripts/board_ci.py validate",
            '- {run: "python3 scripts/board_ci.py validate"}')
        self.check_workflow("good.yml", clean)
    def test_quoted_spaced_uses_pin_checked(self):
        # Quoted/spaced/flow uses keys evade the pin check (#257).
        for uses in ('"uses": actions/checkout@v4',
                     "'uses': actions/checkout@v4",
                     "uses : actions/checkout@v4",
                     "{uses: actions/checkout@v4}"):
            bad = self.GOOD.replace(
                "- uses: actions/checkout@" + "a" * 40, "- " + uses)
            with self.assertRaises(AssertionError, msg=uses):
                self.check_workflow("bad.yml", bad)
        pinned = self.GOOD.replace("- uses: actions/checkout@",
                                   '- "uses" : "actions/checkout@')
        pinned = pinned.replace("a" * 40 + "\n", "a" * 40 + '"\n')
        self.check_workflow("good.yml", pinned)
    def test_job_level_permissions_rejected(self):
        bad = self.GOOD.replace("    timeout-minutes: 5",
                                "    permissions: {contents: write}\n"
                                "    timeout-minutes: 5")
        with self.assertRaises(AssertionError):
            self.check_workflow("bad.yml", bad)

if __name__ == "__main__":
    unittest.main()
