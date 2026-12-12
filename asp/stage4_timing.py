"""Warm-cache wall time for the unmodified decision loop, excluding the paid response callback."""

import gc
import platform
from statistics import median
from time import perf_counter_ns

from asp.stage3_proof import witnesses
from asp.stage3_transfer import conduct


def replay(manifest, rates, priority, row):
    witnesses(manifest)  # exclude one-off compilation from the policy timer
    trace = iter(row["trace"])
    excluded = 0

    def paid_read(node):
        nonlocal excluded
        start = perf_counter_ns()
        expected, answer = next(trace)
        if node != expected:
            raise ValueError("The timed selector left its paid trajectory")
        excluded += perf_counter_ns() - start
        return answer

    begin = perf_counter_ns()
    actual = conduct(manifest, paid_read, row["budget"], row["method"], rates, priority)
    elapsed = perf_counter_ns() - begin - excluded
    if any(row[key] != value for key, value in actual.items()):
        raise ValueError("Timed replay did not reproduce the original decision")
    return elapsed


def benchmark(cases, rates, priorities, rows, repeats):
    manifests = {c.id: c.manifest for c in cases}
    batches = {}
    for row in rows:
        batches.setdefault((row["budget"], row["method"]), []).append(row)
    samples = {key: [] for key in batches}
    enabled = gc.isenabled()
    try:
        # Selector caches form cycles. Collect between batches, outside measurements.
        gc.disable()
        keys = list(batches)
        for rep in range(repeats):
            for budget, method in keys[rep:] + keys[:rep]:
                group = batches[budget, method]
                total = sum(replay(manifests[r["id"]], rates, priorities[str(budget)], r) for r in group)
                samples[budget, method].append(round(total / (len(group) * 1000), 3))
                gc.collect()
    finally:
        if enabled:
            gc.enable()
    budgets = {}
    for (budget, method), times in samples.items():
        budgets.setdefault(str(budget), {})[method] = dict(mean_us_by_run=times, median_mean_us=median(times))
    return dict(python=platform.python_version(), implementation=platform.python_implementation(),
                system=platform.platform(), processor=platform.processor(), repeats=repeats,
                episodes_per_batch=len(cases), clock="perf_counter_ns", budgets=budgets,
                scope="conduct with warm proof cache, excluding paid callback and all filesystem reads")
