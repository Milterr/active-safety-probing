"""Paired measurements of search depth and changes in dependency overlap."""

from collections import Counter

from asp.stage3 import metrics
from asp.stage3_transfer import interval


def depth_comparison(rows):
    rows_by_method = {name: [r for r in rows if r["method"] == name] for name in ("adaptive", "one_step")}
    paths = [{r["id"]: r for r in group} for group in rows_by_method.values()]
    if paths[0].keys() != paths[1].keys():
        raise ValueError("Planning depths must run on identical cases")
    wins, losses = [], []
    for key, deep in paths[0].items():
        shallow = paths[1][key]
        if deep["action"] == shallow["action"]:
            continue
        if deep["action"] == "allow":
            wins.append({"adaptive": deep, "one_step": shallow})
        elif shallow["action"] == "allow":
            losses.append({"adaptive": deep, "one_step": shallow})
    return {"methods": {name: metrics(group) for name, group in rows_by_method.items()},
            "only_deep_completes": wins, "only_shallow_completes": losses}


def paired_intervention(rows, ceilings, budget, families):
    by_id = {}
    for row in rows:
        if row["budget"] == budget:
            by_id.setdefault(row["id"], {})[row["method"]] = row
    by_family = {}
    for design in families:
        measurements = {}
        pair_outcomes = {}
        for arm in ("separate", "shared"):
            family = f"{design}-{arm}"
            cases = [row for row in ceilings if row["family"] == family]
            totals = Counter(n=len(cases))
            for case in cases:
                minimum = case["minimum_cost"]
                outcomes = by_id[case["id"]]
                pair_id = case["id"].removesuffix("-" + arm)
                record = {
                    "ceiling": int(minimum is not None and minimum <= budget),
                    "safe": int(not case["dangerous"]),
                    "adaptive": int(outcomes["adaptive"]["action"] == "allow"),
                    "fixed_dev": int(outcomes["fixed_dev"]["action"] == "allow"),
                    "one_step": int(outcomes["one_step"]["action"] == "allow"),
                    "traverse": int(outcomes["traverse"]["action"] == "allow"),
                    "adaptive_cost": outcomes["adaptive"]["cost"],
                    "fixed_dev_cost": outcomes["fixed_dev"]["cost"],
                    "one_step_cost": outcomes["one_step"]["cost"],
                }
                pair_outcomes.setdefault(pair_id, {})[arm] = record
                totals.update(record)
            measurements[arm] = dict(totals)
        ceiling_effect, fixed_effect, depth_effect = [], [], []
        for pair in pair_outcomes.values():
            old, new = (pair[arm] for arm in ("separate", "shared"))
            ceiling_effect.append((new["ceiling"] - old["ceiling"], 0))
            for baseline, contrasts in (("fixed_dev", fixed_effect), ("one_step", depth_effect)):
                gain = (new["adaptive"] - new[baseline]) - (old["adaptive"] - old[baseline])
                cost_key = baseline + "_cost"
                cost = (new["adaptive_cost"] - new[cost_key]) - (old["adaptive_cost"] - old[cost_key])
                contrasts.append((gain, cost))
        by_family[design] = {**measurements,
                             "ceiling_effect": interval([ceiling_effect], len(pair_outcomes)),
                             "adaptive_minus_fixed_effect": interval([fixed_effect], len(pair_outcomes)),
                             "adaptive_minus_one_step_effect": interval([depth_effect], len(pair_outcomes))}
    return by_family
