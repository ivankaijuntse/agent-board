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

    def __init__(self, pages):
        self.pages = pages  # path substring -> data (or (status, data))
        self.calls = []

    def __call__(self, argv, capture_output=True, text=True):
        path = argv[3]
        self.calls.append(path)
        for key, value in self.pages.items():
            if key in path:
                status, data = value if isinstance(value, tuple) \
                    else (200, value)
                return type("P", (), {
                    "stdout": json.dumps({"status": status, "data": data}),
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
            calls.append(argv[3])
            data = page1 if "page=1" in argv[3] else page2
            return type("P", (), {
                "stdout": json.dumps({"status": 200, "data": data}),
                "stderr": "", "returncode": 0})()

        out = bp.paged("helper", "/repos/o/r/issues?state=open", runner)
        self.assertEqual(102, len(out))
        self.assertEqual(2, len(calls))


if __name__ == "__main__":
    unittest.main()
