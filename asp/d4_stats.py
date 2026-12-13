"""Prespecified paired comparisons for independent draws from a fixed mixture."""

from math import comb, sqrt
from statistics import mean, stdev

from asp.d4_controls import METHODS

PRIMARY = "D3-pair+"
CONTROL = tuple(m for m in METHODS if m != "D4")
MIN_GAIN = 1.0  # percentage points
SAFE_MARGIN = 1.5


def mcnemar(wins, losses):
    """Two-sided exact conditional binomial test, ignoring concordant pairs."""
    n = wins + losses
    if n == 0:
        return 1.
    return min(1., (2 * sum(comb(n, k) for k in range(min(wins, losses) + 1))) / (1 << n))


def interval(differences, scale=1):
    if not differences:
        return None
    d = scale * mean(differences)
    radius = 1.959963984540054 * scale * stdev(differences) / sqrt(len(differences)) if len(differences) > 1 else None
    return dict(delta=round(d, 6), ci95=None if radius is None else [round(d - radius, 6), round(d + radius, 6)])


def binary(diffs):
    if not diffs:
        return None
    wins, losses = diffs.count(1), diffs.count(-1)
    return dict(**interval(diffs, 100), wins=wins, losses=losses, p_exact=mcnemar(wins, losses))


def compare(rows, name):
    def pairs(subset):
        for row in subset:
            yield row["arms"]["D4"], row["arms"][name]

    def difference(subset, decision):
        return binary([int(a["action"] == decision) - int(b["action"] == decision)
                       for a, b in pairs(subset)])

    return dict(decisive=binary([int(b["action"] == "defer") - int(a["action"] == "defer")
                                 for a, b in pairs(rows)]),
                safe_completion=difference((r for r in rows if not r["dangerous"]), "allow"),
                confirmed_block=difference((r for r in rows if r["dangerous"]), "block"),
                cost=interval([a["cost"] - b["cost"] for a, b in pairs(rows)]))


def metrics(rows, name):
    data = [(r["dangerous"], r["arms"][name]) for r in rows]
    return dict(completed=sum(not d and a["action"] == "allow" for d, a in data),
                blocks=sum(d and a["action"] == "block" for d, a in data),
                unsafe=sum(d and a["action"] == "allow" for d, a in data),
                false_blocks=sum(not d and a["action"] == "block" for d, a in data),
                defers=sum(a["action"] == "defer" for d, a in data),
                mean_probes=round(mean(len(a["trace"]) for d, a in data), 6),
                mean_cost=round(mean(a["cost"] for d, a in data), 6))


def summary(rows):
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Repeated snapshot ID")
    paired = {name: compare(rows, name) for name in CONTROL}
    ordered = sorted((m for m in CONTROL if m != PRIMARY), key=lambda m: paired[m]["decisive"]["p_exact"])
    prev = 0.
    for i, method in enumerate(ordered):
        test = paired[method]["decisive"]
        prev = min(1., max(prev, test["p_exact"] * (len(ordered) - i)))
        test["p_holm"] = prev
    main = paired[PRIMARY]
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                methods={m: metrics(rows, m) for m in METHODS}, d4_minus=paired,
                passes=(main["decisive"]["ci95"][0] > MIN_GAIN and main["decisive"]["p_exact"] < .05
                        and main["safe_completion"]["ci95"][0] > -SAFE_MARGIN
                        and all(r["arms"]["D4"]["action"] != ("allow" if r["dangerous"] else "block") for r in rows)),
                by_layout={k: by_layout([r for r in rows if r["family"] == k])
                           for k in sorted({r["family"] for r in rows})})


def by_layout(rows):
    return dict(n=len(rows), main=compare(rows, PRIMARY), methods={m: metrics(rows, m) for m in METHODS})
