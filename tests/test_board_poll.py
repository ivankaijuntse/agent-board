import json, os, sys, unittest
from datetime import datetime, timezone
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import board_poll as bp

NOW = datetime(2026, 12, 28, 1, 0, tzinfo=timezone.utc)


def issue(n, labels=(), comments=0, **kw):
    return {"number": n, "title": f"task {n}", "body": "",
            "labels": [{"name": l} for l in labels],
            "created_at": "2026-12-28T00:55:00Z",
            "updated_at": "2026-12-28T00:59:00Z",
            "comments": comments, "user": {"login": "ivankaijuntse"}, **kw}


class FakeRunner:
    """Stands in for subprocess.run of the connector helper."""

    def __init__(self, pages, envelope="data"):
        self.pages = pages  # path substring -> data (or (status, data))
        self.envelope = envelope  # payload key: "data" or "body" (#728)
        self.calls = []

    def __call__(self, argv, capture_output=True, text=True):
        path = argv[-1]
        self.calls.append(path)
        for key, value in self.pages.items():
            if key in path:
                status, data = value if isinstance(value, tuple) \
                    else (200, value)
                payload = {"status": status, self.envelope: data}
                if self.envelope == "body":
                    payload["headers"] = {}
                return type("P", (), {
                    "stdout": json.dumps(payload),
                    "stderr": "", "returncode": 0})()
        raise AssertionError(f"unexpected helper path {path}")


class Poll(unittest.TestCase):
    def test_mine_reconciles_and_comments_loop(self):
        issues = [issue(2, ["muse-builder-1", "claimed"], comments=1),
                  issue(3, ["muse-builder-2"], comments=0),
                  issue(4, ["muse-builder-1"], comments=0)]
        runner = FakeRunner({
            "/issues?state=open": issues,
            "/issues/2/comments": [
                {"body": "CLAIM muse-builder-1 | areas: x | base: a "
                         "| lease-until: 2026-12-28T01:10:00Z",
                 "user": {"login": "ivankaijuntse"}}],
        })
        proj, seen = bp.poll("helper", "o/r", "muse-builder-1", {}, NOW,
                             runner)
        self.assertEqual([2, 3, 4], proj["open_ids"])
        self.assertEqual([2, 4], [m["number"] for m in proj["mine"]])
        # Changed comments were fetched and re-projected before return.
        self.assertEqual([2], proj["comments_fetched"])
        self.assertEqual([], proj["comments_needed"])
        self.assertEqual(1, seen["2"]["comments"])
        self.assertTrue(all("since" not in c for c in runner.calls))

    def test_no_comment_fetch_when_counts_unchanged(self):
        issues = [issue(2, ["muse-builder-1", "claimed"], comments=1)]
        runner = FakeRunner({"/issues?state=open": issues})
        seen = {"2": {"comments": 1, "result_pr": None,
                      "lease_until": None}}
        proj, _ = bp.poll("helper", "o/r", "muse-builder-1", seen, NOW,
                          runner)
        self.assertEqual([], proj["comments_needed"])
        self.assertEqual(1, len(runner.calls))

    def test_orchestrator_label_mine(self):
        issues = [issue(8, ["orchestrator"]), issue(9, ["muse-builder-1"])]
        runner = FakeRunner({"/issues?state=open": issues})
        proj, _ = bp.poll("helper", "o/r", "orchestrator", {}, NOW, runner)
        self.assertEqual([8], [m["number"] for m in proj["mine"]])

    def test_raw_fallback_on_non_200(self):
        runner = FakeRunner({"/issues?state=open": (403, {"message": "x"})})
        with self.assertRaises(bp.RawFallback) as ctx:
            bp.poll("helper", "o/r", "muse-builder-1", {}, NOW, runner)
        self.assertIn("403", ctx.exception.raw)

    def test_body_envelope_poll(self):
        # muse-integrator-2's github_api.py prints
        # {"status","headers","body"} (board #728).
        issues = [issue(2, ["muse-integrator-2"], comments=0),
                  issue(3, ["muse-builder-1"], comments=0)]
        runner = FakeRunner({"/issues?state=open": issues},
                            envelope="body")
        proj, _ = bp.poll("/x/bin/github_api.py", "o/r",
                          "muse-integrator-2", {}, NOW, runner)
        self.assertEqual(proj["open_count"], len(proj["open_ids"]))
        self.assertEqual([2], [m["number"] for m in proj["mine"]])
        self.assertTrue(all(m["number"] in proj["open_ids"]
                            for m in proj["mine"]))

    def test_body_envelope_non_200_raw_fallback_unchanged(self):
        runner = FakeRunner({"/issues?state=open": (403, {"message": "x"})},
                            envelope="body")
        with self.assertRaises(bp.RawFallback) as ctx:
            bp.poll("helper", "o/r", "muse-builder-1", {}, NOW, runner)
        self.assertEqual(
            {"status": 403, "body": {"message": "x"}, "headers": {}},
            json.loads(ctx.exception.raw))

    def test_envelope_without_data_or_body_raw_fallback(self):
        def runner(argv, capture_output=True, text=True):
            return type("P", (), {
                "stdout": json.dumps({"status": 200}),
                "stderr": "", "returncode": 0})()
        with self.assertRaises(bp.RawFallback):
            bp.poll("helper", "o/r", "muse-builder-1", {}, NOW, runner)

    def test_raw_fallback_on_unparseable(self):
        def runner(argv, capture_output=True, text=True):
            return type("P", (), {"stdout": "not json", "stderr": "",
                                  "returncode": 1})()
        with self.assertRaises(bp.RawFallback):
            bp.poll("helper", "o/r", "muse-builder-1", {}, NOW, runner)

    def test_full_pagination(self):
        page1 = [issue(k) for k in range(100)]
        page2 = [issue(1000), issue(1001)]
        calls = []

        def runner(argv, capture_output=True, text=True):
            calls.append(argv[-1])
            # Parse page exactly: "page=1" is a substring of
            # "per_page=100", which made this fake loop forever
            # (board #711 review).
            from urllib.parse import parse_qs, urlparse
            page = parse_qs(urlparse(argv[-1]).query)["page"][0]
            data = page1 if page == "1" else page2
            return type("P", (), {
                "stdout": json.dumps({"status": 200, "data": data}),
                "stderr": "", "returncode": 0})()

        out = bp.paged("helper", "/repos/o/r/issues?state=open", runner)
        self.assertEqual(102, len(out))
        self.assertEqual(2, len(calls))


class HelperShape(unittest.TestCase):
    def test_argv_pinned_both_shapes(self):
        self.assertEqual(
            ["python3", "/x/bin/gh.py", "GET", "/p"],
            bp.helper_argv("/x/bin/gh.py", "/p"))
        self.assertEqual(
            ["python3", "/x/bin/github_api.py", "request", "GET", "/p"],
            bp.helper_argv("/x/bin/github_api.py", "/p"))

    def test_github_api_helper_poll(self):
        issues = [issue(8, ["muse-integrator"])]
        runner = FakeRunner({"/issues?state=open": issues})
        proj, _ = bp.poll("/x/bin/github_api.py", "o/r",
                          "muse-integrator", {}, NOW, runner)
        self.assertEqual([8], [m["number"] for m in proj["mine"]])

    def test_resolve_helper_explicit_and_default(self):
        self.assertEqual("/x/bin/github_api.py",
                         bp.resolve_helper("/x/bin/github_api.py"))
        # Default resolves to an existing candidate or the documented
        # default path (raw fallback then surfaces a missing helper).
        self.assertTrue(bp.resolve_helper(None).endswith(
            ("gh.py", "github_api.py")))


if __name__ == "__main__":
    unittest.main()
