"""Supplementary exact expectations for the locked catalog, without observing its samples."""

import argparse
import gc
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from asp.d4 import PairModel
from asp.d4_compact import CompactD4
from asp.d4_confirm import PROFILES, check_lock
from asp.d4_controls import Control
from asp.d4_data import LAYOUTS, REGIMES, calibration, estimate_coupling, profile
from asp.d4_population import integrate
from asp.d4_stats import PRIMARY
from asp.stage3_data import RATES
from asp.stage3_proof import initial_evidence
from asp.stage3_transfer import json_file
from asp.stage4 import locked_inputs

BUDGETS = (5, 7, 10)


def evaluate(job):
    family, number, rates, rho = job
    g, pairs = profile(family, number)
    model = PairModel(g, rates, pairs, rho)
    candidate = CompactD4(model)
    rival = Control(model, rates, PRIMARY, None)
    # Only the evaluator and the unattainable reference know the generating law.
    share = REGIMES["shared"][0]
    priors = {k: (v * (1 - u), (1 - v) * (1 - u), u) for k, (v, u) in RATES.items()}
    oracle = CompactD4(PairModel(g, priors, pairs, share))
    rows = []
    for budget in BUDGETS:
        d4 = integrate(candidate, pairs, share, budget)
        d3 = integrate(rival, pairs, share, budget)
        a, b, _, _ = oracle.predict(initial_evidence(g), budget)
        if max(1 - d4["defer"], 1 - d3["defer"]) > a + b + 1e-9:
            raise ValueError(f"Unexpected reference violation on {family}-{number}/{budget}")
        rows.append(dict(budget=budget, family=family, profile=number,
                         d4_resolved=1 - d4["defer"], rival_resolved=1 - d3["defer"],
                         delta_pp=100 * (d3["defer"] - d4["defer"]),
                         d4_allow=d4["allow"], rival_allow=d3["allow"],
                         d4_cost=d4["cost"], rival_cost=d3["cost"],
                         known_law_resolved=a+b, gap_pp=100 * (a + b - 1 + d4["defer"])))
    del candidate, rival, oracle
    gc.collect()
    return rows


def aggregate(rows):
    return {k: mean(r[k] for r in rows) for k in rows[0] if k not in ("profile", "family", "budget")}


def run(output, workers=4):
    check_lock()
    _, rates, _ = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    jobs = [(f, n, rates, rho) for f in sorted(LAYOUTS) for n in PROFILES]
    profiles = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for index, batch in enumerate(pool.map(evaluate, jobs), 1):
            profiles.extend(batch)
            if index % 16 == 0:
                print(index, "profiles integrated", flush=True)
    by_budget = {}
    for budget in BUDGETS:
        selected = [r for r in profiles if r["budget"] == budget]
        by_budget[str(budget)] = dict(overall=aggregate(selected), by_family={
            f: aggregate([r for r in selected if r["family"] == f]) for f in sorted(LAYOUTS)})
    json_file(output, dict(by_budget=by_budget, profiles=profiles))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    run(**vars(parser.parse_args()))
