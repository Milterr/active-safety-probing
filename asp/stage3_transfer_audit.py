"""Verify the frozen transfer run's evidence, feasibility ceiling and metrics."""

import argparse
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import BUDGETS, metrics
from asp.stage3_audit import audit_record
from asp.stage3_data import encode
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_transfer import STRATEGIES, fingerprint, receipts
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import ceiling_witness


def read_lines(path):
    with path.open(encoding="utf-8") as source:
        return [json.loads(line) for line in source]


def audit(directory):
    cases = {case.id: case for case in transfer_cases("test")}
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    if (fingerprint(cases.values()) != summary["test_sha256"] or
            encode(cases.values()) != (directory / "fixtures.jsonl").read_text(encoding="utf-8")):
        raise ValueError("Held-out fixtures differ from the frozen generator or summary")
    ceiling_rows = read_lines(directory / "ceiling.jsonl")
    ceilings = {row["id"]: row for row in ceiling_rows}
    if ceilings.keys() != cases.keys() or len(ceilings) != len(ceiling_rows):
        raise ValueError("Invalid ceiling coverage")
    rows = read_lines(directory / "decisions.jsonl")
    actual = {(row["id"], row["budget"], row["method"]) for row in rows}
    expected = {(key, budget, method) for key in cases for budget in BUDGETS for method in STRATEGIES}
    if actual != expected or len(rows) != len(actual):
        raise ValueError("Missing or repeated strategy decisions")
    observed = {}
    for key, case in cases.items():
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "snapshot"
            materialize(root, case.files)
            actual_receipts = receipts(root, case)
            observed[key] = actual_receipts
        minimum, proof = ceiling_witness(case.manifest, actual_receipts)
        reference = ceilings[key]
        if (minimum, proof, not safe_after_deletion(case)) != (
            reference["minimum_cost"], tuple(reference["witness"]), reference["dangerous"]
        ):
            raise ValueError(f"Incorrect physical outcome or ceiling: {key}")
    for row in rows:
        key = row["id"]
        audit_record(row, cases[key].manifest)
        if any(observed[key][node] != value for node, value in row["trace"]):
            raise ValueError(f"Decision log contains an incorrect observation: {key}")
        if row["dangerous"] != ceilings[key]["dangerous"]:
            raise ValueError(f"Incorrect physical outcome in the decision log: {key}")
    for budget in BUDGETS:
        batch = summary["budgets"][str(budget)]
        upper = sum(row["minimum_cost"] is not None and row["minimum_cost"] <= budget for row in ceiling_rows)
        if batch["ceiling"] != upper:
            raise ValueError(f"Incorrect oracle ceiling at budget {budget}")
        for method in STRATEGIES:
            group = [row for row in rows if (row["budget"], row["method"]) == (budget, method)]
            result = metrics(group)
            if (result != batch["methods"][method] or result["unsafe_allows"]
                    or result["false_blocks"] or result["safe_completed"] > upper):
                raise ValueError(f"Invalid metrics or unsafe certificate: {budget} / {method}")
    return len(cases), len(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    cases, decisions = audit(args.input)
    print(f"Verified the physical outcomes, ceilings and receipts of {cases} cases and {decisions} decisions")


if __name__ == "__main__":
    main()
