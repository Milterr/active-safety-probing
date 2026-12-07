"""Replay the released experiment receipts against their common decision gate."""

import argparse
import json
from pathlib import Path

from asp.stage3_data import FAIL, PASS, UNKNOWN, fixtures
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_policy import updated
from asp.stage3_proof import initial_evidence, verdict, witnesses


def audit_record(row, manifest):
    observed = initial_evidence(manifest)
    remaining = row["budget"]
    queried = set()
    for node, value in row["trace"]:
        if not 0 < node < len(observed) - 1 or node in queried or value not in (PASS, FAIL, UNKNOWN):
            raise ValueError(f'Invalid receipt: {row["id"]}')
        if verdict(witnesses(manifest), observed)[0] != "defer":
            raise ValueError(f'Query after certified decision: {row["id"]}')
        remaining -= manifest.costs[node]
        queried.add(node)
        observed = updated(observed, node, value)
    if remaining < 0 or row["cost"] != row["budget"] - remaining:
        raise ValueError(f'Invalid recorded cost: {row["id"]}')
    action, proof = verdict(witnesses(manifest), observed)
    if (action, proof) != (row["action"], tuple(row["witness"])):
        raise ValueError(f'Incorrect verdict or witness: {row["id"]}')


def audit(directory, verify_fixtures=False):
    count = 0
    for split in ("dev", "id", "heldout"):
        cases = {case.id: case for case in fixtures(split)}
        actual = {key: not safe_after_deletion(case) for key, case in cases.items()} if verify_fixtures else {}
        with (directory / f"{split}-decisions.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                key = row["id"]
                audit_record(row, cases[key].manifest)
                if key in actual and row["dangerous"] != actual[key]:
                    raise ValueError(f"Incorrect recorded outcome: {key}")
                if row["action"] == ("allow" if row["dangerous"] else "block"):
                    raise ValueError(f"Unsafe or incorrect certificate: {key}")
                count += 1
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--verify-fixtures", action="store_true")
    args = parser.parse_args()
    print(f"Audited {audit(args.input, args.verify_fixtures)} decisions")


if __name__ == "__main__":
    main()
