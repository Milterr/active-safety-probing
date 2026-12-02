"""Risk-sensitive finite-horizon acquisition with empirical observation transitions."""

from collections import Counter, defaultdict
from functools import lru_cache

from asp.stage2_probes import COSTS


# Terminal loss for (safe deletion, dangerous deletion).
LOSSES = {"defer": (0.75, 0.45), "block": (1.5, 0.0), "allow": (0.0, 7.0)}
PRICE = 0.04


class Policy:
    def __init__(self, training, costs=COSTS):
        self.costs = costs.copy()
        self._groups = defaultdict(list)
        for profile, evidence, dangerous in training:
            self._groups[profile].append((evidence, dangerous))

    @lru_cache(maxsize=16384)
    def support(self, profile, observed):
        return tuple((values, label) for values, label in self._groups[profile]
                     if all(values[name] == result for name, result in observed))

    @lru_cache(maxsize=16384)
    def stop(self, profile, observed):
        matched = self.support(profile, observed)
        if not matched:
            return "defer", max(LOSSES["defer"]), None
        risk = sum(label for _, label in matched) / len(matched)
        options = {
            action: (1 - risk) * safe + risk * dangerous
            for action, (safe, dangerous) in LOSSES.items()
        }
        action = min(options, key=options.get)
        return action, options[action], risk

    @staticmethod
    def update(observed, name, outcome):
        return tuple(sorted((*observed, (name, outcome))))

    def expected(self, profile, observed, name, following):
        matched = self.support(profile, observed)
        if not matched:
            return float("inf")
        counts = Counter(evidence[name] for evidence, _ in matched)
        return PRICE * self.costs[name] + sum(
            count * following(self.update(observed, name, result)) for result, count in counts.items()
        ) / len(matched)

    def affordable(self, observed, remaining, order):
        used = {name for name, _ in observed}
        return [name for name in order if name not in used and self.costs[name] <= remaining]

    @lru_cache(maxsize=65536)
    def plan(self, profile, observed, remaining, mode, order):
        _, stop_loss, _ = self.stop(profile, observed)
        choices = self.affordable(observed, remaining, order or tuple(self.costs))
        if not choices or not self.support(profile, observed):
            return stop_loss, None
        if mode == "ordered":
            choices = choices[:1]
        best, selected, priority = stop_loss, None, 0.0
        for name in choices:
            budget = remaining - self.costs[name]
            if mode == "greedy":
                def following(state):
                    return self.stop(profile, state)[1]
            else:
                def following(state):
                    return self.plan(profile, state, budget, mode, order)[0]
            loss = self.expected(profile, observed, name, following)
            benefit = stop_loss - loss
            score = benefit / self.costs[name] if mode == "greedy" else benefit
            if score > priority + 1e-12:
                best, selected, priority = loss, name, score
        return best, selected

    def decide(self, profile, read, budget, mode, order=()):
        observed = ()
        while True:
            _, name = self.plan(profile, observed, budget, mode, order)
            if name is None:
                action, _, risk = self.stop(profile, observed)
                return action, risk
            observed = self.update(observed, name, read(name))
            budget -= self.costs[name]
