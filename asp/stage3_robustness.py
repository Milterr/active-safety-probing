"""Replay all fixed priorities and run the frozen replication of the overlap intervention."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import BUDGETS, PRIMARY, metrics, training_observations
from asp.stage3_data import ROOT, TOPOLOGIES, encode
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_policy import fit_probabilities
from asp.stage3_robustness_data import EDITS, PAIR_GRAPHS, matched_cases
from asp.stage3_robustness_policy import depth_comparison, paired_intervention
from asp.stage3_transfer import (
    calibration_parts, conduct, fingerprint, json_file, json_lines, paired_report, receipts, simulate, sources,
)
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS, transfer_cases
from asp.stage3_transfer_policy import PRIORITIES, overlap


PARENT = ROOT / "results" / "stage3-transfer"
EXTRA_SOURCES = ("stage3_robustness_data", "stage3_robustness_policy", "stage3_robustness")


def sha(path):
    return hashlib.sha256(path.read_text(encoding="utf-8").encode()).hexdigest()


def source_hashes():
    return {**sources(), **{name: sha(Path(__file__).with_name(name + ".py")) for name in EXTRA_SOURCES}}


def freeze(output):
    parent = json.loads((PARENT / "protocol.json").read_text(encoding="utf-8"))
    if parent["source_sha256_lf"] != sources():
        raise ValueError("Parent comparison code changed")
    output.mkdir(parents=True, exist_ok=False)
    json_file(output / "protocol.json", {
        "parent_protocol_sha256_lf": sha(PARENT / "protocol.json"),
        "source_sha256_lf": source_hashes(),
        "primary_budget": PRIMARY, "budgets": BUDGETS,
        "fixed_priorities": parent["fixed_priorities"],
        "all_priority_names": tuple(PRIORITIES),
        "matched_edits": EDITS, "designs": tuple(PAIR_GRAPHS),
        "adaptive_depth": parent["adaptive_depth"], "one_step_depth": parent["one_step_depth"],
        "price": parent["price"], "block_bonus": parent["block_bonus"],
    })


def load_protocol(output):
    lock = json.loads((output / "protocol.json").read_text(encoding="utf-8"))
    if lock["source_sha256_lf"] != source_hashes() or lock["parent_protocol_sha256_lf"] != sha(PARENT / "protocol.json"):
        raise ValueError("Frozen experiment sources or parent settings changed")
    train, dev = calibration_parts()
    parent = json.loads((PARENT / "protocol.json").read_text(encoding="utf-8"))
    if (fingerprint(train), fingerprint(dev)) != (parent["train_sha256"], parent["dev_sha256"]):
        raise ValueError("Parent training or development data changed")
    return lock, parent, fit_probabilities(training_observations(train))


def sensitivity(output):
    lock, parent, probabilities = load_protocol(output)
    baseline = lock["fixed_priorities"][str(PRIMARY)]
    previous_summary = json.loads((PARENT / "summary.json").read_text(encoding="utf-8"))
    cases = list(transfer_cases("test"))
    if fingerprint(cases) != previous_summary["test_sha256"]:
        raise ValueError("The fixed-priority sweep must use the published held-out cases")
    with (PARENT / "decisions.jsonl").open(encoding="utf-8") as source:
        original = [row for line in source if (row := json.loads(line))["budget"] == PRIMARY]
    original_fixed = {row["id"]: row for row in original if row["method"] == "fixed_dev"}
    adaptive = [row for row in original if row["method"] == "adaptive"]
    output_rows = []
    for case in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            observations = receipts(root, case)
            trials = {
                name: conduct(case.manifest, observations.__getitem__, PRIMARY, "fixed_dev", probabilities, name)
                for name in PRIORITIES
            }
        dangerous = not safe_after_deletion(case)
        if dangerous != original_fixed[case.id]["dangerous"]:
            raise RuntimeError(f"Changed outcome of an original test case: {case.id}")
        main = trials[baseline]
        old = original_fixed[case.id]
        if (main["action"], main["cost"], [list(pair) for pair in main["trace"]]) != (
            old["action"], old["cost"], old["trace"]
        ):
            raise RuntimeError(f"The dev-selected baseline did not reproduce: {case.id}")
        for name, trial in trials.items():
            if trial["action"] == ("allow" if dangerous else "block"):
                raise RuntimeError(f"Unsafe or incorrect certificate: {case.id}")
            output_rows.append({**trial, "id": case.id, "family": case.family, "method": name, "dangerous": dangerous})
    report = {"budget": PRIMARY, "primary_priority": baseline, "adaptive": metrics(adaptive), "rules": {},
              "depth": depth_comparison(original)}
    for name in PRIORITIES:
        subset = [row for row in output_rows if row["method"] == name]
        report["rules"][name] = {
            "dev": parent["dev_scores"][str(PRIMARY)][name], "test": metrics(subset),
            "paired_adaptive_minus_rule": paired_report([*adaptive, *subset], name)["overall"],
        }
    json_lines(output / "fixed-decisions.jsonl", output_rows)
    json_file(output / "sensitivity.json", report)


def run_pairs(output):
    lock, _, probabilities = load_protocol(output)
    cases = list(matched_cases())
    earlier = {definition[0] for definition in (TOPOLOGIES | DEV_GRAPHS | TEST_GRAPHS).values()}
    if earlier & {case.manifest.requirements for case in cases}:
        raise ValueError("A replication structure overlaps with the existing experiments")
    decisions, ceilings = simulate(cases, probabilities, lock["fixed_priorities"])
    report = {"test_n": len(cases), "test_sha256": fingerprint(cases), "primary_budget": PRIMARY,
              "overlap": {c.family: round(overlap(c.manifest), 6) for c in cases}, "budgets": {}}
    for budget in BUDGETS:
        rows = [r for r in decisions if r["budget"] == budget]
        report["budgets"][budget] = {
            "pairs": paired_intervention(rows, ceilings, budget, PAIR_GRAPHS),
            "depth": depth_comparison(rows),
        }
    (output / "matched-fixtures.jsonl").write_text(encode(cases), encoding="utf-8", newline="\n")
    json_lines(output / "matched-decisions.jsonl", decisions)
    json_lines(output / "matched-ceiling.jsonl", ceilings)
    json_file(output / "intervention.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("freeze", "sensitivity", "pairs"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    {"freeze": freeze, "sensitivity": sensitivity, "pairs": run_pairs}[args.phase](args.output)
    print(args.output)


if __name__ == "__main__":
    main()
