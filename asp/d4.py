"""D4: paired observations and exact planning for both kinds of certificate."""

from functools import cache, reduce
from operator import or_

from asp.stage3_data import FAIL, PASS, UNREAD
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import (evidence_masks, initial_evidence, minimal_masks, nodes,
                              verdict, witnesses)


def cuts(paths):
    """Minimal hitting sets of positive proofs, after discarding the target."""
    result = (0,)
    for path in paths:
        choices = tuple(1 << i for i in nodes(path))
        result = minimal_masks(mask | bit for mask in result
                               for bit in ((0,) if mask & path else choices))
    return result


class PairModel:
    """A pair shares an outcome with probability rho, otherwise draws independently."""

    def __init__(self, manifest, rates, pairs=(), rho=0.):
        if not 0 <= rho <= 1:
            raise ValueError("Invalid pair probability")
        self.rho = rho
        self.manifest = manifest
        self.rates = tuple(rates.get(k, (1 / 3,) * 3) for k in manifest.kinds)
        self.mate = {}
        for i, j in pairs:
            if (i == j or min(i, j) < 1 or max(i, j) >= len(self.rates) - 1
                    or manifest.kinds[i] != manifest.kinds[j] or i in self.mate or j in self.mate):
                raise ValueError("Pairs must be disjoint, same-type, queryable nodes")
            self.mate[i], self.mate[j] = j, i

    def probabilities(self, node, state):
        prior = self.rates[node]
        other = self.mate.get(node)
        if not self.rho or other is None or state[other] == UNREAD:
            return prior
        return tuple((1 - self.rho) * p + self.rho * (answer == state[other])
                     for answer, p in zip(OUTCOMES, prior, strict=True))

    def chance(self, mask, outcome, state):
        """Probability that every missing node in a given proof yields outcome."""
        probability = 1.
        for i in nodes(mask):
            probability *= self.probabilities(i, state)[OUTCOMES.index(outcome)]
            state = updated(state, i, outcome)
        return probability


class D4:
    """A planner for one public layout. The common gate still makes each decision.

    At full depth maximize P(allow or block), then P(allow), then minimize cost.
    depth=1 or 3 is a rolling-horizon control, not the default.
    """

    def __init__(self, model, *, depth=None, allow_first=False, information=True):
        if depth is not None and depth < 1:
            raise ValueError("Use a positive horizon or None")
        self.model = model
        self.graph = model.manifest
        self.depth = depth
        self.allow_first = allow_first
        self.information = information
        self.proofs = witnesses(self.graph)
        self.positive = tuple(w for w in self.proofs if not w & 1)
        self.negative = cuts(self.positive)
        self.price = cache(lambda mask: sum(self.graph.costs[i] for i in nodes(mask)))
        self.value = cache(self._value)

    def families(self, state, budget):
        passed, failed, unavailable = evidence_masks(state)

        def live(proofs, good, bad):
            return minimal_masks(m & ~good for m in proofs if not m & (bad | unavailable)
                                 and self.price(m & ~good) <= budget)

        return live(self.positive, passed, failed), live(self.negative, failed, passed)

    def _score(self, p, q, cost):
        first, second = (p, q) if self.allow_first else (p + q, p)
        return round(first, 12), round(second, 12), -round(cost, 12)

    def _value(self, state, budget, depth):
        """Return P(allow), P(block), expected additional cost and first probe."""
        action, _ = verdict(self.proofs, state)
        if action != "defer":
            return float(action == "allow"), float(action == "block"), 0., None
        positive, negative = self.families(state, budget)
        best = (0., 0., 0., None)
        score = (0., 0., 0.)
        if depth == 0:
            # Limited-horizon controls estimate a single remaining proof.
            for family, reply in ((positive, PASS), (negative, FAIL)):
                for mask in family:
                    chance = self.model.chance(mask, reply, state)
                    p, q = (chance, 0.) if reply == PASS else (0., chance)
                    estimate = self._score(p, q, self.price(mask))
                    if estimate > score:
                        best, score = (p, q, self.price(mask), None), estimate
            return best
        following = None if depth is None else depth - 1
        candidates = reduce(or_, positive + negative, 0)
        if self.information and self.model.rho:
            # A cheap sibling outside all viable proofs can still inform a choice.
            for node in nodes(candidates):
                other = self.model.mate.get(node)
                if other and state[other] == UNREAD and self.graph.costs[other] <= budget:
                    candidates |= 1 << other
        for node in nodes(candidates):
            p = q = 0.
            cost = self.graph.costs[node]
            left = budget - cost
            weights = self.model.probabilities(node, state)
            for reply, weight in zip(OUTCOMES, weights, strict=True):
                if not weight:
                    continue
                a, b, paid, _ = self.value(updated(state, node, reply), left, following)
                p += weight * a
                q += weight * b
                cost += weight * paid
            candidate = self._score(p, q, cost)
            if candidate > score:
                best, score = (p, q, cost, node), candidate
        return best

    def choose(self, state, remaining):
        return self.value(state, remaining, self.depth)[-1]


def play(policy, read, budget):
    """Online interface. Only the chosen probe may reveal its answer."""
    graph = policy.graph
    state = initial_evidence(graph)
    proofs = witnesses(graph)
    left = budget
    trace = []
    choose = policy.choose
    while True:
        action, proof = verdict(proofs, state)
        if action != "defer":
            break
        node = choose(state, left)
        if node is None and choose == policy.choose and hasattr(policy, "continuation"):
            choose = policy.continuation
            node = choose(state, left)
        if node is None:
            break
        if not 0 < node < len(state) - 1 or state[node] != UNREAD or graph.costs[node] > left:
            raise ValueError("Invalid, repeated or unaffordable probe")
        reply = read(node)
        if reply not in OUTCOMES:
            raise ValueError("Unknown observation code")
        left -= graph.costs[node]
        trace.append((node, reply))
        state = updated(state, node, reply)
    return dict(action=action, witness=proof, trace=trace, cost=budget - left)
