"""Separate cost of first planning and reuse on the same public manifest."""

import argparse
import gc
import platform
from collections import defaultdict
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from asp.d4 import D4, PairModel, play
from asp.d4_controls import Control
from asp.d4_data import BUDGET, calibration, estimate_coupling, profile
from asp.d4_stats import PRIMARY
from asp.stage3_transfer import json_file
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs

SELECTED = ("D3", PRIMARY, "D4-h3", "D4")


def time_one(policy, arm):
    replies = iter(arm["trace"])
    excluded = 0

    def read(node):
        nonlocal excluded
        start = perf_counter_ns()
        i, reply = next(replies)
        if i != node:
            raise ValueError("Unexpected query during timing")
        excluded += perf_counter_ns() - start
        return reply

    begin = perf_counter_ns()
    actual = play(policy, read, BUDGET)
    elapsed = perf_counter_ns() - begin - excluded
    if (actual["action"] != arm["action"] or actual["cost"] != arm["cost"]
            or actual["trace"] != list(map(tuple, arm["trace"]))):
        raise ValueError("Replayed strategy differs from archive")
    return elapsed


def run(reference, output):
    _, rates, priorities = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    batches = defaultdict(list)
    for row in read_lines(reference / "shared.jsonl"):
        batches[row["family"], row["profile"]].append(row["arms"])
    result = dict(system=platform.platform(), processor=platform.processor(), python=platform.python_version(),
                  profiles=len(batches), episodes=sum(map(len, batches.values())), methods={})
    for name in SELECTED:
        initial_ms, warm_ns = [], [0, 0, 0]
        for (f, n), group in batches.items():
            graph, pairs = profile(f, n)
            model = PairModel(graph, rates, pairs, rho)
            policy = (D4(model, depth=3 if name == "D4-h3" else None) if name.startswith("D4")
                      else Control(model, rates, name, priorities[str(BUDGET)]))
            initial_ms.append(time_one(policy, group[0][name]) / 1e6)
            # Prime all reachable prefixes used in the measured sample.
            for arms in group:
                time_one(policy, arms[name])
            for i in range(len(warm_ns)):
                warm_ns[i] += sum(time_one(policy, arms[name]) for arms in group)
            del policy
            gc.collect()
        result["methods"][name] = dict(first_ms_by_profile=initial_ms, median_first_ms=median(initial_ms),
                                       warm_batch_ns=warm_ns, median_warm_us=median(warm_ns) / result["episodes"] / 1000)
        print(name, median(initial_ms), result["methods"][name]["median_warm_us"], flush=True)
    json_file(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    run(**vars(parser.parse_args()))
