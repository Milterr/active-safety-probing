"""Spend part of D3's unused budget seeking a certified block."""

from asp.stage3_data import FAIL, UNREAD
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import evidence_masks, initial_evidence, nodes, verdict, witnesses


def choose_failure_probe(manifest, rates, state, remaining):
    """Rank by expected number of newly refuted witnesses per unit of cost."""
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

    def rank(i):
        p_fail = rates.get(manifest.kinds[i], (1 / 3,) * 3)[OUTCOMES.index(FAIL)]
        return -coverage[i] * p_fail / manifest.costs[i], manifest.costs[i], i

    return min(coverage, key=rank, default=None)


def continue_defer(manifest, rates, read, paid_trace, budget):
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
        if action != "defer":
            break
        i = choose_failure_probe(manifest, rates, state, remaining)
        if i is None:
            break
        value = read(i)
        remaining -= manifest.costs[i]
        extra.append((i, value))
        state = updated(state, i, value)
    return dict(action=action, witness=witness, cost=budget - remaining, trace=[*paid_trace, *extra])
