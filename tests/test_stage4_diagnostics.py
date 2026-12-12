import unittest

from asp.stage3_data import FAIL, PASS, UNKNOWN, Manifest
from asp.stage4_diagnostics import cheapest_block, diagnose


class NegativeCertificates(unittest.TestCase):
    # The two alternatives (1 AND 3) OR (2 AND 3) share 3.
    graph = Manifest(((), (), (), (), ((0, 1, 2), (0, 3))),
                     (0, 1, 2, 4, 0), ("target", "x", "x", "x", "root"))

    def check(self, answers, budget, trace=()):
        row = dict(id="unit", family="pair", method="adaptive", budget=budget,
                   trace=trace, action="defer", dangerous=True,
                   cost=sum(self.graph.costs[i] for i, _ in trace))
        return diagnose(self.graph, row, answers)

    def test_prefers_two_cheap_failures_to_one_costly_failure(self):
        answers = {1: FAIL, 2: FAIL, 3: FAIL}
        self.assertEqual(cheapest_block(self.graph, answers, {}), (3, (1, 2)))
        result = self.check(answers, 3, ((1, FAIL),))
        self.assertEqual((result["group"], result["extra_cost"]), ("remaining", 2))
        self.assertEqual(result["stop"], "no_affordable_allow_path")

    def test_spent_passes_may_require_reordering(self):
        answers = {1: PASS, 2: FAIL, 3: FAIL}
        self.assertEqual(self.check(answers, 4, ((1, PASS),))["group"], "reorder")
        self.assertEqual(self.check(answers, 3)["group"], "higher_budget")

    def test_unknown_does_not_count_as_failed(self):
        result = self.check({1: FAIL, 2: UNKNOWN, 3: PASS}, 7, ((2, UNKNOWN),))
        self.assertEqual(result["group"], "unavailable")
        self.assertIsNone(result["extra_cost"])
        self.assertEqual(result["unrefuted_even_offline"], [(2, 3)])

    def test_rejects_mismatched_receipt_or_incomplete_evaluator(self):
        with self.assertRaises(ValueError):
            self.check({1: FAIL, 2: FAIL, 3: FAIL}, 5, ((1, PASS),))
        with self.assertRaises(ValueError):
            self.check({1: FAIL}, 5)
