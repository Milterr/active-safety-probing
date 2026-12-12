"""Reproduce the five-policy comparison with the frozen stage-three inputs."""

import argparse
import json
import tempfile
from collections import Counter
from pathlib import Path
from statistics import mean

from asp.benchmark import materialize
from asp.stage3 import BUDGETS, PRIMARY, metrics, training_observations
from asp.stage3_data import ROOT, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import fit_probabilities
from asp.stage3_transfer import (STRATEGIES, calibration_parts, conduct, fingerprint, json_file,
                                 json_lines, paired_report, receipts, sources)
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import ceiling_witness
from asp.stage4_diagnostics import GROUPS, diagnose

ARCHIVE = ROOT / "results/stage3-transfer"
METHODS = STRATEGIES + ("greedy",)
DETERMINISTIC = ("summary.json", "decisions.jsonl", "dangerous-defers.jsonl")


def locked_inputs():
    protocol = json.loads((ARCHIVE / "protocol.json").read_text(encoding="utf-8"))
    train, dev = calibration_parts()
    test = list(transfer_cases("test"))
    if (sources() != protocol["source_sha256_lf"] or fingerprint(train) != protocol["train_sha256"]
            or fingerprint(dev) != protocol["dev_sha256"] or list(BUDGETS) != protocol["budgets"]
            or PRIMARY != protocol["primary_budget"]
            or encode(test) != (ARCHIVE / "fixtures.jsonl").read_text(encoding="utf-8")):
        raise ValueError("Frozen sources or data changed")
    for budget, scores in protocol["dev_scores"].items():
        winner = min(scores, key=lambda p: (-scores[p]["completed"], scores[p]["cost"], p))
        if protocol["fixed_priorities"][budget] != winner:
            raise ValueError("Priority differs from the original dev tie-break")
    rates = fit_probabilities(training_observations(train))
    return test, rates, protocol["fixed_priorities"]


def experiment(cases, rates, priorities):
    rows, diagnostics, ceilings = [], [], []
    for case in cases:
        episodes = []
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "snapshot"
            materialize(root, case.files)
            for budget in BUDGETS:
                for method in METHODS:
                    session = ProbeSession(root, case, budget)
                    row = conduct(case.manifest, session.read, budget, method, rates, priorities[str(budget)])
                    if row["cost"] != budget - session.remaining or row["trace"] != list(session.trace.items()):
                        raise RuntimeError(f"Incorrect paid trace on {case.id}")
                    episodes.append(row)
            # All online decisions on this case are final before the full read.
            answers = receipts(root, case)
        dangerous = not safe_after_deletion(case)
        cost, proof = ceiling_witness(case.manifest, answers)
        ceilings.append(dict(id=case.id, family=case.family, dangerous=dangerous, minimum_cost=cost, witness=proof))
        for episode in episodes:
            row = dict(episode, id=case.id, family=case.family, dangerous=dangerous)
            if (row["action"] == ("allow" if dangerous else "block") or
                    (row["action"] == "allow" and (cost is None or cost > row["cost"]))):
                raise RuntimeError(f"Inconsistent certificate on {case.id}")
            rows.append(row)
            if dangerous and row["action"] == "defer":
                diagnostics.append(diagnose(case.manifest, row, answers))
    return rows, diagnostics, ceilings


def method_metrics(rows, diagnostics):
    counts = Counter(d["group"] for d in diagnostics)
    stops = Counter(d["stop"] for d in diagnostics)
    measured = metrics(rows)
    blocks = sum(r["dangerous"] and r["action"] == "block" for r in rows)
    if blocks + len(diagnostics) + measured["unsafe_allows"] != measured["dangerous"]:
        raise ValueError("Incomplete accounting of dangerous cases")
    return dict(measured, certified_blocks=blocks, dangerous_defers=len(diagnostics),
                safe_defers=measured["defers"] - len(diagnostics),
                mean_probes=round(mean(len(r["trace"]) for r in rows), 6),
                reasons={key: counts[key] for key in GROUPS}, stops=dict(stops))


def summarize(cases, priorities, rows, details, ceilings):
    result = dict(primary_budget=PRIMARY, test_sha256=fingerprint(cases), n=len(cases),
                  fixed_priorities=priorities, budgets={})
    for budget in BUDGETS:
        batch = [r for r in rows if r["budget"] == budget]
        result["budgets"][str(budget)] = {
            "ceiling": sum(c["minimum_cost"] is not None and c["minimum_cost"] <= budget for c in ceilings),
            "methods": {m: method_metrics([r for r in batch if r["method"] == m],
                                          [d for d in details if d["method"] == m and d["budget"] == budget])
                        for m in METHODS},
            "paired": {m: paired_report(batch, m) for m in METHODS if m != "adaptive"},
        }
    return result


def compare_files(output, reference):
    # Text reads normalize CRLF on Windows clones.
    for name in DETERMINISTIC:
        if (output / name).read_text(encoding="utf-8") != (reference / name).read_text(encoding="utf-8"):
            raise ValueError(f"Reproduction differs in {name}")
    print("All three deterministic files match after LF normalization.")


def run(output, repeats=0, compare=None):
    output.mkdir(parents=True, exist_ok=False)
    cases, rates, priorities = locked_inputs()
    rows, details, ceilings = experiment(cases, rates, priorities)
    # Compare against past results only after every new decision has been recorded.
    previous = [r for r in rows if r["method"] in STRATEGIES]
    for name, entries in (("decisions", previous), ("ceiling", ceilings)):
        saved = (ARCHIVE / (name + ".jsonl")).read_text(encoding="utf-8").splitlines()
        if [json.loads(line) for line in saved] != json.loads(json.dumps(entries)):
            raise ValueError(f"Frozen {name} no longer reproduce")
    print(f"Matched {len(previous)} previous decisions and {len(ceilings)} ceilings.", flush=True)
    json_lines(output / "decisions.jsonl", rows)
    json_lines(output / "dangerous-defers.jsonl", details)
    report = summarize(cases, priorities, rows, details, ceilings)
    json_file(output / "summary.json", report)
    print(f"Recorded {len(rows)} decisions, including {len(details)} dangerous deferrals.", flush=True)
    if compare:
        compare_files(output, compare)
    if repeats:
        from asp.stage4_timing import benchmark
        json_file(output / "timing.json", benchmark(cases, rates, priorities, rows, repeats))
        print(f"Completed {repeats} timing repetitions per method and budget.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for this run")
    parser.add_argument("--compare", type=Path, help="Reference directory for the three deterministic files")
    parser.add_argument("--repeats", type=int, default=0, help="Optional CPU timing passes per method and budget")
    args = parser.parse_args()
    if args.repeats < 0:
        parser.error("--repeats must be nonnegative")
    run(args.output, args.repeats, args.compare)
