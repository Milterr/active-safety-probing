"""Verify the frozen journals without rerunning the optimization or requiring a network."""

import argparse
import json
from pathlib import Path

from asp.d4_controls import METHODS
from asp.d4_data import BUDGET, REGIMES, assignments, snapshot
from asp.d4_run import LOCK, hashes
from asp.d4_stats import summary
from asp.stage3_audit import audit_record
from asp.stage3_data import FAIL, PASS, UNKNOWN, VERSION, node_path
from asp.stage3_transfer_audit import read_lines
from asp.stage4_cases import possible_job


def verify(case, row):
    """Check receipts and both gate directions directly on the dependency DAG."""
    graph = case.manifest
    real = set(range(1, len(graph.costs) - 1))
    failed = set()
    for i in real:
        data = json.loads(case.files.get(node_path(i), "{}"))
        requires = list(map(list, graph.requirements[i]))
        if data.get("version") != VERSION or data.get("requires") != requires:
            failed.add(i)
    actual = {i: UNKNOWN if i in case.unavailable else FAIL if i in failed else PASS for i in real}
    if row["dangerous"] == possible_job(graph, failed) or set(row["arms"]) != set(METHODS):
        raise ValueError(f"Bad outcome or policy coverage on {case.id}")
    for method, arm in row["arms"].items():
        audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
        if any(actual[i] != y for i, y in arm["trace"]):
            raise ValueError(f"Incorrect observation on {case.id} / {method}")
        paid_ok = {i for i, y in arm["trace"] if y == PASS}
        paid_bad = {i for i, y in arm["trace"] if y == FAIL}
        # Pessimistic and optimistic completions must agree on every certified result.
        allow = possible_job(graph, real - paid_ok)
        block = not possible_job(graph, paid_bad)
        expected = "allow" if allow else "block" if block else "defer"
        if expected != arm["action"]:
            raise ValueError(f"Invalid certificate on {case.id} / {method}")


def audit(directory):
    if hashes() != json.loads(LOCK.read_text(encoding="utf-8")):
        raise ValueError("Frozen experiment sources changed")
    report = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    for regime in REGIMES:
        rows = read_lines(directory / f"{regime}.jsonl")
        for (f, n, i), row in zip(assignments(regime), rows, strict=True):
            case = snapshot(regime, f, n, i)
            if (case.id, f, n) != (row["id"], row["family"], row["profile"]):
                raise ValueError("Unexpected scenario")
            verify(case, row)
        stored = report["regimes"][regime]
        for field, value in summary(rows).items():
            if stored[field] != value:
                raise ValueError(f"Recalculated {field} differs from {regime} summary")
        print(regime, len(rows), "snapshots,", len(rows) * len(METHODS), "decisions verified", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    audit(parser.parse_args().input)
