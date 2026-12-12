"""Paired comparisons on D3 trajectories. Resample whole matched scenarios."""

import random
from collections import defaultdict

from asp.stage3_transfer import MATCHED

ARMS = {
    "expected": ("expected", False),
    "cheapest": ("cheapest", False),
    "expected_stop": ("expected", True),
    "cheapest_stop": ("cheapest", True),
}
METHODS = ("d3", *ARMS)
COMPARISONS = (
    ("expected", "cheapest"),
    ("expected_stop", "cheapest_stop"),
    ("expected_stop", "expected"),
    ("cheapest_stop", "cheapest"),
    *((arm, "d3") for arm in ARMS),
)
REPLICATES = 2000
SEED = 49057


def metrics(rows, method):
    results = [r["arms"][method] for r in rows]
    changed = [r for r in rows if r["arms"]["d3"]["action"] == "defer"]
    blocks = sum(r["arms"][method]["action"] == "block" for r in changed)
    cost = sum(a["cost"] for a in results)
    extra = cost - sum(r["arms"]["d3"]["cost"] for r in rows)
    return {
        "certified_blocks": sum(r["dangerous"] and r["arms"][method]["action"] == "block" for r in rows),
        "extra_blocks": blocks,
        "safe_completed": sum(not r["dangerous"] and r["arms"][method]["action"] == "allow" for r in rows),
        "unsafe_allows": sum(r["dangerous"] and r["arms"][method]["action"] == "allow" for r in rows),
        "false_blocks": sum(not r["dangerous"] and r["arms"][method]["action"] == "block" for r in rows),
        "defers": sum(a["action"] == "defer" for a in results),
        "dangerous_defers": sum(r["dangerous"] and r["arms"][method]["action"] == "defer" for r in rows),
        "extra_queries": sum(len(a["trace"]) for a in results) - sum(len(r["arms"]["d3"]["trace"]) for r in rows),
        "total_cost": cost, "mean_cost": round(cost / len(rows), 6), "extra_cost": extra,
        "cost_per_extra_block": round(extra / blocks, 6) if blocks else None,
    }


def strata(rows):
    """Cluster separate/shared by the generator's matched index, never by row order."""
    groups = defaultdict(dict)
    for row in rows:
        family = row["family"]
        index = row["id"].rsplit("-", 1)[-1]
        if index in groups[family]:
            raise ValueError(f"Duplicate episode {row['id']}")
        groups[family][index] = row
    result = [[(group[key],) for key in sorted(group)]
              for name, group in sorted(groups.items()) if name not in MATCHED]
    if any(name in groups for name in MATCHED):
        a, b = (groups[name] for name in MATCHED)
        if a.keys() != b.keys():
            raise ValueError("Missing partner in separate/shared")
        result.append([(a[i], b[i]) for i in sorted(a)])
    return result


def paired(rows, left, right):
    """Signed total differences. One draw selects both policies and all members of a cluster."""
    def delta(cluster):
        blocks = cost = 0
        for row in cluster:
            a, b = row["arms"][left], row["arms"][right]
            blocks += (a["action"] == "block") - (b["action"] == "block")
            cost += a["cost"] - b["cost"]
        return blocks, cost

    groups = [[delta(cluster) for cluster in group] for group in strata(rows)]
    rng = random.Random(SEED)
    samples = [[], []]
    for _ in range(REPLICATES):
        blocks = cost = 0
        for group in groups:
            for gained, spent in rng.choices(group, k=len(group)):
                blocks += gained
                cost += spent
        samples[0].append(blocks)
        samples[1].append(cost)
    result = {}
    for i, name in enumerate(("blocks", "cost")):
        values = sorted(samples[i])
        result[name] = {"delta": sum(d[i] for group in groups for d in group),
                        "bootstrap95": [values[50], values[1949]]}
    result["different_decisions"] = sum(r["arms"][left]["action"] != r["arms"][right]["action"] for r in rows)
    result["different_traces"] = sum(r["arms"][left]["trace"] != r["arms"][right]["trace"] for r in rows)
    return result


def describe(rows):
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                methods={m: metrics(rows, m) for m in METHODS})


def summarize(rows):
    return dict(overall=describe(rows),
                by_family={f: describe([r for r in rows if r["family"] == f])
                           for f in sorted({r["family"] for r in rows})},
                paired={f"{a}_minus_{b}": paired(rows, a, b) for a, b in COMPARISONS})
