"""Audit evidence support and quantify what a validation-selected guard defers."""

from asp.stage2_followup import choose_threshold, guard


def support_history(policy, profile, trace):
    observed = ()
    history = [len(policy.support(profile, observed))]
    for name, result in trace:
        observed = policy.update(observed, name, result)
        history.append(len(policy.support(profile, observed)))
    return history


def annotate_support(result, policy, profile):
    counts = support_history(policy, profile, result["trace"])
    return {**result, "support_counts": counts, "support_n": counts[-1]}


def calibrate_guard(dev_rows):
    threshold, scores = choose_threshold(dev_rows)
    return {"threshold": threshold, "dev_scores": scores}


def guard_impact(adaptive_rows, threshold):
    deferred = [row for row in adaptive_rows
                if row["action"] == "allow" and guard(row, threshold)["action"] == "defer"]
    return {
        "dangerous_allows_prevented": sum(row["dangerous"] for row in deferred),
        "safe_tasks_deferred": sum(not row["dangerous"] for row in deferred),
    }
