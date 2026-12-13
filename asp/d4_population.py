"""Supplementary exact integration over the synthetic reply model, no Monte Carlo.

Only the evaluator knows the generating probabilities. The policy receives
the trained model and a prefix of purchased outcomes on each path.
"""

import argparse
import gc
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from asp.d4_controls import policies
from asp.d4_data import BUDGET, LAYOUTS, PROFILES, REGIMES, calibration, estimate_coupling, profile
from asp.stage3_data import RATES, UNREAD
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import initial_evidence, verdict, witnesses
from asp.stage3_transfer import json_file
from asp.stage4 import locked_inputs

SELECTION = ("D3", "D3+", "D3-pair+", "greedy-pair+", "D4-iid", "D4-h1", "D4-h3", "D4-local", "D4-allow", "D4")


def integrate(policy, pairs, shared, budget):
    graph = policy.graph
    peer = {i: j for a, b in pairs for i, j in ((a, b), (b, a))}
    totals = dict(allow=0., block=0., defer=0., cost=0., off_path=0.)
    proofs = witnesses(graph)

    def visit(state, remaining, probability, tail):
        action, _ = verdict(proofs, state)
        choice = None
        if action == "defer":
            if not tail:
                choice = policy.choose(state, remaining)
            if choice is None and hasattr(policy, "continuation"):
                tail = True
                choice = policy.continuation(state, remaining)
        if choice is None:
            totals[action] += probability
            totals["cost"] += probability * (budget - remaining)
            return
        cost = graph.costs[choice]
        if cost > remaining or state[choice] != UNREAD:
            raise ValueError("Invalid policy path")
        if hasattr(policy, "families"):
            positive, negative = policy.families(state, remaining)
            if all(not m & (1 << choice) for m in positive + negative):
                totals["off_path"] += probability
        # These weights are those of the generator, NOT the learned prior.
        valid, unreadable = RATES[graph.kinds[choice]]
        marginal = (valid * (1 - unreadable), (1 - valid) * (1 - unreadable), unreadable)
        y = state[peer[choice]]
        for reply, weight in zip(OUTCOMES, marginal, strict=True):
            if y != UNREAD:
                weight = shared * (y == reply) + (1 - shared) * weight
            visit(updated(state, choice, reply), remaining - cost, probability * weight, tail)

    visit(initial_evidence(graph), budget, 1., False)
    if abs(totals["allow"] + totals["block"] + totals["defer"] - 1.) > 1e-10:
        raise ValueError("Lost probability mass")
    return totals


def evaluate(arguments):
    regime, family, number, rho, rates, priority = arguments
    graph, pairs = profile(family, number)
    methods = policies(graph, pairs, rho, rates, priority)
    results = {m: integrate(methods[m], pairs, REGIMES[regime][0], BUDGET) for m in SELECTION}
    del methods
    gc.collect()
    return dict(family=family, profile=number, methods=results)


def run(output, workers=4):
    _, rates, priorities = locked_inputs()
    result = {}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for regime in REGIMES:
            rho = estimate_coupling(calibration(regime), rates)
            jobs = [(regime, f, i, rho, rates, priorities[str(BUDGET)]) for f in sorted(LAYOUTS) for i in range(PROFILES)]
            rows = list(pool.map(evaluate, jobs))
            overall = {m: {k: mean(r["methods"][m][k] for r in rows) for k in rows[0]["methods"][m]}
                       for m in SELECTION}
            result[regime] = dict(overall=overall, profiles=rows)
            print(regime, "profiles integrated:", len(rows), flush=True)
    json_file(output, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    run(**vars(parser.parse_args()))
