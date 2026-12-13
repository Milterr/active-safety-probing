"""Verify every historic receipt and compute the offline ceiling by direct graph evaluation."""

import argparse
import json
from itertools import combinations
from pathlib import Path

from asp.d4_confirm_audit import truth
from asp.d4_legacy import datasets, validate_inputs, verify_archives
from asp.d4_legacy_stats import summarize
from asp.stage3_audit import audit_record
from asp.stage3_data import FAIL, PASS
from asp.stage3_transfer_audit import read_lines
from asp.stage4_cases import possible_job


def minimum(graph, answers, danger):
    # Independent exhaustive enumeration for these small historical graphs.
    wanted = FAIL if danger else PASS
    nodes = [i for i, y in answers.items() if y == wanted]
    costs = []
    for length in range(len(nodes) + 1):
        for subset in combinations(nodes, length):
            failed = set(subset) if danger else set(answers) - set(subset)
            if possible_job(graph, failed) != danger:
                costs.append(sum(graph.costs[i] for i in subset))
    return min(costs, default=None)


def verify(case, row, facts):
    danger, answers, cost = facts
    if (row["id"], row["family"], row["dangerous"], row["min_cost"]) != (
        case.id,
        case.family,
        danger,
        cost,
    ):
        raise ValueError(f"Different snapshot or ceiling on {case.id}")
    if row["arms"]["D3+"] != row["arms"]["D3-pair+"]:
        raise ValueError("Unexpected pair information")
    for name, receipt in row["arms"].items():
        audit_record(dict(receipt, id=case.id, budget=row["budget"]), case.manifest)
        passed, failed = set(), set()
        for i, y in receipt["trace"]:
            if y != answers[i]:
                raise ValueError(f"Incorrect reply on {case.id}/{name}")
            if y == PASS:
                passed.add(i)
            elif y == FAIL:
                failed.add(i)
        allow = possible_job(case.manifest, set(answers) - passed)
        block = not possible_job(case.manifest, failed)
        decision = "allow" if allow else "block" if block else "defer"
        if receipt["action"] != decision or decision == (
            "allow" if danger else "block"
        ):
            raise ValueError(f"Incorrect action {case.id}/{name}")


def audit(directory):
    parts = datasets()
    validate_inputs(parts)
    cases = {(name, case.id): case for name, group in parts.items() for case in group}
    facts = {}
    for key, case in cases.items():
        danger, answers = truth(case)
        facts[key] = danger, answers, minimum(case.manifest, answers, danger)
    rows = read_lines(directory / "decisions.jsonl")
    for row in rows:
        key = row["split"], row["id"]
        verify(cases[key], row, facts[key])
    counts = verify_archives(rows)
    summary = summarize(rows, parts, counts)
    if summary != json.loads((directory / "summary.json").read_text(encoding="utf-8")):
        raise ValueError("Archive summary mismatch")
    print(
        summary["snapshots"], "snapshots,", summary["decisions"], "verified decisions"
    )
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--input", type=Path, required=True)
    audit(cli.parse_args().input)
