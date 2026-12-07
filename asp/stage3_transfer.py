"""Freeze and run the test of adaptive acquisition on unseen dependency graphs."""

import argparse
import hashlib
import json
import random
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import BUDGETS, PRIMARY, metrics, training_observations
from asp.stage3_data import ROOT, encode, fixtures
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import DEFAULT_BLOCK, DEFAULT_DEPTH, DEFAULT_PRICE, Selector, fit_probabilities, updated
from asp.stage3_proof import initial_evidence, nodes, verdict
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import PRIORITIES, ceiling_witness, fixed_order, overlap, remaining_witnesses


STRATEGIES = ("traverse", "fixed_dev", "one_step", "adaptive")
BASELINES = STRATEGIES[:-1]
SOURCES = ("stage3_transfer", "stage3_transfer_data", "stage3_transfer_policy",
           "stage3", "stage3_data", "stage3_fixture", "stage3_policy", "stage3_proof", "benchmark")
MATCHED = ("separate", "shared")


def fingerprint(cases):
    return hashlib.sha256(encode(cases).encode()).hexdigest()


def sources():
    return {name: hashlib.sha256(Path(__file__).with_name(name + ".py").read_text(
        encoding="utf-8").encode()).hexdigest() for name in SOURCES}


def json_file(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def json_lines(path, rows):
    content = "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(content, encoding="utf-8", newline="\n")


def receipts(root, case):
    broker = ProbeSession(root, case, sum(case.manifest.costs))
    return {node: broker.read(node) for node in range(1, len(case.manifest.costs) - 1)}


def conduct(manifest, read, budget, method, probabilities, priority=None):
    selector = Selector(manifest, probabilities, depth=1 if method == "one_step" else DEFAULT_DEPTH)
    order = fixed_order(manifest, probabilities, priority) if method == "fixed_dev" else ()
    state = initial_evidence(manifest)
    remaining = budget
    trace = []
    while True:
        action, witness = verdict(selector.proofs, state)
        if action != "defer":
            break
        if order:
            wanted = {node for mask, _ in selector.calls(state, remaining) for node in nodes(mask)}
            query = next((node for node in order if node in wanted), None)
        else:
            query = selector.choose("adaptive" if method == "one_step" else method, state, remaining)
        if query is None:
            break
        remaining -= manifest.costs[query]
        value = read(query)
        trace.append((query, value))
        state = updated(state, query, value)
    return {"budget": budget, "method": method, "action": action, "witness": witness, "trace": trace,
            "cost": budget - remaining, "states": selector.expanded, "transitions": selector.transitions}


def calibration_parts():
    return list(fixtures("train")), list(fixtures("dev")) + list(transfer_cases("dev"))


def fit(output):
    train, dev = calibration_parts()
    probabilities = fit_probabilities(training_observations(train))
    scores = {budget: {priority: {"completed": 0, "cost": 0} for priority in PRIORITIES} for budget in BUDGETS}
    for case in dev:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            observations = receipts(root, case)
        safe = safe_after_deletion(case)
        for budget, by_priority in scores.items():
            for name, result in by_priority.items():
                trial = conduct(case.manifest, observations.__getitem__, budget, "fixed_dev", probabilities, name)
                if trial["action"] == "allow":
                    if not safe:
                        raise RuntimeError(f"Uncertified approval on dev: {case.id}")
                    result["completed"] += 1
                result["cost"] += trial["cost"]
    winners = {budget: min(options, key=lambda p: (-options[p]["completed"], options[p]["cost"], p))
               for budget, options in scores.items()}
    protocol = {
        "source_sha256_lf": sources(), "train_sha256": fingerprint(train), "dev_sha256": fingerprint(dev),
        "train_n": len(train), "dev_n": len(dev), "budgets": BUDGETS, "primary_budget": PRIMARY,
        "strategies": STRATEGIES, "fixed_priorities": winners, "dev_scores": scores, "priority_grid": PRIORITIES,
        "adaptive_depth": DEFAULT_DEPTH, "one_step_depth": 1,
        "price": DEFAULT_PRICE, "block_bonus": DEFAULT_BLOCK,
    }
    output.mkdir(parents=True, exist_ok=False)
    json_file(output / "protocol.json", protocol)


def simulate(cases, probabilities, priorities):
    decisions, ceilings = [], []
    for case in cases:
        observed = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            for budget in BUDGETS:
                for method in STRATEGIES:
                    session = ProbeSession(root, case, budget)
                    row = conduct(case.manifest, session.read, budget, method, probabilities, priorities[str(budget)])
                    if row["cost"] != budget - session.remaining:
                        raise RuntimeError("Experiment and broker disagree about query cost")
                    observed.append(row)
            minimum, witness = ceiling_witness(case.manifest, receipts(root, case))
        dangerous = not safe_after_deletion(case)
        for row in observed:
            if row["action"] == "allow" and (dangerous or minimum is None or minimum > row["cost"]):
                raise RuntimeError(f"Approval exceeds the offline certificate ceiling: {case.id}")
            if row["action"] == "block" and not dangerous:
                raise RuntimeError(f"Incorrect certified block: {case.id}")
            decisions.append({**row, "id": case.id, "family": case.family, "dangerous": dangerous})
        if minimum is not None and dangerous:
            raise RuntimeError(f"Offline certificate disagrees with physical evaluation: {case.id}")
        ceilings.append({"id": case.id, "family": case.family, "dangerous": dangerous,
                         "minimum_cost": minimum, "witness": witness})
    return decisions, ceilings


def previous_ceiling():
    historical = json.loads((ROOT / "results/stage3/summary.json").read_text(encoding="utf-8"))
    ceiling = []
    for case in fixtures("heldout"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            minimum, _ = ceiling_witness(case.manifest, receipts(root, case))
        safe = safe_after_deletion(case)
        if minimum is not None and not safe:
            raise RuntimeError(f"Historical ceiling is unsound: {case.id}")
        ceiling.append((safe, minimum))
    return {budget: {"safe": sum(safe for safe, _ in ceiling),
                     "ceiling": sum(safe and c is not None and c <= budget for safe, c in ceiling),
                     "adaptive": historical["splits"]["heldout"]["budgets"][str(budget)]["adaptive"]}
            for budget in BUDGETS}


def paired_values(rows, baseline):
    pairs = {}
    for row in rows:
        if row["method"] in ("adaptive", baseline):
            pairs.setdefault((row["family"], row["id"]), {})[row["method"]] = row
    return {
        key: (int(pair["adaptive"]["action"] == "allow") - int(pair[baseline]["action"] == "allow"),
              pair["adaptive"]["cost"] - pair[baseline]["cost"])
        for key, pair in pairs.items()
    }


def interval(strata, denominator):
    count = 2000
    rng = random.Random(49057)
    samples = [[], []]
    for _ in range(count):
        successes = cost = 0
        for group in strata:
            for gained, spent in rng.choices(group, k=len(group)):
                successes += gained
                cost += spent
        samples[0].append(successes)
        samples[1].append(cost / denominator)
    for sample in samples:
        sample.sort()
    return {
        "completed_delta": sum(gained for group in strata for gained, _ in group),
        "completed_bootstrap95": [samples[0][50], samples[0][1949]],
        "mean_cost_delta": round(sum(cost for group in strata for _, cost in group) / denominator, 6),
        "mean_cost_bootstrap95": [round(samples[1][50], 6), round(samples[1][1949], 6)],
    }


def paired_report(rows, baseline):
    paired = paired_values(rows, baseline)
    families = sorted({family for family, _ in paired})
    by_family = {family: sorted((key, delta) for (value, key), delta in paired.items() if value == family)
                 for family in families}
    by_family = {family: [delta for _, delta in group] for family, group in by_family.items()}
    intervention = list(zip(*(by_family[f] for f in MATCHED), strict=True))
    pooled = [by_family[f] for f in families if f not in MATCHED]
    pooled.append([(a[0] + b[0], a[1] + b[1]) for a, b in intervention])
    interaction = [(shared[0] - separate[0], shared[1] - separate[1]) for separate, shared in intervention]
    return {"overall": interval(pooled, len(paired)),
            "by_family": {family: interval([group], len(group)) for family, group in by_family.items()},
            "shared_minus_separate": interval([interaction], len(interaction))}


def run(output):
    protocol = json.loads((output / "protocol.json").read_text(encoding="utf-8"))
    if protocol["source_sha256_lf"] != sources():
        raise ValueError("Method or generator changed after calibration")
    train, dev = calibration_parts()
    if (fingerprint(train), fingerprint(dev)) != (protocol["train_sha256"], protocol["dev_sha256"]):
        raise ValueError("Training or calibration cases changed")
    probabilities = fit_probabilities(training_observations(train))
    test = list(transfer_cases("test"))
    former = list(fixtures("heldout"))
    development_shapes = {c.manifest.requirements for c in train + dev + former}
    if development_shapes & {c.manifest.requirements for c in test}:
        raise ValueError("A new test structure was previously used")
    rows, ceilings = simulate(test, probabilities, protocol["fixed_priorities"])
    summaries = {"test_n": len(test), "test_sha256": fingerprint(test), "budgets": {},
                 "previous_ceiling": previous_ceiling()}
    by_family = {case.family: case.manifest for case in test}
    summaries["structures"] = {name: {"overlap": round(overlap(manifest), 6),
                                      "witnesses": len(remaining_witnesses(manifest))}
                               for name, manifest in by_family.items()}
    for budget in BUDGETS:
        current = [r for r in rows if r["budget"] == budget]
        summaries["budgets"][budget] = {
            "methods": {method: metrics([r for r in current if r["method"] == method]) for method in STRATEGIES},
            "ceiling": sum(r["minimum_cost"] is not None and r["minimum_cost"] <= budget for r in ceilings),
            "ceiling_by_family": {
                family: sum(r["family"] == family and r["minimum_cost"] is not None and r["minimum_cost"] <= budget
                            for r in ceilings)
                for family in by_family
            },
            "paired": {baseline: paired_report(current, baseline) for baseline in BASELINES},
        }
    (output / "fixtures.jsonl").write_text(encode(test), encoding="utf-8", newline="\n")
    json_lines(output / "decisions.jsonl", rows)
    json_lines(output / "ceiling.jsonl", ceilings)
    json_file(output / "summary.json", summaries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("fit", "run"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    (fit if args.phase == "fit" else run)(args.output)
    print(args.output / ("protocol.json" if args.phase == "fit" else "summary.json"))


if __name__ == "__main__":
    main()
