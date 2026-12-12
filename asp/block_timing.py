"""Time only the optimistic hitting-set calculation on the states actually visited."""

from statistics import median
from time import perf_counter_ns

from asp.stage4_followup import minimum_block_cost


def time_bounds(visits, repeats):
    """Each visit records (public graph, paid state, price) before a possible query."""
    if repeats < 1:
        raise ValueError("Expected at least one timing pass")
    if not visits:
        return {"calls": 0, "batch_ns": [], "median_us_per_call": None}
    for graph, state, expected in visits:
        if minimum_block_cost(graph, state) != expected:
            raise ValueError("Bound differs from the recorded price")
    samples = []
    for _ in range(repeats):
        begin = perf_counter_ns()
        for graph, state, _price in visits:
            minimum_block_cost(graph, state)
        samples.append(perf_counter_ns() - begin)
    return {"calls": len(visits), "batch_ns": samples,
            "median_us_per_call": round(median(samples) / len(visits) / 1000, 3)}
