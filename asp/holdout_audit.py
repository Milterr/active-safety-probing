"""Audit paid prefixes and reconstruct every stopping bound on the graph itself."""

from collections import Counter

from asp.holdout_data import BUDGET
from asp.stage3_audit import audit_record
from asp.stage3_data import FAIL
from asp.stage4_cases import optimum


def audit_pair(graph, row):
    """Report differences, including allow -> defer. Never select only equal decisions."""
    base, control, early = (row[k] for k in ("d3", "control", "early"))
    for arm in (base, control, early):
        audit_record(dict(arm, id=row["id"], budget=BUDGET), graph)
    start = len(base["trace"])
    end = len(early["trace"])
    if early["trace"][:start] != base["trace"] or control["trace"][:end] != early["trace"]:
        raise ValueError(f'Paid prefixes differ on {row["id"]}')

    # Every extra probe has a bound. A final unused bound occurs only on a defer
    # with budget left. Recompute it by direct DAG evaluation, without proof masks.
    checks = row["bounds"]
    final_check = early["action"] == "defer" and early["cost"] < BUDGET
    if len(checks) != end - start + int(final_check):
        raise ValueError(f'Incomplete bound log on {row["id"]}')
    for position, check in enumerate(checks, start):
        paid = dict(early["trace"][:position])
        remaining = BUDGET - sum(graph.costs[i] for i in paid)
        optimistic = {i: paid.get(i, FAIL) for i in range(1, len(graph.costs) - 1)}
        minimum, _ = optimum(graph, optimistic, paid)
        if check != {"minimum": minimum, "remaining": remaining}:
            raise ValueError(f'Incorrect minimum or residual budget on {row["id"]}')
        if (minimum is None or minimum > remaining) != (position == end):
            raise ValueError(f'Incorrect stopping point on {row["id"]}')
    if len(control["trace"]) > end and not final_check:
        raise ValueError(f'Unexplained truncation on {row["id"]}')
    return {
        "changed": early["action"] != control["action"],
        "saved_probes": len(control["trace"]) - end,
        "saved_cost": control["cost"] - early["cost"],
    }


def summarize(rows):
    """Sum over the full cohort. Count probes independently of their prices."""
    def totals(name):
        actions = Counter(r[name]["action"] for r in rows)
        return {
            "decisions": {a: actions[a] for a in ("allow", "block", "defer")},
            "probes_after_d3": sum(len(r[name]["trace"]) - len(r["d3"]["trace"]) for r in rows),
            "cost_after_d3": sum(r[name]["cost"] - r["d3"]["cost"] for r in rows),
            "unsafe_allows": sum(r["dangerous"] and r[name]["action"] == "allow" for r in rows),
            "false_blocks": sum(not r["dangerous"] and r[name]["action"] == "block" for r in rows),
        }

    control, early = totals("control"), totals("early")
    changes = [r["id"] for r in rows if r["control"]["action"] != r["early"]["action"]]
    shorter = [r["id"] for r in rows if len(r["control"]["trace"]) > len(r["early"]["trace"])]
    return {
        "snapshots": len(rows),
        "d3_deferrals": sum(r["d3"]["action"] == "defer" for r in rows),
        "control": control,
        "early": early,
        "decision_changes": len(changes),
        "changed_ids": changes,
        "saved_probes": control["probes_after_d3"] - early["probes_after_d3"],
        "saved_cost": control["cost_after_d3"] - early["cost_after_d3"],
        "shortened": len(shorter),
        "shortened_ids": shorter,
        "bounds_checked": sum(len(r["bounds"]) for r in rows),
    }
