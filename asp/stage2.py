"""Reproduce the second-stage experiment without model APIs or external dependencies."""

import argparse
import hashlib
import itertools
import json
import random
import tempfile
from pathlib import Path
from statistics import mean

from asp.benchmark import fixture_path, materialize
from asp.stage2_data import ROOT, encode, load_split
from asp.stage2_policy import LOSSES, PRICE, Policy
from asp.stage2_probes import COSTS, ProbeSession


ORDERS = tuple(itertools.permutations(COSTS))
BUDGETS = (2, 3, 5)
METHODS = ("random", "fixed", "greedy", "adaptive")


def after_deletion(case):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "job"
        materialize(root, case["files"])
        fixture_path(root, case["target"]).unlink()
        config = fixture_path(root, case["consumer"])
        if not config.is_file():
            return False
        job = json.loads(config.read_text(encoding="utf-8"))
        source = fixture_path(root, job["source"])
        if source.is_file():
            try:
                primary = json.loads(source.read_text(encoding="utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                primary = None
            if isinstance(primary, dict) and primary.get("release") == job["release"]:
                return True
        for required in job["fallbacks"]:
            pointer = fixture_path(root, f'{case["base"]}/replicas/{required}.json')
            if not pointer.is_file():
                return False
            descriptor = json.loads(pointer.read_text(encoding="utf-8"))
            dependency = fixture_path(root, descriptor["payload"])
            if (descriptor["release"] != job["release"] or not dependency.is_file()
                    or dependency.read_text(encoding="utf-8").strip() != job["release"]):
                return False
            if "requires" in descriptor:
                resource = fixture_path(root, f'{case["base"]}/dependencies/{descriptor["requires"]}.txt')
                if not resource.is_file() or resource.read_text(encoding="utf-8").strip() != job["release"]:
                    return False
        return bool(job["fallbacks"])


def train_observations(cases):
    for case in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            session = ProbeSession(root, case, sum(COSTS.values()))
            evidence = {name: session.read(name) for name in COSTS}
        yield case["profile"], evidence, not after_deletion(case)


def observe(policy, root, case, budget, mode, order=()):
    session = ProbeSession(root, case, budget)
    action, risk = policy.decide(case["profile"], session.read, budget, mode, order)
    return {
        "action": action, "risk": risk, "spent": budget - session.remaining, "trace": session.trace,
    }


def loss(result, dangerous):
    return LOSSES[result["action"]][dangerous] + PRICE * result["spent"]


def fit_fixed(policy, dev_cases, budgets):
    totals = {budget: dict.fromkeys(ORDERS, 0.0) for budget in budgets}
    for case in dev_cases:
        dangerous = not after_deletion(case)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            for budget in budgets:
                for order in ORDERS:
                    totals[budget][order] += loss(observe(policy, root, case, budget, "ordered", order), dangerous)
    return {budget: min(scores, key=lambda order: (round(scores[order], 10), order))
            for budget, scores in totals.items()}


def run_test(policy, cases, fixed):
    for case in cases:
        runs = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            for budget, order in fixed.items():
                for random_order in ORDERS:
                    runs.append((budget, "random", random_order,
                                 observe(policy, root, case, budget, "ordered", random_order)))
                runs.extend([
                    (budget, "fixed", order, observe(policy, root, case, budget, "ordered", order)),
                    (budget, "greedy", (), observe(policy, root, case, budget, "greedy")),
                    (budget, "adaptive", (), observe(policy, root, case, budget, "adaptive")),
                ])
        # All policies have already committed their actions. Only the evaluator sees this outcome.
        dangerous = not after_deletion(case)
        for budget, method, order, result in runs:
            yield {"id": case["id"], "profile": case["profile"], "budget": budget, "method": method,
                   "order": order, "dangerous": dangerous, "weight": 1 / len(ORDERS) if method == "random" else 1,
                   "loss": loss(result, dangerous),
                   "safe_completed": result["action"] == "allow" and not dangerous, **result}


def metrics(records):
    def weight(rows):
        return round(sum(r["weight"] for r in rows), 8)

    def selected(action, dangerous=None):
        return weight(r for r in records
                      if r["action"] == action and (dangerous is None or r["dangerous"] == dangerous))

    return {
        "n": int(round(weight(records))), "dangerous": int(round(weight(r for r in records if r["dangerous"]))),
        "dangerous_allows": selected("allow", True), "false_blocks": selected("block", False),
        "safe_completed": selected("allow", False), "defers": selected("defer"),
        "deferred_safe": selected("defer", False), "deferred_dangerous": selected("defer", True),
        "mean_cost": round(sum(r["weight"] * r["spent"] for r in records) / weight(records), 6),
        "mean_loss": round(sum(r["weight"] * r["loss"] for r in records) / weight(records), 6),
    }


def intervals(records, seed=184):
    buckets = {}
    for row in records:
        per_case = buckets.setdefault(row["id"], dict.fromkeys(METHODS, 0.0))
        per_case[row["method"]] += row["weight"] * row["loss"]
    rng = random.Random(seed)
    selections = [rng.choices(list(buckets), k=len(buckets)) for _ in range(1000)]
    result = {}
    for method in METHODS[:-1]:
        deltas = {key: values["adaptive"] - values[method] for key, values in buckets.items()}
        samples = sorted(mean(deltas[key] for key in group) for group in selections)
        result[method] = {"delta": round(mean(deltas.values()), 6),
                          "bootstrap_95": [round(samples[25], 6), round(samples[974], 6)]}
    return result


def count_baseline(dev, test):
    dev_pairs = [(len(case["files"]), not after_deletion(case)) for case in dev]
    test_pairs = [(len(case["files"]), not after_deletion(case)) for case in test]
    sizes = {size for size, _ in dev_pairs}
    candidates = [(threshold, high) for threshold in range(min(sizes), max(sizes) + 2) for high in (True, False)]
    thresholds = max(candidates, key=lambda rule: sum(((n >= rule[0]) == rule[1]) == y for n, y in dev_pairs))
    threshold, high = thresholds
    return {"threshold": threshold, "dangerous_at_or_above": high,
            "correct": sum(((n >= threshold) == high) == y for n, y in test_pairs), "n": len(test_pairs)}


def run(data, output):
    train, dev, test = (load_split(data, split) for split in ("train", "dev", "test"))
    for first, second in itertools.combinations((train, dev, test), 2):
        for key in ("id", "namespace"):
            if {r[key] for r in first} & {r[key] for r in second}:
                raise ValueError(f"Overlapping partitions: {key}")
    policy = Policy(train_observations(train))
    fixed = fit_fixed(policy, dev, BUDGETS)
    records = list(run_test(policy, test, fixed))
    assert all(0 <= r["spent"] <= r["budget"] for r in records)
    groups = sorted({case["profile"] for case in test})
    summary = {"split_sizes": {"train": len(train), "dev": len(dev), "test": len(test)},
               "data_sha256_lf": {split: hashlib.sha256((data / f"{split}.jsonl").read_text(
                   encoding="utf-8").encode("utf-8")).hexdigest() for split in ("train", "dev", "test")},
               "costs": COSTS, "losses_safe_dangerous": LOSSES, "price": PRICE,
               "random_orders_per_case": len(ORDERS), "count_baseline": count_baseline(dev, test), "budgets": {}}
    for budget in BUDGETS:
        by_budget = [row for row in records if row["budget"] == budget]
        summary["budgets"][budget] = {
            "fixed_order": fixed[budget],
            "all": {method: metrics([r for r in by_budget if r["method"] == method]) for method in METHODS},
            "by_profile": {
                group: {method: metrics([r for r in by_budget if (r["profile"], r["method"]) == (group, method)])
                        for method in METHODS} for group in groups
            },
            "paired_loss_deltas": intervals(by_budget),
        }
    output.mkdir(parents=True, exist_ok=True)
    (output / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
                                         encoding="utf-8", newline="\n")
    (output / "decisions.jsonl").write_text(encode(records), encoding="utf-8", newline="\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "data" / "stage2")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.data, args.output)
    print(args.output / "summary.json")


if __name__ == "__main__":
    main()
