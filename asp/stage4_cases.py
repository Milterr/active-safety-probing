"""Check negative certificates by direct optimistic evaluation of the DAG.

This independent small-graph oracle does not compile or inspect proof masks.
Only the offline evaluator and tests use it.
"""

from itertools import combinations

from asp.stage3_data import FAIL


def possible_job(manifest, failed):
    """Treat every node except the target and proved failures as working."""
    works = [False]
    for node, groups in enumerate(manifest.requirements[1:], 1):
        works.append(node not in failed and all(any(works[n] for n in group) for group in groups))
    return works[-1]


def optimum(manifest, answers, paid):
    """Return all cheapest continuations by exhausting obtainable failures."""
    failed = {i for i in paid if answers[i] == FAIL}
    unread = sorted(i for i, status in answers.items() if status == FAIL and i not in paid)
    options = []
    for size in range(len(unread) + 1):
        for chosen in combinations(unread, size):
            if not possible_job(manifest, failed.union(chosen)):
                options.append((sum(manifest.costs[i] for i in chosen), chosen))
    return min(options, default=(None, ()))


def check_diagnosis(manifest, answers, row, detail):
    paid = dict(row["trace"])
    remaining = row["budget"] - sum(manifest.costs[i] for i in paid)
    full, start = optimum(manifest, answers, {})
    extra, more = optimum(manifest, answers, paid)
    if full is None:
        category = "unavailable"
    elif full > row["budget"]:
        category = "higher_budget"
    elif extra > remaining:
        category = "reorder"
    else:
        category = "remaining"
    expected = (full, start, extra, more, remaining, category)
    actual = (detail["from_start_cost"], tuple(detail["from_start_failures"]), detail["extra_cost"],
              tuple(detail["extra_failures"]), detail["remaining"], detail["group"])
    if actual != expected:
        raise ValueError(f"Optimistic graph check failed for {row['id']}: {actual} vs {expected}")
