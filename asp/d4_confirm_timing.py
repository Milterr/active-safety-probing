"""Descriptive single-process timings, separate from the paid observation budget."""

import argparse
import gc
import platform
from collections import defaultdict
from pathlib import Path
from statistics import median

from asp.d4 import PairModel, D4
from asp.d4_compact import CompactD4
from asp.d4_confirm import BUDGET, COUNT, check_lock
from asp.d4_controls import Control
from asp.d4_data import calibration, estimate_coupling, profile
from asp.d4_stats import PRIMARY
from asp.d4_timing import time_one
from asp.stage3_transfer import json_file
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs


def run(directory, output):
    check_lock()
    _, rates, _ = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    batches = defaultdict(list)
    for row in read_lines(directory / "decisions.jsonl"):
        batches[row["family"], row["profile"]].append(row["arms"])
    if sum(map(len, batches.values())) != COUNT:
        raise ValueError("Incomplete records")
    data = defaultdict(list)
    for idx, ((family, number), group) in enumerate(sorted(batches.items())):
        graph, pairs = profile(family, number)
        model = PairModel(graph, rates, pairs, rho)
        order = ["D4", "original-D4", PRIMARY]
        for m in order[idx % 3:] + order[:idx % 3]:
            policy = (Control(model, rates, PRIMARY, None) if m == PRIMARY
                      else D4(model) if m == "original-D4" else CompactD4(model))
            arm = PRIMARY if m == PRIMARY else "D4"
            cold_ms = time_one(policy, group[0][arm]) / 1e6
            for record in group:
                time_one(policy, record[arm])
            warm_ns = [sum(time_one(policy, record[arm]) for record in group) for _ in range(3)]
            data[m].append(dict(family=family, profile=number, first_ms=cold_ms, warm_ns=warm_ns))
            del policy
            gc.collect()
        if (idx + 1) % 32 == 0:
            print(idx + 1, "layouts timed", flush=True)
    stats = {k: dict(median_first_ms=median(v["first_ms"] for v in rows),
                     median_warm_us=median(sum(v["warm_ns"][i] for v in rows)
                                           for i in range(3)) / (1000 * COUNT))
             for k, rows in data.items()}
    json_file(output, dict(platform=platform.platform(), python=platform.python_version(),
                           cpu=platform.processor(), summary=stats, raw=data))
    print(stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.input, args.output)
