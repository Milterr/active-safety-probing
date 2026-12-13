"""One locked comparison of D4 under a hard per-snapshot budget. No average cap."""

import argparse
import gc
import hashlib
import json
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import PairModel, D4, play
from asp.d4_compact import CompactD4
from asp.d4_controls import Control
from asp.d4_data import BUDGET, LAYOUTS, calibration, estimate_coupling, profile, rng_for, snapshot
from asp.d4_run import LOCK as OLD_LOCK, hashes
from asp.d4_stats import PRIMARY, MIN_GAIN, SAFE_MARGIN, compare, metrics
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, PASS, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import OUTCOMES, updated
from asp.stage3_proof import nodes, verdict
from asp.stage3_transfer import json_file, json_lines
from asp.stage4 import locked_inputs

COUNT = 16384
PROFILES = range(16, 32)
ARMS = ("D4", PRIMARY, "D3-equal+", "D4-h3", "D3")
LOCK = ROOT / "docs/d4-confirm-lock.json"


def sources():
    files = ("asp/d4_confirm.py", "asp/d4_compact.py", "asp/d4_stats.py", "asp/d4_controls.py",
             "asp/d4.py", "asp/d4_data.py", "asp/d4_run.py", "asp/stage3_data.py",
             "asp/stage3_fixture.py", "asp/stage3_proof.py", "asp/stage3_policy.py",
             "asp/stage4_followup.py", "asp/stage3_audit.py", "asp/stage4.py",
             "docs/d4-confirm-protocol.md")
    return {f: hashlib.sha256((ROOT / f).read_text(encoding="utf-8").encode()).hexdigest() for f in files}


def check_lock():
    if hashes() != json.loads(OLD_LOCK.read_text(encoding="utf-8")):
        raise ValueError("Original D4 lock mismatch")
    if sources() != json.loads(LOCK.read_text(encoding="utf-8")):
        raise ValueError("Confirmation protocol or source changed")


def assignments():
    rng = rng_for("d4/confirm/assignment/1")
    for i in range(COUNT):
        yield rng.choice(sorted(LAYOUTS)), rng.choice(PROFILES), i


def case_for(family, number, i):
    # The legacy schedule ends at 6143. A separate range uses its own file draws.
    return snapshot("shared", family, number, 100000 + i)


class EqualD3(Control):
    """D3-pair+ with D4 rewards. Keep D3's candidate set, leaf and continuation."""

    def _search(self, state, left, depth):
        action, _ = verdict(self.base.proofs, state)
        if action != "defer":
            return (float(action == "allow"), float(action == "block"), 0.), None
        feasible = self.base.calls(state, left)
        if not depth:
            options = [(self.model.chance(m, PASS, state), 0., c) for m, c in feasible]
            return max([(0., 0., 0.)] + options, key=lambda x: (x[0], -x[2])), None
        best = ((0., 0., 0.), None)
        score = (0., 0., 0.)
        for i in sorted({i for m, _ in feasible for i in nodes(m)}):
            price = self.graph.costs[i]
            cost = price
            p = q = 0.
            for y, w in zip(OUTCOMES, self.model.probabilities(i, state), strict=True):
                (a, b, paid), _ = self.search(updated(state, i, y), left - price, depth - 1)
                p += w * a
                q += w * b
                cost += w * paid
            candidate = round(p + q, 12), round(p, 12), -round(cost, 12)
            if candidate > score:
                score, best = candidate, ((p, q, cost), i)
        return best


def policies(model, rates):
    return {"D4": CompactD4(model), PRIMARY: Control(model, rates, PRIMARY, None),
            "D3-equal+": EqualD3(model, rates, PRIMARY, None), "D4-h3": D4(model, depth=3),
            "D3": Control(model, rates, "D3", None)}


def batch(job):
    family, number, ids, rates, rho = job
    graph, pairs = profile(family, number)
    methods = policies(PairModel(graph, rates, pairs, rho), rates)
    rows = []
    digest = hashlib.sha256()
    for i in ids:
        case = case_for(family, number, i)
        digest.update(encode([case]).encode())
        arms = {}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            for name in ARMS:
                session = ProbeSession(root, case, BUDGET)
                arm = play(methods[name], session.read, BUDGET)
                if arm["cost"] != BUDGET - session.remaining or arm["trace"] != list(session.trace.items()):
                    raise ValueError(f"Unpaid or misstated probe on {case.id} / {name}")
                audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
                arms[name] = arm
        danger = not safe_after_deletion(case)
        if any(a["action"] == ("allow" if danger else "block") for a in arms.values()):
            raise ValueError(f"Unsound certificate on {case.id}")
        rows.append(dict(id=case.id, family=family, profile=number, dangerous=danger, arms=arms))
    info = dict(family=family, profile=number, n=len(ids), snapshot_sha256=digest.hexdigest(),
                d4_nonterminal_states=methods["D4"].solve.cache_info().currsize)
    del methods
    gc.collect()
    return rows, info


def report(rows):
    if not rows or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Empty or repeated sample")
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                methods={m: metrics(rows, m) for m in ARMS},
                d4_minus={m: compare(rows, m) for m in ARMS[1:]})


def summary(rows):
    if len(rows) != COUNT:
        raise ValueError("Missing or extra trials")
    result = report(rows)
    effects = result["d4_minus"][PRIMARY]
    d, s = effects["decisive"], effects["safe_completion"]
    clean = all(not (v["unsafe"] or v["false_blocks"]) for v in result["methods"].values())
    significant = clean and d["p_exact"] < .05 and d["ci95"][0] > 0
    passed = significant and d["ci95"][0] > MIN_GAIN and s["ci95"][0] > -SAFE_MARGIN
    return dict(**result, primary=PRIMARY, budget=BUDGET, significant=significant, passes=passed,
                safe_superiority=passed and s["p_exact"] < .05 and s["ci95"][0] > 0,
                by_family={f: report([r for r in rows if r["family"] == f]) for f in sorted(LAYOUTS)})


def run(output, workers=6, compare_to=None):
    check_lock()
    if workers < 1:
        raise ValueError("workers must be positive")
    _, rates, _ = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    groups = defaultdict(list)
    for f, n, i in assignments():
        groups[f, n].append(i)
    jobs = [(f, n, ids, rates, rho) for (f, n), ids in sorted(groups.items())]
    output.mkdir(parents=True, exist_ok=False)
    rows, catalog = [], []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for batch_rows, entry in pool.map(batch, jobs):
            rows.extend(batch_rows)
            catalog.append(entry)
            if len(catalog) % 8 == 0:
                print(len(catalog), "profiles,", len(rows), "snapshots", flush=True)
    rows.sort(key=lambda r: r["id"])
    check_lock()
    result = summary(rows)
    json_lines(output / "decisions.jsonl", rows)
    json_file(output / "summary.json", dict(**result, catalog=catalog, rho=rho, rates=rates,
                                            sha256_lf=sources()))
    if compare_to:
        for name in ("decisions.jsonl", "summary.json"):
            if (output / name).read_text(encoding="utf-8") != (compare_to / name).read_text(encoding="utf-8"):
                raise ValueError(f"Different {name}")
        print("Replicated both files.")
    print("Completed", len(rows), "paired scenarios.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare-to", type=Path)
    parser.add_argument("--workers", type=int, default=6)
    run(**vars(parser.parse_args()))
