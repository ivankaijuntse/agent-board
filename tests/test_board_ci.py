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
            "BLOCKED #52 | reason: r | needs: owner | resume-when: merged", 52))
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
            {"body": "BLOCKED #1 | reason: r | needs: n | resume-when: w",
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

class WorkflowHardening(unittest.TestCase):
    # Public repo: workflows must not let issue/comment text reach a shell,
    # must stay least-privilege, pinned, and time-bounded (board #244).
    def workflows(self):
        root = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows")
        return {os.path.basename(f): pathlib.Path(f).read_text()
                for f in glob.glob(os.path.join(root, "*.yml"))}
    def test_all_workflows_hardened(self):
        wfs = self.workflows()
        self.assertEqual(4, len(wfs))
        for name, text in wfs.items():
            # Smoke posts nothing to the board: contents: read only.
            expected = ("permissions: {contents: read}" if name == "board-smoke.yml"
                        else "permissions: {contents: read, issues: write}")
            self.assertIn(expected, text, name)
            if name == "board-smoke.yml":
                self.assertNotIn("issues: write", text, name)
            self.assertIn("timeout-minutes:", text, name)
            self.assertIn("persist-credentials: false", text, name)
            self.assertNotIn("pull_request_target", text, name)
            for uses in re.findall(r"uses: (\S+)", text):
                self.assertRegex(uses, r"@[0-9a-f]{40}$", name + " " + uses)
            for run in re.findall(r"run: (.+)", text):
                self.assertNotIn("${{", run, name)
    def test_validate_owner_only(self):
        self.assertIn("if: github.actor == 'ivankaijuntse'",
                      self.workflows()["board-validate.yml"])
    def test_schedules(self):
        wfs = self.workflows()
        self.assertIn('cron: "23 */6 * * *"', wfs["board-metrics.yml"])  # every 6h
        self.assertIn('cron: "41 9 * * *"', wfs["board-smoke.yml"])      # nightly
        self.assertIn("scripts/board_ci.py smoke", wfs["board-smoke.yml"])

if __name__ == "__main__":
    unittest.main()
