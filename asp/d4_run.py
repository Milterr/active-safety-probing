"""Paired filesystem test. Run python -m asp.d4_run --help for options."""

import argparse
import gc
import hashlib
import json
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import play
from asp.d4_controls import METHODS, policies
from asp.d4_data import BUDGET, REGIMES, assignments, calibration, estimate_coupling, profile, snapshot
from asp.d4_stats import PRIMARY, summary
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import json_file, json_lines
from asp.stage4 import locked_inputs

SOURCES = ("d4", "d4_controls", "d4_data", "d4_stats", "d4_run", "stage4_followup")
LOCK = ROOT / "docs/d4-lock.json"


def hashes():
    return {f: hashlib.sha256(Path(__file__).with_name(f + ".py").read_text(
        encoding="utf-8").encode()).hexdigest() for f in SOURCES}


def batch(args):
    regime, family, number, ids, rho, rates, priority = args
    graph, pairs = profile(family, number)
    methods = policies(graph, pairs, rho, rates, priority)
    results = []
    digest = hashlib.sha256()
    for index in ids:
        case = snapshot(regime, family, number, index)
        digest.update(encode([case]).encode())
        decisions = {}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            for name in METHODS:
                session = ProbeSession(root, case, BUDGET)
                arm = play(methods[name], session.read, BUDGET)
                if arm["cost"] != BUDGET - session.remaining or arm["trace"] != list(session.trace.items()):
                    raise ValueError(f"Unpaid or misstated probe on {case.id} / {name}")
                audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
                decisions[name] = arm
        # Hidden data never go to policies. Delete only on a fresh isolated copy.
        danger = not safe_after_deletion(case)
        for name, arm in decisions.items():
            if arm["action"] == ("allow" if danger else "block"):
                raise ValueError(f"Incorrect certificate on {case.id} / {name}")
        results.append(dict(id=case.id, family=family, profile=number, dangerous=danger, arms=decisions))
    states = {name: method.value.cache_info().currsize for name, method in methods.items() if name.startswith("D4")}
    del methods
    gc.collect()
    return results, dict(family=family, profile=number, snapshot_sha256=digest.hexdigest(), cached_states=states)


def run(output, workers=4, compare=None):
    if hashes() != json.loads(LOCK.read_text(encoding="utf-8")):
        raise ValueError("Frozen experiment sources changed")
    output.mkdir(parents=True, exist_ok=False)
    _, rates, priorities = locked_inputs()
    result = dict(budget=BUDGET, primary=PRIMARY, rates=rates, regimes={})
    files = ["summary.json"]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for regime, (_, count) in REGIMES.items():
            rho = estimate_coupling(calibration(regime), rates)
            batches = defaultdict(list)
            for family, number, index in assignments(regime):
                batches[family, number].append(index)
            jobs = [(regime, f, p, ids, rho, rates, priorities[str(BUDGET)]) for (f, p), ids in sorted(batches.items())]
            rows, profiles = [], []
            for group, stats in pool.map(batch, jobs):
                rows.extend(group)
                profiles.append(stats)
                if len(profiles) % 8 == 0:
                    print(regime, len(profiles), "profiles,", len(rows), "snapshots", flush=True)
            rows.sort(key=lambda r: r["id"])
            if len(rows) != count:
                raise ValueError("Missing snapshots")
            files.append(regime + ".jsonl")
            json_lines(output / files[-1], rows)
            result["regimes"][regime] = dict(rho=rho, profiles=profiles, **summary(rows))
    json_file(output / "summary.json", result)
    if compare:
        for name in files:
            if (output / name).read_text(encoding="utf-8") != (compare / name).read_text(encoding="utf-8"):
                raise ValueError(f"Reproduction differs in {name}")
        print("Both decision journals and the complete summary match after LF normalization.")
    print(output / "summary.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for outputs")
    parser.add_argument("--compare", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    run(**vars(parser.parse_args()))
