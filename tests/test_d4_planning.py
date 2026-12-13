"""Independent checks of the policy, including discarded and informative queries."""

import itertools
import unittest
from functools import cache

from asp.d4 import D4, PairModel, cuts, play
from asp.d4_controls import policies
from asp.stage3_data import FAIL, PASS, UNKNOWN, Manifest
from asp.stage3_policy import OUTCOMES
from asp.stage3_proof import initial_evidence, nodes, witnesses
from asp.stage3_transfer import conduct
from asp.stage4_cases import possible_job
from asp.stage4_followup import continue_defer


def brute_force(graph, rho, probs, budget):
    # Enumerate hidden worlds for two independent *pairs*. Unlike D4, do not
    # compute hitting sets, update a posterior analytically or prune candidates.
    worlds = {}
    for replies in itertools.product(OUTCOMES, repeat=4):
        weight = 1.
        for a, b in (replies[:2], replies[2:]):
            weight *= probs[a-1] * (rho * (a == b) + (1 - rho) * probs[b-1])
        worlds[replies] = weight

    @cache
    def solve(state, left):
        if possible_job(graph, {i+1 for i, y in enumerate(state) if y != PASS}):
            return 1., 0., 0.
        if not possible_job(graph, {i+1 for i, y in enumerate(state) if y == FAIL}):
            return 0., 1., 0.
        compatible = {w: mass for w, mass in worlds.items() if all(not y or w[i] == y for i, y in enumerate(state))}
        total = sum(compatible.values())
        options = [(0., 0., 0.)]
        for i in range(4):
            price = graph.costs[i+1]
            if state[i] or price > left:
                continue
            p = q = 0.
            cost = price
            for reply in OUTCOMES:
                probability = sum(m for w, m in compatible.items() if w[i] == reply) / total
                a, b, paid = solve(state[:i] + (reply,) + state[i+1:], left - price)
                p += probability * a
                q += probability * b
                cost += probability * paid
            options.append((p, q, cost))
        return max(options, key=lambda x: (round(sum(x[:2]), 11), round(x[0], 11), -round(x[2], 11)))

    return solve((0, 0, 0, 0), budget)


class Planning(unittest.TestCase):
    graph = Manifest(((), (), (), (), (), ((0, 1, 3), (0, 2, 4))),
                     (0, 1, 2, 1, 1, 0), ("target", "x", "x", "x", "x", "job"))
    probs = (.54, .31, .15)
    pairs = ((1, 2), (3, 4))

    def test_exact_value_against_all_worlds_and_all_affordable_actions(self):
        for rho in (0., .3, .7, .96):
            model = PairModel(self.graph, {"x": self.probs}, self.pairs, rho)
            solver = D4(model)
            for budget in range(6):
                estimate = solver.value(initial_evidence(self.graph), budget, None)
                expected = brute_force(self.graph, rho, self.probs, budget)
                for x, y in zip(estimate[:3], expected, strict=True):
                    self.assertAlmostEqual(x, y, places=10)

    def test_cuts_use_all_paths_including_unaffordable_ones(self):
        paths = [m for m in witnesses(self.graph) if not m & 1]
        self.assertEqual({tuple(nodes(m)) for m in cuts(paths)}, {(1, 3), (2, 4)})
        planner = D4(PairModel(self.graph, {"x": self.probs}))
        row = play(planner, lambda _: FAIL, 2)
        self.assertEqual((row["action"], row["cost"]), ("block", 2))

    def test_even_perfect_correlation_cannot_replace_a_receipt(self):
        graph = Manifest(((), (), (), ((0, 1), (0, 2))), (0, 1, 1, 0), ("t", "x", "x", "r"))
        planner = D4(PairModel(graph, {"x": self.probs}, ((1, 2),), 1.))
        outcome = play(planner, lambda _: PASS, 1)
        self.assertEqual(outcome["action"], "defer")
        self.assertEqual(len(play(planner, lambda _: PASS, 2)["trace"]), 2)
        self.assertEqual(play(planner, lambda _: UNKNOWN, 2)["action"], "defer")

    def test_original_d3_and_continuation_replayed(self):
        rates = {"x": self.probs}
        arms = policies(self.graph, self.pairs, .7, rates, "parent_first")
        for world in itertools.product(OUTCOMES, repeat=4):
            def read(i):
                return world[i-1]
            base = conduct(self.graph, read, 4, "adaptive", rates)
            observed = play(arms["D3"], read, 4)
            self.assertEqual(observed, {key: base[key] for key in observed})
            extended = play(arms["D3+"], read, 4)
            if base["action"] == "defer":
                expected = continue_defer(self.graph, rates, read, base["trace"], 4, early_stop=True)
            else:
                expected = observed
            self.assertEqual(extended, expected)

    def test_invalid_pair(self):
        with self.assertRaises(ValueError):
            PairModel(self.graph, {}, ((1, 2), (2, 3)), .6)
