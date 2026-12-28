import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import batch_dispatch as bd
import board_ci

ROW = {"title": "fix x", "worker": "muse-builder-1", "goal": "fix x",
       "repo/area": "arbor js/", "constraints": "none",
       "done-when": "PR open", "priority": "P1"}

class Parse(unittest.TestCase):
    def test_json_list_and_tasks(self):
        self.assertEqual(1, len(bd.parse_dispatch(json.dumps([ROW]))))
        self.assertEqual(1, len(bd.parse_dispatch(json.dumps({"tasks": [ROW]}))))
    def test_markdown_table(self):
        md = ("| title | worker | goal | area | constraints | done-when |\n"
              "|---|---|---|---|---|---|\n"
              "| fix x | muse-builder-2 | fix x | egg js/ | none | PR open |\n")
        rows = [bd.expand_row(r) for r in bd.parse_dispatch(md)]
        creates, skips = bd.plan(rows)
        self.assertEqual([], skips)
        self.assertEqual(["muse-builder-2"], creates[0]["labels"])
        self.assertIn("repo/area: egg js/", creates[0]["body"])
    def test_markdown_bad_width(self):
        with self.assertRaises(bd.DispatchError):
            bd.parse_dispatch("| a | b |\n|---|---|\n| only |\n")

class Plan(unittest.TestCase):
    def test_packet_passes_board_validator(self):
        creates, _ = bd.plan([bd.expand_row(dict(ROW, parent=636,
                                                 **{"depends-on": 674}))])
        self.assertEqual([], board_ci.validate_packet(
            creates[0]["title"], creates[0]["body"], creates[0]["labels"]))
        self.assertIn("parent: #636", creates[0]["body"])
        self.assertIn("depends-on: #674", creates[0]["body"])
    def test_dedupe_skips_open_title(self):
        creates, skips = bd.plan([bd.expand_row(ROW)], ["Fix X"])
        self.assertEqual(([], 1), (creates, len(skips)))
    def test_validation_errors(self):
        bad = bd.expand_row({"title": "t", "worker": "nobody"})
        with self.assertRaises(bd.DispatchError):
            bd.plan([bad])
        pipe = bd.expand_row(dict(ROW, goal="a | b"))
        with self.assertRaises(bd.DispatchError):
            bd.plan([pipe])
    def test_duplicate_title_worker_rejected(self):
        with self.assertRaises(bd.DispatchError):
            bd.plan([bd.expand_row(ROW), bd.expand_row(ROW)])
    def test_extra_labels(self):
        creates, _ = bd.plan([bd.expand_row(dict(ROW, labels="tier-b, muse-builder-1"))])
        self.assertEqual(["muse-builder-1", "tier-b"], creates[0]["labels"])

class Speculative(unittest.TestCase):
    def pair(self, **kw):
        return [bd.expand_row(dict(ROW, **kw)),
                bd.expand_row(dict(ROW, worker="muse-builder-2", **kw))]
    def test_routine_speculative_rejected(self):
        with self.assertRaises(bd.DispatchError):
            bd.plan(self.pair())
    def test_p0_speculative_allowed(self):
        creates, _ = bd.plan(self.pair(priority="P0"))
        self.assertEqual(2, len(creates))
    def test_tier_b_speculative_allowed(self):
        creates, _ = bd.plan(self.pair(tier="B"))
        self.assertEqual(2, len(creates))
    def test_explicit_flag_routine_rejected(self):
        with self.assertRaises(bd.DispatchError):
            bd.plan([bd.expand_row(dict(ROW, speculative=True))])

class Templates(unittest.TestCase):
    def test_review_template(self):
        row = bd.expand_row({"template": "review", "title": "review: arbor PR #9",
                             "worker": "muse-integrator", "pr": "#9",
                             "repo": "arbor"})
        creates, _ = bd.plan([row])
        self.assertIn("review PR #9 in arbor", creates[0]["body"])
        self.assertIn("priority: P1", creates[0]["body"])
    def test_usage_batch_same_goal_not_speculative(self):
        rows = [bd.expand_row({"template": "usage", "worker": w})
                for w in ("muse-builder-1", "muse-builder-2", "muse-integrator")]
        creates, _ = bd.plan(rows)
        self.assertEqual(["usage check: muse-builder-1",
                          "usage check: muse-builder-2",
                          "usage check: muse-integrator"],
                         [c["title"] for c in creates])
    def test_lane_template_row_overrides(self):
        row = bd.expand_row({"template": "lane", "title": "lane A: auth",
                             "worker": "muse-builder-3", "goal": "auth lane",
                             "area": "trellis src/auth", "parent": 617,
                             "priority": "P0"})
        creates, _ = bd.plan([row])
        self.assertIn("repo/area: trellis src/auth", creates[0]["body"])
        self.assertIn("priority: P0", creates[0]["body"])  # row beats template
    def test_unknown_template(self):
        with self.assertRaises(bd.DispatchError):
            bd.expand_row({"template": "../etc/passwd", "title": "t"})

class HelperEmit(unittest.TestCase):
    def test_commands_quote_payload(self):
        creates, _ = bd.plan([bd.expand_row(dict(ROW, title="it's x"))])
        cmds = bd.helper_commands(creates, "ivankaijuntse/agent-board")
        self.assertEqual(1, len(cmds))
        self.assertIn("gh.py POST /repos/ivankaijuntse/agent-board/issues", cmds[0])
        self.assertIn("it'\"'\"'s x", cmds[0])  # shell-quoted, no breakout

if __name__ == "__main__":
    unittest.main()
