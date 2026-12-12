import unittest

from asp.stage3_demo import demo_cases
from asp.stage3_transfer import conduct
from asp.stage4 import METHODS, experiment
from asp.stage4_timing import replay


class FiveStrategies(unittest.TestCase):
    def test_same_visible_inputs_and_offline_unknown(self):
        cases = list(demo_cases())
        self.assertEqual(cases[0].manifest, cases[1].manifest)
        rates = {kind: (0.9, 0.05, 0.05) for kind in ("standard", "stable")}
        rows, details, _ = experiment(cases, rates, {str(b): "parent_first" for b in (3, 5, 7, 9)})
        self.assertEqual(len(rows), len(METHODS) * 4 * len(cases))
        self.assertEqual({d["group"] for d in details}, {"unavailable"})
        for method in METHODS:
            paid = [r for r in rows if r["budget"] == 3 and r["method"] == method]
            self.assertEqual([r["action"] for r in paid], ["allow", "block", "defer", "defer"])
            self.assertEqual(len({r["trace"][0][0] for r in paid}), 1)
            self.assertEqual(paid[2]["trace"], paid[3]["trace"])

    def test_timer_replays_only_requested_receipts(self):
        graph = next(demo_cases()).manifest
        row = conduct(graph, lambda _: 1, 3, "traverse", {})
        self.assertGreater(replay(graph, {}, "parent_first", row), 0)
        row["trace"][0] = (3, 1)
        with self.assertRaises(ValueError):
            replay(graph, {}, "parent_first", row)
