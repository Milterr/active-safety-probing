"""D4: solve the residual proof problem, forgetting observations that cannot matter."""

from functools import cache, reduce
from operator import or_

from asp.d4 import D4
from asp.stage3_data import FAIL, PASS, UNREAD
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import minimal_masks, nodes


class CompactD4(D4):
    """Same full-budget objective and certificate gate as D4, smaller search keys.

    A proof family is an antichain of missing file sets. () is impossible,
    (0,) is already complete. Replies can also influence a still-live mate.
    """

    def __init__(self, model):
        super().__init__(model)
        self.solve = cache(self._solve)
        self.shrink = cache(self._shrink)
        self.context = cache(self._context)
        self.empty = (UNREAD,) * len(self.graph.costs)

    def _shrink(self, paths, bit, matches, left):
        # If this file is required, a mismatching or unavailable reply kills
        # that proof. A matching reply discharges exactly this requirement.
        return minimal_masks(m & ~bit for m in paths if (matches or not m & bit)
                             and self.price(m & ~bit) <= left)

    def _context(self, positive, negative):
        live = reduce(or_, positive + negative, 0)
        peers = tuple(self.model.mate[i] for i in nodes(live)
                      if self.model.rho and i in self.model.mate)
        return live, peers

    def _visit(self, positive, negative, state, left):
        if positive == (0,):
            return 1., 0., 0., None
        if negative == (0,):
            return 0., 1., 0., None
        if not positive and not negative:
            return 0., 0., 0., None
        _, peers = self.context(positive, negative)
        # Keep every mate of every remaining node, even when the mate itself
        # appears in no surviving proof. This includes paid UNKNOWN replies.
        return self.solve(positive, negative, tuple(state[j] for j in peers), left)

    def _solve(self, positive, negative, replies, left):
        live, peers = self.context(positive, negative)
        state = list(self.empty)
        options = live
        for j, reply in zip(peers, replies, strict=True):
            state[j] = reply
            if reply == UNREAD and not live & (1 << j):
                # An informational probe can only help if its mate can still
                # contribute to some affordable proof *after* this payment.
                bit = 1 << self.model.mate[j]
                after = left - self.graph.costs[j]
                if any(m & bit and self.price(m) <= after for m in positive + negative):
                    options |= 1 << j
        state = tuple(state)
        best = (0., 0., 0., None)
        score = (0., 0., 0.)
        for i in nodes(options):
            a = b = 0.
            cost = self.graph.costs[i]
            rest = left - cost
            weights = self.model.probabilities(i, state)
            for y, w in zip(OUTCOMES, weights, strict=True):
                if not w:
                    continue
                pos = self.shrink(positive, 1 << i, y == PASS, rest)
                neg = self.shrink(negative, 1 << i, y == FAIL, rest)
                p, q, paid, _ = self._visit(pos, neg, updated(state, i, y), rest)
                a += w * p
                b += w * q
                cost += w * paid
            candidate = self._score(a, b, cost)
            if candidate > score:
                score, best = candidate, (a, b, cost, i)
        return best

    def predict(self, state, remaining):
        positive, negative = self.families(state, remaining)
        return self._visit(positive, negative, state, remaining)

    def choose(self, state, remaining):
        return self.predict(state, remaining)[-1]
