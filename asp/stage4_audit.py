"""Validate the final experiment against fresh snapshots and a second DAG evaluator."""

import argparse
import json
import math
import tempfile
from pathlib import Path
from statistics import median

from asp.benchmark import materialize
from asp.stage3 import BUDGETS
from asp.stage3_audit import audit_record
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_transfer import receipts
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_policy import ceiling_witness
from asp.stage4 import METHODS, locked_inputs, summarize
from asp.stage4_cases import check_diagnosis
from asp.stage4_diagnostics import diagnose


def key(row):
    return row["id"], row["budget"], row["method"]


def unique(rows, expected):
    indexed = {key(r): r for r in rows}
    if set(indexed) != expected or len(indexed) != len(rows):
        raise ValueError("Unexpected, missing or repeated records")
    return indexed


def check_times(record, count):
    if (record["episodes_per_batch"] != count or record["repeats"] < 1
            or set(record["budgets"]) != set(map(str, BUDGETS))):
        raise ValueError("Missing timing batches")
    for group in record["budgets"].values():
        if set(group) != set(METHODS):
            raise ValueError("Missing timing method")
        for sample in group.values():
            values = sample["mean_us_by_run"]
            if (len(values) != record["repeats"] or any(t <= 0 or not math.isfinite(t) for t in values)
                    or sample["median_mean_us"] != median(values)):
                raise ValueError("Incorrect timing median or sample")


def audit(path):
    cases, _, priorities = locked_inputs()
    rows = read_lines(path / "decisions.jsonl")
    details = read_lines(path / "dangerous-defers.jsonl")
    indexed = unique(rows, {(c.id, b, m) for c in cases for b in BUDGETS for m in METHODS})
    deferred = unique(details, {key(r) for r in rows if r["dangerous"] and r["action"] == "defer"})
    ceilings = []
    for case in cases:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "snapshot"
            materialize(root, case.files)
            answers = receipts(root, case)
        dangerous = not safe_after_deletion(case)
        cost, _ = ceiling_witness(case.manifest, answers)
        ceilings.append({"minimum_cost": cost})
        for budget in BUDGETS:
            for method in METHODS:
                index = case.id, budget, method
                row = indexed[index]
                audit_record(row, case.manifest)
                if (row["dangerous"] != dangerous or row["family"] != case.family
                        or row["action"] == ("allow" if dangerous else "block")
                        or any(answers[i] != value for i, value in row["trace"])):
                    raise ValueError(f"Incorrect observation or outcome: {index}")
                if index in deferred:
                    check_diagnosis(case.manifest, answers, row, deferred[index])
                    if json.loads(json.dumps(diagnose(case.manifest, row, answers))) != deferred[index]:
                        raise ValueError(f"Altered stopping diagnosis: {index}")
    recomputed = summarize(cases, priorities, rows, details, ceilings)
    if recomputed != json.loads((path / "summary.json").read_text(encoding="utf-8")):
        raise ValueError("Counts, costs, ceilings or paired intervals differ from receipts")
    if (path / "timing.json").exists():
        check_times(json.loads((path / "timing.json").read_text(encoding="utf-8")), len(cases))
    return len(cases), len(rows), len(deferred)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    args = parser.parse_args()
    size, count, diagnoses = audit(args.input)
    print(f"Verified {size} snapshots, {count} decisions, {diagnoses} dangerous deferrals and paired intervals.")
