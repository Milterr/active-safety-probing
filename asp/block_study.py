"""Reproduce the two-by-two continuation study from synthetic files."""

import argparse
import gc
import json
import math
import platform
import tempfile
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from asp.benchmark import materialize
from asp.block_stats import ARMS, METHODS, REPLICATES, SEED, summarize
from asp.block_timing import time_bounds
from asp.stage3 import PRIMARY
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import conduct, fingerprint, json_file, json_lines
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs
from asp.stage4_followup import continue_defer
from asp.stage4_followup_data import new_cases
from asp.stage4_timing import replay

REFERENCE = ROOT / "results/stage4-followup"
FILES = ("exploratory.jsonl", "new.jsonl", "summary.json")


def episode(case, rates, visits):
    graph = case.manifest
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "snapshot"
        materialize(root, case.files)
        first = ProbeSession(root, case, PRIMARY)
        base = conduct(graph, first.read, PRIMARY, "adaptive", rates)
        if base["trace"] != list(first.trace.items()) or base["cost"] != PRIMARY - first.remaining:
            raise ValueError(f"Unpaid D3 observation on {case.id}")
        arms = {"d3": base}
        bounds = {}
        for name, (strategy, early) in ARMS.items():
            if base["action"] != "defer":
                arms[name] = {k: base[k] for k in ("action", "trace", "witness", "cost")}
                continue
            # Reproduce the same paid prefix in a private session for every arm.
            session = ProbeSession(root, case, PRIMARY)
            for node, value in base["trace"]:
                if session.read(node) != value:
                    raise ValueError(f"Snapshot changed during replay on {case.id}")
            checks = []

            def record(state, remaining, price):
                visits[name].append((graph, state, price))
                checks.append({"remaining": remaining, "minimum": None if math.isinf(price) else price})

            result = continue_defer(graph, rates, session.read, base["trace"], PRIMARY,
                                    strategy=strategy, early_stop=early, on_bound=record)
            if result["trace"] != list(session.trace.items()) or result["cost"] != PRIMARY - session.remaining:
                raise ValueError(f"Unpaid observation on {case.id}, {name}")
            arms[name] = result
            if early:
                bounds[name] = checks
                original = arms[strategy]
                if result["trace"] != original["trace"][:len(result["trace"])]:
                    raise ValueError("Stopping changed the order of probes")
                if (original["action"] == "block") != (result["action"] == "block"):
                    raise ValueError("Stopping changed a certified block")

    # Only now does the evaluator create an independent snapshot and try the deletion.
    dangerous = not safe_after_deletion(case)
    for arm in arms.values():
        audit_record(dict(arm, id=case.id, budget=PRIMARY), graph)
        if arm["action"] == ("allow" if dangerous else "block"):
            raise ValueError(f"Incorrect certificate on {case.id}")
    return dict(id=case.id, family=case.family, dangerous=dangerous, arms=arms, bounds=bounds)


def check_reference(group, cases, rows):
    if group == "new" and encode(cases) != (REFERENCE / "new-fixtures.jsonl").read_text(encoding="utf-8"):
        raise ValueError("The follow-up snapshots changed")
    old = [dict(id=r["id"], family=r["family"], dangerous=r["dangerous"],
                base=r["arms"]["d3"], final=r["arms"]["expected"]) for r in rows]
    if json.loads(json.dumps(old)) != read_lines(REFERENCE / f"{group}.jsonl"):
        raise ValueError(f"Different D3 or expected-coverage trajectory in {group}")


def timed_continuation(graph, rates, row, name):
    base = row["arms"]["d3"]
    if base["action"] != "defer":
        return 0
    expected = row["arms"][name]
    strategy, early = ARMS[name]
    answers = iter(expected["trace"][len(base["trace"]):])
    excluded = 0

    def read(node):
        nonlocal excluded
        start = perf_counter_ns()
        i, value = next(answers)
        if i != node:
            raise ValueError("Replay diverged")
        excluded += perf_counter_ns() - start
        return value

    start = perf_counter_ns()
    actual = continue_defer(graph, rates, read, base["trace"], PRIMARY,
                            strategy=strategy, early_stop=early)
    elapsed = perf_counter_ns() - start - excluded
    if actual != expected:
        raise ValueError("Timing replay changed an outcome")
    return elapsed


def benchmark(cases, rates, rows, visits, repeats):
    """Replay only the purchased observations. D3 is common to all arms."""
    pairs = [(case.manifest, row) for case, row in zip(cases, rows, strict=True)]
    batches = {m: [] for m in METHODS}
    enabled = gc.isenabled()
    try:
        gc.disable()
        for rep in range(repeats):
            shift = rep % len(METHODS)
            for method in METHODS[shift:] + METHODS[:shift]:
                gc.collect()
                if method == "d3":
                    duration = sum(replay(g, rates, None, r["arms"]["d3"]) for g, r in pairs)
                else:
                    duration = sum(timed_continuation(g, rates, r, method) for g, r in pairs)
                batches[method].append(duration)
    finally:
        if enabled:
            gc.enable()
    per_case = {name: median(samples) / len(rows) / 1000 for name, samples in batches.items()}
    return {
        "n": len(rows),
        "d3_us_per_case": round(per_case["d3"], 3),
        "batch_ns": batches,
        "continuation_us_per_case": {m: round(per_case[m], 3) for m in ARMS},
        "combined_us_per_case": {m: round(per_case["d3"] + (0 if m == "d3" else per_case[m]), 3)
                                 for m in METHODS},
        "bound_only": {m: time_bounds(v, repeats) for m, v in visits.items()},
    }


def run(output, repeats=7, compare=None):
    if repeats < 1:
        raise ValueError("At least one timing pass is required")
    output.mkdir(parents=True, exist_ok=False)
    known, rates, _ = locked_inputs()
    summary = dict(budget=PRIMARY, bootstrap_replicates=REPLICATES, seed=SEED)
    timing = dict(python=platform.python_version(), system=platform.platform(), processor=platform.processor(),
                  repeats=repeats, clock="perf_counter_ns",
                  scope="D3 and continuation timed separately with in-memory paid answers. "
                        "Combined time adds medians. Bound-only time is a separate replay, not added.")
    for group, cases in (("exploratory", known), ("new", list(new_cases()))):
        visits = {m: [] for m, (_, early) in ARMS.items() if early}
        rows = [episode(case, rates, visits) for case in cases]
        check_reference(group, cases, rows)
        json_lines(output / f"{group}.jsonl", rows)
        summary[group] = dict(sha256=fingerprint(cases), **summarize(rows))
        timing[group] = benchmark(cases, rates, rows, visits, repeats)
        for name, stats in summary[group]["overall"]["methods"].items():
            print(group, name, stats["extra_blocks"], "additional blocks for", stats["extra_cost"], flush=True)
    json_file(output / "summary.json", summary)
    json_file(output / "timing.json", timing)
    if compare:
        for name in FILES:
            if (output / name).read_text(encoding="utf-8") != (compare / name).read_text(encoding="utf-8"):
                raise ValueError(f"Reproduction differs in {name}")
        print("Both journals and all paired estimates match after LF normalization.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--compare", type=Path, help="Compare deterministic results against this directory")
    run(**vars(parser.parse_args()))
