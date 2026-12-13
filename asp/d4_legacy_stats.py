"""Paired descriptive analyses respecting the shared file draws in historical designs."""

from collections import defaultdict
from math import sqrt
from statistics import mean

from asp.d4_legacy import VARIANTS
from asp.d4_stats import mcnemar, metrics
from asp.stage3 import BUDGETS, PRIMARY
from asp.stage3_transfer import fingerprint
from asp.stage3_transfer_policy import PRIORITIES

RIVALS = (
    "D3",
    "D3+",
    "D3-equal+",
    "D3-cheap+",
    "D4-h3",
    "fixed_dev",
    "traverse",
    "greedy",
    "one_step",
)


def cluster(r):
    ident, split = r["id"], r["split"]
    if split == "matched":
        return ident.rsplit("-", 1)[0]
    if split == "holdout" or (
        split == "transfer" and r["family"] in ("separate", "shared")
    ):
        return "paired-" + ident.rsplit("-", 1)[1]
    return ident


def contrast(rows, first, second):
    groups = defaultdict(list)
    for r in rows:
        a, b = r["arms"][first], r["arms"][second]
        delta = int(b["action"] == "defer") - int(a["action"] == "defer")
        groups[cluster(r)].append(
            (
                delta,
                a["cost"] - b["cost"],
                int(a["action"] == "allow") - int(b["action"] == "allow"),
            )
        )
    counts = [v[0] for group in groups.values() for v in group]
    wins, losses = counts.count(1), counts.count(-1)

    def estimate(index, scale):
        # Cluster sandwich for a mean over snapshots, with finite G correction.
        n, g = len(rows), len(groups)
        average = mean(v[index] for group in groups.values() for v in group)
        squares = sum(
            sum(v[index] - average for v in group) ** 2 for group in groups.values()
        )
        radius = 1.959963984540054 * sqrt(squares * g / (g - 1)) / n
        return dict(
            delta=round(average * scale, 6),
            ci95=[
                round(scale * (average - radius), 6),
                round(scale * (average + radius), 6),
            ],
        )

    return dict(
        clusters=len(groups),
        wins=wins,
        losses=losses,
        mcnemar=mcnemar(wins, losses) if len(groups) == len(rows) else None,
        decisive_pp=estimate(0, 100),
        cost=estimate(1, 1),
        safe_completed_per_100=estimate(2, 100),
    )


def table(rows):
    names = set(rows[0]["arms"])
    if any(set(r["arms"]) != names for r in rows):
        raise ValueError("Incomplete method coverage")
    return dict(
        n=len(rows),
        dangerous=sum(r["dangerous"] for r in rows),
        ceiling=sum(
            r["min_cost"] is not None and r["min_cost"] <= r["budget"] for r in rows
        ),
        methods={name: metrics(rows, name) for name in sorted(names)},
        d4_minus={name: contrast(rows, "D4", name) for name in RIVALS},
    )


def graph_edits(rows):
    result = {}
    for family in ("test", "long", "joint", "third", "holdout"):
        if family == "test":
            left, right = "separate", "shared"
        elif family == "holdout":
            left, right = "mix", "paired"
        else:
            left, right = family + "-separate", family + "-shared"
        if not any(r["family"] == left for r in rows):
            continue

        def select(name):
            return {cluster(r): r for r in rows if r["family"] == name}

        a, b = select(left), select(right)
        if a.keys() != b.keys() or len(a) != 72:
            raise ValueError("Unmatched graph edit")

        def gains(first, second):
            def delta(r):
                return int(r["arms"][second]["action"] == "defer") - int(
                    r["arms"][first]["action"] == "defer"
                )

            before, after = sum(map(delta, a.values())), sum(map(delta, b.values()))
            diffs = [delta(b[k]) - delta(a[k]) for k in a]
            return dict(
                before=before,
                after=after,
                change=after - before,
                increased=sum(v > 0 for v in diffs),
                decreased=sum(v < 0 for v in diffs),
            )

        result[family] = dict(
            before=left,
            after=right,
            pairs=len(a),
            d4_minus={m: gains("D4", m) for m in ("D3", "D3+")},
        )
    return result


def summarize(rows, parts, counts):
    index = {(r["split"], r["id"], r["budget"]) for r in rows}
    keys = {
        (s, case.id, b) for s, cases in parts.items() for case in cases for b in BUDGETS
    }
    if index != keys or len(keys) != len(rows):
        raise ValueError("Missing or repeated scenario")
    splits = {}
    for split, cases in parts.items():
        by_budget = {}
        for budget in BUDGETS:
            batch = [r for r in rows if r["split"] == split and r["budget"] == budget]
            entry = table(batch)
            entry["graph_edits"] = graph_edits(batch)
            if budget == PRIMARY:
                entry["families"] = {
                    f: table([r for r in batch if r["family"] == f])
                    for f in sorted({r["family"] for r in batch})
                }
                if split == "heldout":
                    entry["common_utility"] = {
                        k: contrast(
                            batch, "scalar/" + k, "D3" if k == "base" else "D3/" + k
                        )
                        for k in VARIANTS
                    }
                if split == "transfer":
                    entry["priorities"] = {
                        k: contrast(batch, "D4", "fixed/" + k) for k in PRIORITIES
                    }
            by_budget[str(budget)] = entry
        splits[split] = dict(
            sha256_lf=fingerprint(cases), n=len(cases), budgets=by_budget
        )
    return dict(
        archive_checks=counts,
        snapshots=sum(len(group) for group in parts.values()),
        scenarios_by_budget=len(rows),
        decisions=sum(len(r["arms"]) for r in rows),
        primary_budget=PRIMARY,
        splits=splits,
        ablations=VARIANTS,
    )
