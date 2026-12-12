import unittest

from asp.stage3 import BUDGETS
from asp.stage4 import METHODS
from asp.stage4_audit import check_times, key, unique
from asp.stage4_cases import check_diagnosis
from asp.stage3_data import FAIL
from asp.stage3_demo import demo_cases


class AuditFailures(unittest.TestCase):
    def test_duplicates_are_not_evidence(self):
        item = {"id": "test", "method": "greedy", "budget": 7}
        with self.assertRaises(ValueError):
            unique([item, item], {key(item)})

    def test_rejects_more_expensive_proof(self):
        graph = next(demo_cases()).manifest
        row = dict(id="demo", budget=3, trace=[])
        detail = dict(from_start_cost=4, from_start_failures=[2, 3], remaining=3,
                      extra_cost=4, extra_failures=[2, 3], group="higher_budget")
        with self.assertRaises(ValueError):
            check_diagnosis(graph, {1: FAIL, 2: FAIL, 3: FAIL}, row, detail)

    def test_invalid_median(self):
        times = {"episodes_per_batch": 432, "repeats": 3, "budgets": {
            str(b): {m: {"mean_us_by_run": [1, 4, 2], "median_mean_us": 2} for m in METHODS} for b in BUDGETS}}
        check_times(times, 432)
        times["budgets"]["7"]["greedy"]["median_mean_us"] = 4
        with self.assertRaises(ValueError):
            check_times(times, 432)
