"""A shared decision gate over certified dependency witnesses."""

from functools import lru_cache

from asp.stage3_data import FAIL, PASS, UNKNOWN, UNREAD


def nodes(mask):
    while mask:
        bit = mask & -mask
        yield bit.bit_length() - 1
        mask ^= bit


def minimal_masks(masks):
    kept = []
    for candidate in sorted(set(masks), key=lambda mask: (mask.bit_count(), mask)):
        if not any(candidate & smaller == smaller for smaller in kept):
            kept.append(candidate)
    return tuple(kept)


@lru_cache(maxsize=256)
def witnesses(manifest):
    """Compile the minimal conjunctions of files witnessing the job after deletion."""
    completed = [(1,)]
    for node, groups in enumerate(manifest.requirements[1:], start=1):
        prefix = (0 if node == len(manifest.requirements) - 1 else 1 << node,)
        for disjunction in groups:
            prefix = minimal_masks(
                left | right for left in prefix for child in disjunction for right in completed[child]
            )
        completed.append(prefix)
    return completed[-1]


def initial_evidence(manifest):
    return (FAIL,) + (UNREAD,) * (len(manifest.costs) - 2) + (PASS,)


def evidence_masks(evidence):
    passed = failed = unavailable = 0
    for node, observation in enumerate(evidence):
        if observation == PASS:
            passed |= 1 << node
        elif observation == FAIL:
            failed |= 1 << node
        elif observation == UNKNOWN:
            unavailable |= 1 << node
    return passed, failed, unavailable


def verdict(proofs, evidence):
    passed, failed, _ = evidence_masks(evidence)
    for proof in proofs:
        if proof & ~passed == 0:
            return "allow", tuple(nodes(proof))
    if all(proof & failed for proof in proofs):
        return "block", ()
    return "defer", ()


def viable(proofs, evidence, budget, costs):
    passed, failed, unavailable = evidence_masks(evidence)
    remaining = set()
    for proof in proofs:
        missing = proof & ~passed
        if missing and not proof & (failed | unavailable):
            total = sum(costs[node] for node in nodes(missing))
            if total <= budget:
                remaining.add((missing, total))
    return tuple(sorted(remaining))
