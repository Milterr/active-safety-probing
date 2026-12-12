"""Spend part of D3's unused budget seeking a certified block."""

from math import inf

from asp.stage3_data import FAIL, UNREAD
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import evidence_masks, initial_evidence, nodes, verdict, witnesses


def minimum_block_cost(manifest, state):
    """Exact optimistic price of a block. Only UNREAD nodes can yield new failures."""
    _, failed, _ = evidence_masks(state)
    unread = sum(1 << i for i, status in enumerate(state) if status == UNREAD)
    paths = tuple(proof & unread for proof in witnesses(manifest) if not proof & failed)
    if 0 in paths:
        return inf
    memo = {(): 0}

    def cover(live):
        if live not in memo:
            # Every solution must include at least one node of this path.
            shortest = min(live, key=int.bit_count)
            memo[live] = min(
                manifest.costs[i] + cover(tuple(p for p in live if not p & (1 << i)))
                for i in nodes(shortest)
            )
        return memo[live]

    return cover(paths)


def choose_failure_probe(manifest, rates, state, remaining, strategy="expected"):
    """Both selectors use the same admissible probes and per-path check."""
    if strategy not in ("expected", "cheapest"):
        raise ValueError(f"Unknown continuation: {strategy}")
    _, failed, _ = evidence_masks(state)
    coverage = {}
    for proof in witnesses(manifest):
        if proof & failed:
            continue
        candidates = [i for i in nodes(proof) if state[i] == UNREAD and manifest.costs[i] <= remaining]
        if not candidates:
            # One live witness cannot be refuted even with the best possible replies.
            return None
        for i in candidates:
            coverage[i] = coverage.get(i, 0) + 1

    if strategy == "cheapest":
        return min(coverage, key=lambda i: (manifest.costs[i], i), default=None)

    def rank(i):
        p_fail = rates.get(manifest.kinds[i], (1 / 3,) * 3)[OUTCOMES.index(FAIL)]
        return -coverage[i] * p_fail / manifest.costs[i], manifest.costs[i], i

    return min(coverage, key=rank, default=None)


def continue_defer(manifest, rates, read, paid_trace, budget, *,
                   strategy="expected", early_stop=False, on_bound=None):
    """Use the original session. No hidden file state or evaluator labels are inputs."""
    state = initial_evidence(manifest)
    remaining = budget
    for i, value in paid_trace:
        if not 0 < i < len(state) - 1 or state[i] != UNREAD or value not in OUTCOMES:
            raise ValueError("Invalid paid observation")
        remaining -= manifest.costs[i]
        state = updated(state, i, value)
    proofs = witnesses(manifest)
    if remaining < 0 or verdict(proofs, state)[0] != "defer":
        raise ValueError("Expected a deferred decision within budget")
    extra = []
    while True:
        action, witness = verdict(proofs, state)
        if action != "defer" or remaining == 0:
            break
        if early_stop:
            minimum = minimum_block_cost(manifest, state)
            if on_bound is not None:
                on_bound(state, remaining, minimum)
            if minimum > remaining:
                break
        i = choose_failure_probe(manifest, rates, state, remaining, strategy)
        if i is None:
            break
        value = read(i)
        if value not in OUTCOMES:
            raise ValueError("Invalid probe answer")
        remaining -= manifest.costs[i]
        extra.append((i, value))
        state = updated(state, i, value)
    return dict(action=action, witness=witness, cost=budget - remaining, trace=[*paid_trace, *extra])
