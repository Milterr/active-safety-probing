"""Frozen D3 and fair controls with and without updated pair probabilities."""

from dataclasses import replace
from functools import cache

from asp.d4 import D4, PairModel
from asp.stage3_data import PASS
from asp.stage3_policy import DEFAULT_BLOCK, DEFAULT_PRICE, OUTCOMES, Selector, updated
from asp.stage3_proof import nodes, verdict
from asp.stage3_transfer_policy import fixed_order
from asp.stage4_followup import choose_failure_probe, minimum_block_cost


class Control:
    def __init__(self, model, prior, name, priority):
        self.model = model
        self.graph = model.manifest
        self.prior = prior
        self.name = name
        self.base = Selector(self.graph, prior)
        self.order = fixed_order(self.graph, prior, priority) if name == "fixed+" else ()
        self.search = cache(self._search)
        self.choose = cache(self._choose)

    def _search(self, state, left, depth):
        """Same price, utility and cutoff as D3, with conditional forecasts."""
        action, _ = verdict(self.base.proofs, state)
        if action != "defer":
            return (1. if action == "allow" else DEFAULT_BLOCK), None
        feasible = self.base.calls(state, left)
        if depth == 0:
            return max([0.] + [self.model.chance(m, PASS, state) - DEFAULT_PRICE * c
                               for m, c in feasible]), None
        best = (0., None)
        for i in sorted({i for m, _ in feasible for i in nodes(m)}):
            price = self.graph.costs[i]
            value = -DEFAULT_PRICE * price + sum(
                p * self.search(updated(state, i, y), left - price, depth - 1)[0]
                for y, p in zip(OUTCOMES, self.model.probabilities(i, state), strict=True))
            if value > best[0] + 1e-12:
                best = value, i
        return best

    def _choose(self, state, remaining):
        if self.name == "D3-pair+":
            node = self.search(state, remaining, 3)[1]
        elif self.name == "greedy-pair+":
            node = self._greedy_pair(state, remaining)
        elif self.order:
            wanted = {i for m, _ in self.base.calls(state, remaining) for i in nodes(m)}
            node = next((i for i in self.order if i in wanted), None)
        else:
            method = {"D3": "adaptive", "D3+": "adaptive", "D3-cheap+": "adaptive",
                      "greedy+": "greedy", "traverse+": "traverse"}[self.name]
            node = self.base.choose(method, state, remaining)
        return node

    def continuation(self, state, remaining):
        if self.name == "D3":
            return None
        if minimum_block_cost(self.graph, state) > remaining:
            return None
        if self.name not in ("D3-pair+", "greedy-pair+"):
            return choose_failure_probe(self.graph, self.prior, state, remaining,
                                        "cheapest" if self.name == "D3-cheap+" else "expected")
        # Pass a separate lookup key for each node, so siblings of the same type
        # can receive distinct posterior probabilities.
        view = replace(self.graph, kinds=tuple(range(len(state))))
        posterior = {i: self.model.probabilities(i, state) for i in range(1, len(state) - 1)}
        return choose_failure_probe(view, posterior, state, remaining)

    def _greedy_pair(self, state, left):
        options = self.base.calls(state, left)
        if not options:
            return None
        score, _, mask = max((self.model.chance(m, PASS, state) - DEFAULT_PRICE * c, -c, -m)
                             for m, c in options)
        if score <= 0:
            return None
        return min(nodes(-mask), key=lambda i: (
            self.graph.costs[i] / max(1e-15, 1 - self.model.probabilities(i, state)[0]), i))


METHODS = ("D3", "D3+", "D3-cheap+", "D3-pair+", "greedy+", "greedy-pair+", "fixed+", "traverse+",
           "D4-iid", "D4-h1", "D4-h3", "D4-local", "D4-allow", "D4")


def policies(graph, pairs, rho, rates, priority):
    paired = PairModel(graph, rates, pairs, rho)
    result = {name: Control(paired, rates, name, priority) for name in METHODS if not name.startswith("D4")}
    result.update({"D4-iid": D4(PairModel(graph, rates)), "D4-h1": D4(paired, depth=1),
                   "D4-h3": D4(paired, depth=3), "D4-local": D4(paired, information=False),
                   "D4-allow": D4(paired, allow_first=True), "D4": D4(paired)})
    return result
