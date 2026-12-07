"""Transfer baselines and an offline feasibility ceiling under the shared gate."""

import itertools
from statistics import mean

from asp.stage3_data import PASS
from asp.stage3_proof import initial_evidence, nodes, verdict, witnesses


# Weights on cost, estimated failure, graph participation, and position.
PRIORITIES = {
    "cheapest": (-1, 0, 0, 0),
    "costliest": (1, 0, 0, 0),
    "parent_first": (0, 0, 0, 1),
    "leaf_first": (0, 0, 0, -1),
    "screen_failure": (0, 1, 0, 0),
    "trusted_first": (0, -1, 0, 0),
    "shared_first": (0, 0, 1, 0),
    "cheap_shared": (-1, 0, 1, 0),
    "screen_shared": (0, 1, 1, 0),
    "cheap_trusted_shared": (-1, -1, 1, 0),
    "parent_shared": (0, 0, 1, 1),
}


def remaining_witnesses(manifest):
    return tuple(mask for mask in witnesses(manifest) if not mask & 1)


def overlap(manifest):
    proofs = remaining_witnesses(manifest)
    sharing = [(a & b).bit_count() / (a | b).bit_count()
               for a, b in itertools.combinations(proofs, 2)]
    return mean(sharing) if sharing else 0.0


def fixed_order(manifest, probabilities, priority):
    price_w, failure_w, shared_w, position_w = PRIORITIES[priority]
    masks = remaining_witnesses(manifest)
    costs = manifest.costs
    member_count = max(1, len(masks))

    def score(node):
        success = probabilities.get(manifest.kinds[node], (1 / 3, 1 / 3, 1 / 3))[0]
        share = sum(bool(mask & (1 << node)) for mask in masks) / member_count
        return (price_w * costs[node] / max(costs) + failure_w * (1 - success) +
                shared_w * share + position_w * node / (len(costs) - 2))

    return tuple(sorted(range(1, len(costs) - 1), key=lambda node: (-score(node), node)))


def ceiling_witness(manifest, receipts):
    """Return the cheapest attainable certificate, using an offline complete transcript."""
    paid_passes = {node for node, result in receipts.items() if result == PASS}
    affordable = [
        tuple(nodes(candidate)) for candidate in remaining_witnesses(manifest)
        if all(node in paid_passes for node in nodes(candidate))
    ]
    if not affordable:
        return None, ()
    proof = min(affordable, key=lambda selection: (sum(manifest.costs[node] for node in selection), selection))
    # Replay only the chosen passes through precisely the same gate as online policies.
    evidence = list(initial_evidence(manifest))
    for node in proof:
        evidence[node] = PASS
    action, _ = verdict(witnesses(manifest), evidence)
    if action != "allow":
        raise RuntimeError("The offline witness did not pass the common gate")
    return sum(manifest.costs[node] for node in proof), proof
