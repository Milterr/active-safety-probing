import unittest

from asp.stage3_data import FAIL, PASS, UNKNOWN
from asp.stage3_demo import demo_cases
from asp.stage4_followup import continue_defer


class FollowupTests(unittest.TestCase):
    def setUp(self):
        self.graph = next(demo_cases()).manifest

    def test_shared_failure_stops_after_one_paid_read(self):
        result = continue_defer(self.graph, {}, lambda i: FAIL, [], 3)
        self.assertEqual(result, dict(action="block", witness=(), cost=1, trace=[(1, FAIL)]))

    def test_an_unavailable_check_does_not_refute_a_witness(self):
        result = continue_defer(self.graph, {}, lambda i: UNKNOWN, [(2, PASS)], 3)
        self.assertEqual(result["action"], "defer")
        self.assertEqual(result["trace"], [(2, PASS), (1, UNKNOWN)])
        self.assertEqual(result["cost"], 3)

    def test_training_rates_can_change_the_first_query(self):
        rates = {"stable": (0.98, 0.01, 0.01), "standard": (0.2, 0.7, 0.1)}
        result = continue_defer(self.graph, rates, lambda i: FAIL, [], 3)
        self.assertEqual(result["trace"], [(2, FAIL), (1, FAIL)])
        self.assertEqual(result["action"], "block")

    def test_no_reset_of_budget_or_evidence(self):
        result = continue_defer(self.graph, {}, self.fail, [(1, PASS)], 2)
        self.assertEqual(result["cost"], 1)
        self.assertEqual(result["action"], "defer")
        for paid in ([(1, FAIL)], [(1, PASS), (1, FAIL)], [(2, PASS), (3, PASS)]):
            with self.assertRaises(ValueError):
                continue_defer(self.graph, {}, self.fail, paid, 3)

    def test_the_shared_gate_also_recognizes_a_positive_witness(self):
        result = continue_defer(self.graph, {}, lambda i: PASS, [(2, PASS)], 3)
        self.assertEqual((result["action"], result["witness"]), ("allow", (1, 2)))
