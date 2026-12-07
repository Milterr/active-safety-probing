"""Reconcile the sweep and matched replication with the shared authorization gate."""

import argparse
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import BUDGETS, PRIMARY, metrics
from asp.stage3_audit import audit_record
from asp.stage3_data import encode
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_robustness_data import PAIR_GRAPHS, matched_cases
from asp.stage3_robustness_policy import depth_comparison, paired_intervention
from asp.stage3_transfer import STRATEGIES, receipts
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import PRIORITIES, ceiling_witness


def data(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def verify_rows(rows, cases, budgets, methods, expected_outcomes):
    keys = {(row["id"], row["budget"], row["method"]) for row in rows}
    expected = {(case, budget, method) for case in cases for budget in budgets for method in methods}
    if keys != expected or len(keys) != len(rows):
        raise ValueError("Missing or repeated decisions")
    for row in rows:
        key = row["id"]
        audit_record(row, cases[key].manifest)
        if row["dangerous"] != expected_outcomes[key] or row["action"] == ("allow" if row["dangerous"] else "block"):
            raise ValueError(f"Incorrect physical outcome or unsafe verdict: {key}")


def audit(directory):
    old_cases = {case.id: case for case in transfer_cases("test")}
    fixed_rows = data(directory / "fixed-decisions.jsonl")
    old_outcomes = {key: not safe_after_deletion(case) for key, case in old_cases.items()}
    verify_rows(fixed_rows, old_cases, (PRIMARY,), PRIORITIES, old_outcomes)
    sensitivity = json.loads((directory / "sensitivity.json").read_text(encoding="utf-8"))
    for name in PRIORITIES:
        if sensitivity["rules"][name]["test"] != metrics([r for r in fixed_rows if r["method"] == name]):
            raise ValueError(f"Fixed-priority metrics differ from the journal: {name}")

    fresh = {case.id: case for case in matched_cases()}
    if encode(fresh.values()) != (directory / "matched-fixtures.jsonl").read_text(encoding="utf-8"):
        raise ValueError("Archived matched fixtures differ from the generator")
    decisions = data(directory / "matched-decisions.jsonl")
    recorded_ceilings = data(directory / "matched-ceiling.jsonl")
    ceilings = {r["id"]: r for r in recorded_ceilings}
    if ceilings.keys() != fresh.keys() or len(ceilings) != len(recorded_ceilings):
        raise ValueError("Missing or duplicated ceiling record")
    fresh_outcomes = {}
    observations = {}
    for key, case in fresh.items():
        fresh_outcomes[key] = not safe_after_deletion(case)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "snapshot"
            materialize(root, case.files)
            observations[key] = receipts(root, case)
        cost, proof = ceiling_witness(case.manifest, observations[key])
        reference = ceilings[key]
        if (cost, proof, fresh_outcomes[key]) != (reference["minimum_cost"], tuple(reference["witness"]), reference["dangerous"]):
            raise ValueError(f"Archived ceiling differs from file observations: {key}")
    verify_rows(decisions, fresh, BUDGETS, STRATEGIES, fresh_outcomes)
    for row in decisions:
        if any(observations[row["id"]][node] != signal for node, signal in row["trace"]):
            raise ValueError(f"Incorrect archived file observation: {row['id']}")

    report = json.loads((directory / "intervention.json").read_text(encoding="utf-8"))
    for budget in BUDGETS:
        recorded = report["budgets"][str(budget)]
        if paired_intervention(decisions, recorded_ceilings, budget, PAIR_GRAPHS) != recorded["pairs"]:
            raise ValueError(f"Invalid paired intervention summary: {budget}")
        if depth_comparison([row for row in decisions if row["budget"] == budget]) != recorded["depth"]:
            raise ValueError(f"Invalid depth comparison: {budget}")
    return len(fixed_rows), len(decisions)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    fixed, matched = audit(args.input)
    print(f"Audited {fixed} fixed-priority decisions and {matched} matched-case decisions")


if __name__ == "__main__":
    main()
