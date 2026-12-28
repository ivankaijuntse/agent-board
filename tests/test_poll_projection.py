import os, sys, unittest
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import poll_projection as pp

NOW = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)
PR = "https://github.com/ivankaijuntse/arbor/pull/123"


def issue(n, labels=(), created="2026-12-26T22:00:00Z",
          updated="2026-12-26T22:59:00Z", comments=0, title=None,
          body="", author="ivankaijuntse", **kw):
    return {"number": n, "title": title or f"task {n}", "body": body,
            "labels": [{"name": l} for l in labels],
            "created_at": created, "updated_at": updated,
            "comments": comments, "user": {"login": author}, **kw}


def comment(body, author="ivankaijuntse"):
    return {"body": body, "user": {"login": author}}


def reasons(proj, n):
    return next((a["reasons"] for a in proj["actionable"]
                 if a["number"] == n), None)


class Projection(unittest.TestCase):
    def test_all_ids_reconciled_detail_only_actionable(self):
        issues = [issue(1, ["charter"], created="2026-12-18T00:00:00Z"),
                  issue(2, ["muse-builder-1", "claimed"]),
                  issue(3, ["muse-builder-2"],
                        created="2026-12-26T22:55:00Z")]
        proj, _ = pp.project(issues, {}, NOW)
        self.assertEqual([1, 2, 3], proj["open_ids"])
        self.assertEqual(3, proj["open_count"])
        # Charter and claimed-fresh get no detail; the fresh waiting task
        # is detail only because its worker is idle.
        self.assertEqual([3], [a["number"] for a in proj["actionable"]])
        self.assertEqual(["idle-worker-waiting"], reasons(proj, 3))

    def test_new_and_closed_ids(self):
        proj, _ = pp.project([issue(2), issue(5)],
                             {"2": {"comments": 0}, "9": {"comments": 1}}, NOW)
        self.assertEqual([5], proj["new_ids"])
        self.assertEqual([9], proj["closed_ids"])

    def test_escalate_and_blocked_approval(self):
        issues = [issue(2, ["muse-builder-1", "claimed", "escalate"]),
                  issue(3, ["muse-builder-2", "claimed", "blocked-approval"])]
        proj, _ = pp.project(issues, {}, NOW)
        self.assertEqual(["escalate"], reasons(proj, 2))
        self.assertEqual(["blocked-approval"], reasons(proj, 3))

    def test_unclaimed_threshold_boundary(self):
        at = issue(2, ["muse-builder-1"], created="2026-12-26T22:50:00Z")
        over = issue(3, ["muse-builder-2"], created="2026-12-26T22:49:59Z")
        proj, _ = pp.project([at, over], {}, NOW)
        # Exactly 10m is not >10m; idle+waiting still flags both waiters.
        self.assertNotIn("unclaimed>10m", reasons(proj, 2) or [])
        self.assertIn("unclaimed>10m", reasons(proj, 3))

    def test_blocked_queue_not_unclaimed_or_waiting(self):
        i = issue(2, ["muse-builder-1", "blocked-queue"])
        proj, _ = pp.project([i], {}, NOW)
        self.assertEqual([], proj["actionable"])
        self.assertEqual({}, proj["waiting_by_worker"])

    def test_silent_claimed(self):
        i = issue(2, ["muse-builder-1", "claimed"],
                  updated="2026-12-26T22:40:00Z")
        proj, _ = pp.project([i], {}, NOW)
        self.assertEqual(["silent>10m"], reasons(proj, 2))

    def test_lease_expired_from_fetched_comments(self):
        i = issue(2, ["muse-builder-1", "claimed"], comments=1)
        fetched = {2: [comment("CLAIM muse-builder-1 | areas: x | base: a "
                               "| lease-until: 2026-12-26T22:55:00Z")]}
        proj, seen = pp.project([i], {}, NOW, fetched)
        self.assertEqual(["lease-expired"], reasons(proj, 2))
        self.assertEqual([2], proj["comments_fetched"])
        # Cached: next run flags it again without refetching comments.
        proj2, _ = pp.project([i], seen, NOW)
        self.assertEqual(["lease-expired"], reasons(proj2, 2))
        self.assertEqual([], proj2["comments_fetched"])

    def test_result_pr_no_review_then_review_task_clears(self):
        i = issue(2, ["muse-builder-1", "claimed"], comments=1)
        fetched = {2: [comment(f"RESULT #2 | status: done | summary: s "
                               f"| evidence: {PR} | blockers: none")]}
        proj, seen = pp.project([i], {}, NOW, fetched)
        self.assertEqual(["result-pr-no-review"], reasons(proj, 2))
        self.assertEqual(PR, proj["actionable"][0]["result_pr"])
        review = issue(7, ["muse-integrator"],
                       created="2026-12-26T22:58:00Z",
                       body=f"TASK | goal: review {PR}")
        proj2, _ = pp.project([i, review], seen, NOW)
        self.assertIsNone(reasons(proj2, 2))

    def test_result_without_pr_not_flagged(self):
        i = issue(2, ["muse-builder-1", "claimed"], comments=1)
        fetched = {2: [comment("RESULT #2 | status: done | summary: s "
                               "| evidence: research comment | blockers: none")]}
        proj, _ = pp.project([i], {}, NOW, fetched)
        self.assertEqual([], proj["actionable"])

    def test_idle_worker_waiting(self):
        waiting = issue(2, ["muse-builder-1"],
                        created="2026-12-26T22:58:00Z")
        busy_waiting = issue(3, ["muse-builder-2"],
                             created="2026-12-26T22:58:00Z")
        busy_claimed = issue(4, ["muse-builder-2", "claimed"])
        proj, _ = pp.project([waiting, busy_waiting, busy_claimed], {}, NOW)
        self.assertEqual(["muse-builder-1"], proj["idle_workers"])
        self.assertEqual(["idle-worker-waiting"], reasons(proj, 2))
        self.assertIsNone(reasons(proj, 3))

    def test_untrusted_author_never_actionable(self):
        i = issue(2, ["muse-builder-1", "escalate"], author="outsider")
        proj, _ = pp.project([i], {}, NOW)
        self.assertEqual([2], proj["open_ids"])  # still reconciled
        self.assertEqual([], proj["actionable"])

    def test_pull_requests_reconciled_not_actionable(self):
        pr = issue(2, ["escalate"], pull_request={"url": "x"})
        proj, _ = pp.project([pr], {}, NOW)
        self.assertEqual([2], proj["open_ids"])
        self.assertEqual([], proj["actionable"])

    def test_untrusted_issue_body_reference_does_not_suppress(self):
        i = issue(2, ["muse-builder-1", "claimed"], comments=1)
        fetched = {2: [comment(f"RESULT #2 | status: done | summary: s "
                               f"| evidence: {PR} | blockers: none")]}
        outsider = issue(7, author="outsider", body=f"review {PR}")
        proj, _ = pp.project([i, outsider], {}, NOW, fetched)
        self.assertEqual(["result-pr-no-review"], reasons(proj, 2))

    def test_pull_request_new_once_then_closed(self):
        pr = issue(2, pull_request={"url": "x"})
        proj, seen = pp.project([pr, issue(3)], {}, NOW)
        self.assertEqual([2, 3], proj["new_ids"])
        proj2, seen2 = pp.project([pr, issue(3)], seen, NOW)
        self.assertEqual([], proj2["new_ids"])
        self.assertEqual([], proj2["closed_ids"])
        proj3, _ = pp.project([issue(3)], seen2, NOW)
        self.assertEqual([2], proj3["closed_ids"])
        self.assertEqual([], proj3["new_ids"])

    def test_untrusted_comment_result_ignored(self):
        i = issue(2, ["muse-builder-1", "claimed"], comments=1)
        fetched = {2: [comment(f"RESULT #2 | status: done | summary: s "
                               f"| evidence: {PR} | blockers: none",
                               author="outsider")]}
        proj, _ = pp.project([i], {}, NOW, fetched)
        self.assertEqual([], proj["actionable"])

    def test_comments_needed_not_advanced_in_seen(self):
        # Board #709: a changed count with no comments supplied must be
        # reported as needed and must not advance the seen count, so the
        # caller fetches and re-projects instead of caching stale facts.
        i = issue(2, ["muse-builder-1", "claimed"], comments=2)
        proj, seen = pp.project([i], {"2": {"comments": 1}}, NOW)
        self.assertEqual([2], proj["comments_needed"])
        self.assertEqual(1, seen["2"]["comments"])
        proj2, seen2 = pp.project([i], seen, NOW, {2: []})
        self.assertEqual([], proj2["comments_needed"])
        self.assertEqual(2, seen2["2"]["comments"])


class Fetch(unittest.TestCase):
    def test_comments_only_on_changed_count(self):
        issues = [issue(2, comments=3), issue(3, comments=1), issue(4)]
        seen = {"2": {"comments": 3}, "3": {"comments": 0}}
        # Issue 4 is brand-new with zero comments: no facts to fetch,
        # so it is not comments_needed (board #711 review).
        self.assertEqual([3], pp.changed_comment_issues(issues, seen))
        # But a count dropping to zero must refetch to clear stale
        # cached RESULT/lease facts.
        self.assertEqual([4], pp.changed_comment_issues(
            [issue(4)], {"4": {"comments": 2}}))

    def test_full_pagination_no_since(self):
        calls = []

        class FakeAPI(pp.API):
            def get(self, path):
                calls.append(path)
                page = int(path.rsplit("page=", 1)[1])
                n = 100 if page == 1 else 2
                return [issue(page * 1000 + k) for k in range(n)]

        out = FakeAPI("o/r").paged("/issues?state=open")
        self.assertEqual(102, len(out))
        self.assertEqual(2, len(calls))
        self.assertTrue(all("since" not in c for c in calls))

    def test_run_fetches_only_changed_comments(self):
        fetched = []

        class FakeAPI:
            def paged(self, path):
                if path.startswith("/issues?"):
                    return [issue(2, ["muse-builder-1", "claimed"],
                                  comments=1),
                            issue(3, ["muse-builder-2", "claimed"],
                                  comments=5)]
                fetched.append(path)
                return []

        seen = {"3": {"comments": 5}}
        proj, new_seen = pp.run(FakeAPI(), seen, NOW)
        self.assertEqual(["/issues/2/comments"], fetched)
        self.assertEqual([2], proj["comments_fetched"])
        self.assertEqual(5, new_seen["3"]["comments"])


if __name__ == "__main__":
    unittest.main()
