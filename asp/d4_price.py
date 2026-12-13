"""Exploratory: D4 with the existing D3 price penalty on the same snapshots."""

import argparse
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import D4, PairModel, play
from asp.d4_data import BUDGET, REGIMES, calibration, estimate_coupling, profile, snapshot
from asp.d4_population import integrate
from asp.d4_stats import PRIMARY, compare, metrics
from asp.stage3_audit import audit_record
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import DEFAULT_PRICE
from asp.stage3_transfer import json_file, json_lines
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs


class PricedD4(D4):
    def _score(self, p, q, cost):
        return round(p + q - DEFAULT_PRICE * cost, 12), round(p, 12), -round(cost, 12)


def evaluate(job):
    regime, family, number, ids, rho, rates = job
    graph, pairs = profile(family, number)
    model = PricedD4(PairModel(graph, rates, pairs, rho))
    rows = []
    for index in ids:
        case = snapshot(regime, family, number, index)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            session = ProbeSession(root, case, BUDGET)
            result = play(model, session.read, BUDGET)
            if result["trace"] != list(session.trace.items()) or BUDGET - result["cost"] != session.remaining:
                raise ValueError("Invalid payment")
        audit_record(dict(result, id=case.id, budget=BUDGET), graph)
        dangerous = not safe_after_deletion(case)
        if result["action"] == ("allow" if dangerous else "block"):
            raise ValueError("Unsound certificate")
        rows.append(dict(id=case.id, dangerous=dangerous, **result))
    exact = integrate(model, pairs, REGIMES[regime][0], BUDGET)
    return rows, exact


def run(reference, output, workers=4):
    from collections import defaultdict
    from statistics import mean

    output.mkdir(parents=True, exist_ok=False)
    _, rates, _ = locked_inputs()
    result = dict(price=DEFAULT_PRICE, exploratory=True)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for regime in REGIMES:
            rho = estimate_coupling(calibration(regime), rates)
            original = read_lines(reference / (regime + ".jsonl"))
            jobs = defaultdict(list)
            for i, row in enumerate(original):
                jobs[row["family"], row["profile"]].append(i)
            fresh, integrated = [], []
            for group, expected in pool.map(evaluate, [(regime, f, n, ids, rho, rates)
                                                       for (f, n), ids in sorted(jobs.items())]):
                fresh.extend(group)
                integrated.append(expected)
            fresh.sort(key=lambda r: r["id"])
            json_lines(output / (regime + ".jsonl"), fresh)
            for old, new in zip(original, fresh, strict=True):
                if (old["id"], old["dangerous"]) != (new["id"], new["dangerous"]):
                    raise ValueError("Different snapshots")
                old["arms"]["unpriced"] = old["arms"]["D4"]
                old["arms"]["D4"] = new
            result[regime] = dict(metrics=metrics(original, "D4"),
                                  versus={m: compare(original, m) for m in (PRIMARY, "D3+", "unpriced")},
                                  population={k: mean(v[k] for v in integrated) for k in integrated[0]})
            print(regime, result[regime]["metrics"], flush=True)
    json_file(output / "summary.json", result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4)
    run(**vars(parser.parse_args()))
