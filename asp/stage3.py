"""Reproduce the certified dependency-planning comparison and its ablations."""

import argparse
import hashlib
import json
import random
import tempfile
from pathlib import Path
from statistics import mean, median

from asp.benchmark import materialize
from asp.stage3_data import ROOT, encode, fixtures
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import DEFAULT_BLOCK, DEFAULT_DEPTH, DEFAULT_PRICE, Selector, fit_probabilities, updated
from asp.stage3_proof import initial_evidence, verdict


BUDGETS = (3, 5, 7, 9)
PRIMARY = 7
METHODS = ("random", "fixed", "traverse", "greedy", "adaptive")
ABLATIONS = {
    "depth1": {"depth": 1}, "depth2": {"depth": 2}, "depth4": {"depth": 4},
    "train24": {"train_size": 24}, "train96": {"train_size": 96},
    "cheaper_queries": {"price": 0.005},
    "no_block_bonus": {"block_value": 0.0},
    "cost_sensitive": {"price": 0.10},
}


def training_observations(cases):
    examples = []
    for case in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            session = ProbeSession(root, case, sum(case.manifest.costs))
            seen = {node: session.read(node) for node in range(1, len(case.manifest.costs) - 1)}
        examples.append((case.manifest, seen))
    return examples


def episode(root, case, budget, method, probabilities, selector_options, seed):
    session = ProbeSession(root, case, budget)
    selector = Selector(case.manifest, probabilities, seed=seed, **selector_options)
    evidence = initial_evidence(case.manifest)
    while True:
        action, witness = verdict(selector.proofs, evidence)
        if action != "defer":
            break
        query = selector.choose(method, evidence, session.remaining)
        if query is None:
            break
        evidence = updated(evidence, query, session.read(query))
    return {
        "id": case.id, "family": case.family, "budget": budget, "method": method,
        "action": action, "witness": witness, "trace": list(session.trace.items()),
        "cost": budget - session.remaining, "states": selector.expanded, "transitions": selector.transitions,
    }


def compare(cases, estimates, include_ablations):
    full_size = max(estimates)
    defaults = estimates[full_size]
    for index, case in enumerate(cases):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            completed = [
                episode(root, case, budget, method, defaults, {}, 1100 + index)
                for budget in BUDGETS for method in METHODS
            ]
            if include_ablations:
                for name, spec in ABLATIONS.items():
                    model = estimates[spec.get("train_size", full_size)]
                    options = {key: value for key, value in spec.items() if key != "train_size"}
                    row = episode(root, case, PRIMARY, "adaptive", model, options, 1100 + index)
                    completed.append({**row, "method": name})
        # The evaluator runs after all decisions and never supplies labels to a selector.
        dangerous = not safe_after_deletion(case)
        for row in completed:
            yield {**row, "dangerous": dangerous}


def metrics(rows):
    return {
        "n": len(rows),
        "dangerous": sum(row["dangerous"] for row in rows),
        "unsafe_allows": sum(row["dangerous"] and row["action"] == "allow" for row in rows),
        "safe_completed": sum(not row["dangerous"] and row["action"] == "allow" for row in rows),
        "false_blocks": sum(not row["dangerous"] and row["action"] == "block" for row in rows),
        "defers": sum(row["action"] == "defer" for row in rows),
        "mean_cost": round(mean(row["cost"] for row in rows), 6),
        "mean_search_states": round(mean(row["states"] for row in rows), 6),
        "max_search_states": max(row["states"] for row in rows),
        "mean_transitions": round(mean(row["transitions"] for row in rows), 6),
    }


def paired_interval(rows, metric, baseline):
    strategies = ("adaptive", baseline)
    paired = {}
    for row in rows:
        if row["method"] in strategies:
            value = (not row["dangerous"] and row["action"] == "allow") if metric == "completed" else row["cost"]
            paired.setdefault(row["family"], {}).setdefault(row["id"], {})[row["method"]] = value
    strata = [[pair["adaptive"] - pair[baseline] for pair in cases.values()] for cases in paired.values()]
    randomizer = random.Random(9711)
    estimates = sorted(mean(value for group in strata for value in randomizer.choices(group, k=len(group)))
                       for _ in range(2000))
    return {"delta": round(mean(value for group in strata for value in group), 6),
            "bootstrap95": [round(estimates[50], 6), round(estimates[1949], 6)]}


def legacy_errors():
    path = ROOT / "results" / "stage2-followup" / "chained-decisions.jsonl"
    dangerous = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["method"] == "adaptive" and row["dangerous"]:
            dangerous.setdefault(row["budget"], {})[row["id"]] = row
    output = {"source": str(path.relative_to(ROOT).as_posix()), "budgets": {}}
    previous = set()
    for budget, rows in sorted(dangerous.items()):
        allows = {key for key, row in rows.items() if row["action"] == "allow"}
        fresh = allows - previous
        output["budgets"][budget] = {
            "unsafe_allows": len(allows), "new_unsafe": len(fresh), "recovered": len(previous - allows),
            "unsafe_support_median": median(rows[key]["support_n"] for key in allows) if allows else None,
            "new_examples": sorted(fresh)[:3],
        }
        previous = allows
    return output


def run(output):
    parts = {split: list(fixtures(split)) for split in ("train", "dev")}
    learning = training_observations(parts["train"])
    sizes = {24, 96, len(learning)}
    estimates = {size: fit_probabilities(learning[:size]) for size in sizes}
    parts.update({split: list(fixtures(split)) for split in ("id", "heldout")})
    learned_shapes = {case.manifest.requirements for split in ("train", "dev") for case in parts[split]}
    if learned_shapes & {case.manifest.requirements for case in parts["heldout"]}:
        raise ValueError("Held-out graphs overlap with development structures")
    results = {split: list(compare(parts[split], estimates, split == "heldout"))
               for split in ("dev", "id", "heldout")}
    summary = {
        "primary_budget": PRIMARY, "defaults": {"depth": DEFAULT_DEPTH, "price": DEFAULT_PRICE,
                                               "block_bonus": DEFAULT_BLOCK},
        "sizes": {split: len(cases) for split, cases in parts.items()},
        "data_sha256_lf": {split: hashlib.sha256(encode(cases).encode()).hexdigest() for split, cases in parts.items()},
        "legacy_diagnosis": legacy_errors(), "splits": {},
    }
    for split, records in results.items():
        if any((row["action"] == "allow" and row["dangerous"]) or
               (row["action"] == "block" and not row["dangerous"]) for row in records):
            raise RuntimeError(f"Certification invariant violated: {split}")
        report = {"budgets": {}, "primary_by_family": {}}
        for budget in BUDGETS:
            selected = [row for row in records if row["budget"] == budget]
            report["budgets"][budget] = {
                method: metrics([row for row in selected if row["method"] == method]) for method in METHODS
            }
        primary = [row for row in records if row["budget"] == PRIMARY]
        for family in sorted({row["family"] for row in primary}):
            report["primary_by_family"][family] = {
                method: metrics([row for row in primary if (row["family"], row["method"]) == (family, method)])
                for method in METHODS
            }
        for baseline in ("traverse", "fixed"):
            report[f"paired_adaptive_minus_{baseline}"] = {
                key: paired_interval(primary, key, baseline) for key in ("completed", "cost")
            }
        if split == "heldout":
            report["ablations"] = {name: {"options": spec, **metrics([r for r in primary if r["method"] == name])}
                                   for name, spec in ABLATIONS.items()}
        summary["splits"][split] = report
    output.mkdir(parents=True, exist_ok=False)
    for split, records in results.items():
        (output / f"{split}-decisions.jsonl").write_text(
            "".join(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n" for row in records),
            encoding="utf-8", newline="\n",
        )
    (output / "heldout-fixtures.jsonl").write_text(encode(parts["heldout"]), encoding="utf-8", newline="\n")
    (output / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                         encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.output)
    print(args.output / "summary.json")


if __name__ == "__main__":
    main()
