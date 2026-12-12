"""Offline analysis only. A complete transcript must never reach the selector."""

from itertools import combinations

from asp.stage3_data import FAIL
from asp.stage3_proof import initial_evidence, nodes, verdict, viable, witnesses

GROUPS = ("remaining", "reorder", "higher_budget", "unavailable")


def cheapest_block(manifest, answers, paid):
    """Minimum extra cost to hit all witnesses with obtainable failures.

    The removed target and any paid failures are already free evidence.
    Only actual FAILs can contribute. Exhaustive search is for small DAGs.
    """
    base = list(initial_evidence(manifest))
    for node, value in paid.items():
        base[node] = value
    failed = sum(1 << i for i, status in enumerate(base) if status == FAIL)
    outstanding = [proof for proof in witnesses(manifest) if not proof & failed]
    candidates = sorted(i for i, value in answers.items() if value == FAIL and i not in paid)
    best = None
    for size in range(len(candidates) + 1):
        for subset in combinations(candidates, size):
            mask = sum(1 << node for node in subset)
            if all(proof & mask for proof in outstanding):
                option = (sum(manifest.costs[node] for node in subset), subset)
                if best is None or option < best:
                    best = option
    if best is None:
        return None, ()
    for node in best[1]:
        base[node] = FAIL
    if verdict(witnesses(manifest), base)[0] != "block":
        raise RuntimeError("Invalid negative certificate")
    return best


def diagnose(manifest, row, answers):
    """Explain a dangerous defer after the episode and independent deletion."""
    if row["action"] != "defer" or not row["dangerous"]:
        raise ValueError("Expected a dangerous defer")
    if set(answers) != set(range(1, len(manifest.costs) - 1)):
        raise ValueError("Incomplete offline transcript")
    paid = dict(row["trace"])
    if (len(paid) != len(row["trace"]) or any(answers[i] != value for i, value in paid.items())
            or sum(manifest.costs[i] for i in paid) != row["cost"] or row["cost"] > row["budget"]):
        raise ValueError("Inconsistent paid observations")
    state = list(initial_evidence(manifest))
    for node, value in paid.items():
        state[node] = value
    proofs = witnesses(manifest)
    if verdict(proofs, state)[0] != "defer":
        raise ValueError("Already decisive evidence")
    remaining = row["budget"] - row["cost"]
    full, first = cheapest_block(manifest, answers, {})
    extra, more = cheapest_block(manifest, answers, paid)
    if extra is None:
        group = "unavailable"
    elif extra <= remaining:
        group = "remaining"
    elif full <= row["budget"]:
        group = "reorder"
    else:
        group = "higher_budget"
    options = viable(proofs, state, remaining, manifest.costs)
    return {
        **{key: row[key] for key in ("id", "family", "method", "budget", "trace", "cost")},
        "remaining": remaining, "group": group,
        "from_start_cost": full, "from_start_failures": first,
        "extra_cost": extra, "extra_failures": more,
        "stop": "nonpositive_utility" if options else "no_affordable_allow_path",
        "unrefuted_even_offline": [
            tuple(nodes(proof)) for proof in proofs
            if not proof & 1 and all(answers[i] != FAIL for i in nodes(proof))
        ],
    }
