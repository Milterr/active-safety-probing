import itertools
import math
import unittest

from asp.block_timing import time_bounds
from asp.stage3_data import FAIL, PASS, ROOT, UNKNOWN, UNREAD, Manifest
from asp.stage3_demo import demo_cases
from asp.stage3_policy import updated
from asp.stage3_proof import initial_evidence, verdict, witnesses
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import transfer_cases
from asp.stage4_cases import optimum
from asp.stage4_followup import choose_failure_probe, continue_defer, minimum_block_cost
from asp.stage4_followup_data import NEW_GRAPHS, new_cases


def brute_force(graph, state):
    """Try every subset of unread nodes as failures, independently of the recurrence."""
    choices = [i for i, value in enumerate(state) if value == UNREAD]
    best = math.inf
    for size in range(len(choices) + 1):
        for selected in itertools.combinations(choices, size):
            trial = list(state)
            for i in selected:
                trial[i] = FAIL
            if verdict(witnesses(graph), trial)[0] == "block":
                best = min(best, sum(graph.costs[i] for i in selected))
    return best


class BlockCostTests(unittest.TestCase):
    def setUp(self):
        self.shared = next(demo_cases()).manifest
        self.separate = Manifest(((), (), (), ((0, 1, 2),)), (0, 2, 3, 0),
                                 ("target", "stable", "standard", "root"))

    def test_exact_budget_permits_both_queries_and_one_unit_short_stops(self):
        for strategy in ("expected", "cheapest"):
            result = continue_defer(self.separate, {}, lambda _: FAIL, [], 5,
                                    strategy=strategy, early_stop=True)
            self.assertEqual((result["action"], result["cost"]), ("block", 5))
            result = continue_defer(self.separate, {}, self.fail, [], 4,
                                    strategy=strategy, early_stop=True)
            self.assertEqual((result["action"], result["cost"]), ("defer", 0))

    def test_one_shared_failure_is_charged_once(self):
        state = initial_evidence(self.shared)
        self.assertEqual(minimum_block_cost(self.shared, state), 1)
        self.assertEqual(minimum_block_cost(self.shared, updated(state, 1, FAIL)), 0)
        result = continue_defer(self.shared, {}, lambda _: FAIL, [], 1, early_stop=True)
        self.assertEqual((result["trace"], result["action"]), ([(1, FAIL)], "block"))

    def test_unknown_does_not_close_a_path_or_permit_a_retry(self):
        state = updated(initial_evidence(self.shared), 1, UNKNOWN)
        self.assertEqual(minimum_block_cost(self.shared, state), 4)  # need both replicas
        self.assertEqual(minimum_block_cost(self.shared, updated(state, 2, PASS)), math.inf)
        self.assertEqual(minimum_block_cost(self.shared, updated(state, 2, FAIL)), 2)
        result = continue_defer(self.shared, {}, self.fail, [(1, UNKNOWN)], 4, early_stop=True)
        self.assertEqual((result["action"], result["cost"]), ("defer", 1))

    def test_bound_is_recomputed_after_payment(self):
        seen = []
        result = continue_defer(self.shared, {}, lambda _: PASS, [], 4, early_stop=True,
                                on_bound=lambda _, b, m: seen.append((b, m)))
        self.assertEqual(seen, [(4, 1), (3, 4)])
        self.assertEqual(result["trace"], [(1, PASS)])
        # A replica could still pass and certify allow. The bound only concerns block.
        original = continue_defer(self.shared, {}, lambda _: PASS, [], 4)
        self.assertEqual((result["action"], original["action"]), ("defer", "allow"))

    def test_cheapest_uses_cost_then_node_id_and_no_rates(self):
        rates = {"stable": (0.98, 0.01, 0.01), "standard": (0.2, 0.7, 0.1)}
        state = initial_evidence(self.shared)
        self.assertEqual(choose_failure_probe(self.shared, rates, state, 3), 2)
        self.assertEqual(choose_failure_probe(self.shared, None, state, 3, "cheapest"), 1)
        self.assertEqual(choose_failure_probe(self.shared, None, updated(state, 1, PASS), 4, "cheapest"), 2)

    def test_exact_price_matches_exhaustive_search_with_partial_observations(self):
        for spec in NEW_GRAPHS.values():
            graph = Manifest(*spec)
            for values in itertools.product((UNREAD, PASS, FAIL, UNKNOWN), repeat=len(graph.costs) - 2):
                state = (FAIL, *values, PASS)
                self.assertEqual(minimum_block_cost(graph, state), brute_force(graph, state), state)

    def test_timer_checks_visits_and_handles_no_calls(self):
        state = initial_evidence(self.shared)
        result = time_bounds([(self.shared, state, 1)] * 5, 3)
        self.assertEqual(result["calls"], 5)
        self.assertEqual(result["median_us_per_call"], round(sorted(result["batch_ns"])[1] / 5000, 3))
        self.assertIsNone(time_bounds([], 3)["median_us_per_call"])
        with self.assertRaises(ValueError):
            time_bounds([(self.shared, state, 2)], 3)

    def test_all_recorded_prices_against_direct_graph_evaluation(self):
        # Ignore hidden answers. Give every unread node its best hypothetical answer for block.
        counts = {}
        for group, cases in (("exploratory", transfer_cases("test")), ("new", new_cases())):
            rows = read_lines(ROOT / f"results/block-study/{group}.jsonl")
            for case, row in zip(cases, rows, strict=True):
                graph, arms = case.manifest, row["arms"]
                self.assertEqual(case.id, row["id"])
                base = arms["d3"]
                for name, checks in row["bounds"].items():
                    trace = arms[name]["trace"]
                    self.assertEqual(base["action"], "defer")
                    extra = len(trace) - len(base["trace"])
                    self.assertIn(len(checks), (extra, extra + 1))
                    for step, check in enumerate(checks):
                        paid = dict(trace[:len(base["trace"]) + step])
                        remaining = 7 - sum(graph.costs[i] for i in paid)
                        hypothetical = {i: paid.get(i, FAIL) for i in range(1, len(graph.costs) - 1)}
                        price, _ = optimum(graph, hypothetical, paid)
                        self.assertEqual(check, {"minimum": price, "remaining": remaining})
                        self.assertEqual(step == extra, price is None or price > remaining)
                        counts[group] = counts.get(group, 0) + 1
        self.assertEqual(counts, {"exploratory": 953, "new": 353})
