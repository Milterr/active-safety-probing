"""Reproduce the six-strategy stage-two comparison and the paired mechanism check."""

import argparse
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage2 import BUDGETS, ORDERS, after_deletion, fit_fixed, loss, metrics, observe
from asp.stage2_chain import ChainSession
from asp.stage2_data import encode
from asp.stage2_followup import cases_for, decide, digest, evaluate, guard, train_model, write_json
from asp.stage2_pairs import PAIR_FILE
from asp.stage2_probes import ProbeSession
from asp.stage2_support import annotate_support, calibrate_guard, guard_impact


METHODS = ("random", "fixed", "greedy", "direct", "adaptive", "adaptive_guarded")


def decisions_for_test(cases, policy, orders, threshold):
    for case in cases:
        profile = case["profile"]
        decisions = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            for budget, fixed_order in orders.items():
                for order in ORDERS:
                    decisions.append((budget, "random", order, observe(policy, root, case, budget, "ordered", order)))
                fixed = observe(policy, root, case, budget, "ordered", fixed_order)
                greedy = observe(policy, root, case, budget, "greedy")
                direct = decide(policy, ProbeSession(root, case, budget), profile, budget, "direct")
                adaptive = annotate_support(observe(policy, root, case, budget, "adaptive"), policy, profile)
                decisions.extend([
                    (budget, "fixed", fixed_order, fixed), (budget, "greedy", (), greedy),
                    (budget, "direct", (), direct), (budget, "adaptive", (), adaptive),
                    (budget, "adaptive_guarded", (), guard(adaptive, threshold)),
                ])
        dangerous = not after_deletion(case)
        for budget, method, order, result in decisions:
            if "support_counts" not in result:
                result = annotate_support(result, policy, profile)
            yield {
                **result, "id": case["id"], "profile": profile, "budget": budget, "method": method,
                "order": order, "dangerous": dangerous, "weight": 1 / len(ORDERS) if method == "random" else 1,
                "safe_completed": result["action"] == "allow" and not dangerous,
                "loss": loss(result, dangerous),
            }


def pair_checks(cases, original_policy):
    for suite, session_type, policy in (
        ("original", ProbeSession, original_policy),
        ("chained", ChainSession, train_model(cases_for("chained", "train"), ChainSession)),
    ):
        selected = [case for case in cases if case["suite"] == suite]
        pair_ids = {case["id"]: case["pair_id"] for case in selected}
        methods = ("direct", "adaptive") if suite == "original" else ("direct", "follow_chain", "adaptive")
        for record in evaluate(selected, policy, session_type, (3, 5), methods):
            yield {**annotate_support(record, policy, record["profile"]),
                   "suite": suite, "pair_id": pair_ids[record["id"]]}


def run(output):
    pairs = [json.loads(line) for line in PAIR_FILE.read_text(encoding="utf-8").splitlines()]
    training, dev = (cases_for("original", split) for split in ("train", "dev"))
    policy = train_model(training, ProbeSession)
    fixed_orders = fit_fixed(policy, dev, BUDGETS)
    dev_rows = list(evaluate(dev, policy, ProbeSession, BUDGETS, ("adaptive",)))
    calibration = calibrate_guard(dev_rows)
    threshold = calibration["threshold"]
    test = cases_for("original", "test")
    partitions = (training, dev, test, pairs)
    for field in ("id", "namespace"):
        seen = set()
        for partition in partitions:
            values = {row[field] for row in partition}
            if seen & values:
                raise ValueError(f"Overlapping partitions: {field}")
            seen.update(values)

    records = list(decisions_for_test(test, policy, fixed_orders, threshold))
    summary = {"primary_budget": 3, "main_test_size": len(test), "mini_size": len(pairs),
               "data_sha256_lf": {split: digest(rows) for split, rows in zip(("train", "dev", "test", "mini"), partitions)},
               "random_orders_per_case": len(ORDERS), "guard_calibration": calibration, "budgets": {}}
    for budget in BUDGETS:
        budget_rows = [row for row in records if row["budget"] == budget]
        by_method = {method: [row for row in budget_rows if row["method"] == method] for method in METHODS}
        summary["budgets"][budget] = {
            "fixed_order": fixed_orders[budget],
            "methods": {method: metrics(rows) for method, rows in by_method.items()},
            "guard_impact": guard_impact(by_method["adaptive"], threshold),
        }
    pairs_results = list(pair_checks(pairs, policy))
    output.mkdir(parents=True, exist_ok=False)
    write_json(output / "summary.json", summary)
    (output / "decisions.jsonl").write_text(encode(records), encoding="utf-8", newline="\n")
    (output / "mini-decisions.jsonl").write_text(encode(pairs_results), encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.output)
    print(args.output / "summary.json")


if __name__ == "__main__":
    main()
