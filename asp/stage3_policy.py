"""Candidate-order policies. Terminal decisions are made by stage3_proof."""

import math
import operator
import random
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import starmap

from asp.stage3_data import FAIL, PASS, UNKNOWN
from asp.stage3_proof import nodes, verdict, viable, witnesses


OUTCOMES = (PASS, FAIL, UNKNOWN)
DEFAULT_DEPTH = 3
DEFAULT_PRICE = 0.035
DEFAULT_BLOCK = 0.15


def fit_probabilities(training):
    counts = defaultdict(Counter)
    for manifest, observed in training:
        for node, result in observed.items():
            counts[manifest.kinds[node]][result] += 1
    return {
        kind: tuple((counter[value] + 1) / (sum(counter.values()) + len(OUTCOMES)) for value in OUTCOMES)
        for kind, counter in counts.items()
    }


def updated(evidence, node, value):
    return evidence[:node] + (value,) + evidence[node + 1:]


class Selector:
    def __init__(self, manifest, probabilities, *, depth=DEFAULT_DEPTH, price=DEFAULT_PRICE,
                 block_value=DEFAULT_BLOCK, seed=0):
        self.manifest = manifest
        self.proofs = witnesses(manifest)
        self.depth = depth
        self.price = price
        self.block_value = block_value
        self.rng = random.Random(seed)
        self.rates = tuple(probabilities.get(kind, (1 / 3,) * 3) for kind in manifest.kinds)
        self.expanded = 0
        self.transitions = 0
        self._search = lru_cache(maxsize=None)(self._value)

    def calls(self, evidence, remaining):
        return viable(self.proofs, evidence, remaining, self.manifest.costs)

    def proof_value(self, missing, cost):
        probability = math.prod(self.rates[node][0] for node in nodes(missing))
        return probability - self.price * cost

    def _value(self, state, budget, depth):
        self.expanded += 1
        answer, _ = verdict(self.proofs, state)
        if answer == "allow":
            return 1.0, None
        if answer == "block":
            return self.block_value, None
        feasible = self.calls(state, budget)
        if depth == 0:
            return max(0.0, max(starmap(self.proof_value, feasible), default=0.0)), None
        candidates = sorted({node for missing, _ in feasible for node in nodes(missing)})
        result = (0.0, None)
        for node in candidates:
            cost = self.manifest.costs[node]
            self.transitions += len(OUTCOMES)
            utility = -self.price * cost + sum(
                probability * self._search(updated(state, node, response), budget - cost, depth - 1)[0]
                for response, probability in zip(OUTCOMES, self.rates[node])
            )
            if utility > result[0] + 1e-12:
                result = utility, node
        return result

    def choose(self, method, state, budget):
        if method == "adaptive":
            return self._search(state, budget, self.depth)[1]
        feasible = self.calls(state, budget)
        candidates = sorted({node for missing, _ in feasible for node in nodes(missing)})
        if not candidates:
            return None
        if method == "random":
            return self.rng.choice(candidates)
        if method == "fixed":
            return min(candidates, key=lambda node: (self.manifest.costs[node], node))
        if method == "traverse":
            missing, _ = min(feasible, key=operator.itemgetter(1, 0))
            return max(nodes(missing))
        if method == "greedy":
            missing, cost = max(feasible, key=lambda pair: (self.proof_value(*pair), -pair[1], -pair[0]))
            if self.proof_value(missing, cost) <= 0:
                return None
            return min(nodes(missing), key=lambda node: (
                self.manifest.costs[node] / (1.0 - self.rates[node][0]), node
            ))
        raise ValueError(f"Unknown strategy: {method}")
