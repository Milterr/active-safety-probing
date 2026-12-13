"""Second, distinct test: cost at prespecified noninferiority margins on new graphs."""

import argparse
import gc
import json
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import PairModel, play
from asp.d4_compact import CompactD4
from asp.d4_controls import Control
from asp.d4_data import BUDGET, calibration, estimate_coupling, rng_for, sample
from asp.d4_price import PricedD4
from asp.d4_stats import PRIMARY, compare, metrics
from asp.stage3_audit import audit_record
from asp.stage3_data import Case, Manifest, ROOT, ROOT_NODE, TARGET, VERSION, node_path
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import json_file, json_lines
from asp.stage4 import locked_inputs

COUNT = 4096
SHARE = .50
# The new test has 18 triples, 9 quadruples, lengths 1/3/4, or 6 quadruples.
GRAPHS = {
    "three-pools": ((),) * 9 + (((0, 1, 2, 3), (0, 4, 5, 6), (0, 7, 8)),),
    "two-keys": ((),) * 9 + (((0, 1), (0, 2), (0, 3, 4, 5), (0, 6, 7, 8)),),
    "tiers": ((), (), (), ((2,),), ((3,),), (), ((5,),), ((6,),), ((7,),), ((0, 1, 4, 8),)),
    "two-of-four": ((), (), (), (), (), ((1,),), ((2,),), ((3,),), ((4,),),
                    tuple((0, *group) for group in combinations((5, 6, 7, 8), 3))),
}
ARMS = ("D4-price", PRIMARY, "D3+", "D3")


def schedule():
    rng = rng_for("shift/assignments/v1")
    for index in range(COUNT):
        yield rng.choice(sorted(GRAPHS)), rng.randrange(8), index


def layout(family, number):
    rng = rng_for(f"shift/layout/{family}/{number}")
    ids = list(range(1, 9))
    rng.shuffle(ids)
    pairs = tuple(zip(ids[::2], ids[1::2]))
    types = ("stable", "standard", "fragile", ("stable", "standard", "fragile")[number % 3])
    kinds = ["target"] + [""] * 8 + ["root"]
    for (a, b), kind in zip(pairs, types, strict=True):
        kinds[a] = kinds[b] = kind
    prices = [1, 1, 1, 1, 2, 2, 2, 3]
    rng.shuffle(prices)
    return Manifest(GRAPHS[family], (0, *prices, 0), tuple(kinds)), pairs


def fixture(family, graph, pairs, index):
    rng = rng_for(f"shift/files/{index}")
    files = {TARGET: json.dumps({"version": VERSION}),
             ROOT_NODE: json.dumps({"requires": graph.requirements[-1]})}
    unavailable = []
    for a, b in pairs:
        for i, (good, unreadable, stale) in zip((a, b), sample(rng, graph.kinds[a], SHARE), strict=True):
            if unreadable:
                unavailable.append(i)
            if good or stale:
                files[node_path(i)] = json.dumps({"version": VERSION if good else VERSION - 1,
                                                  "requires": graph.requirements[i]})
    return Case(f"shift-{index:05d}", family, graph, files, tuple(sorted(unavailable)))


def batch(job):
    family, number, ids, rates, rho, priority, include_d4 = job
    graph, pairs = layout(family, number)
    model = PairModel(graph, rates, pairs, rho)
    methods = {m: Control(model, rates, m, priority) for m in ARMS[1:]}
    methods["D4-price"] = PricedD4(model)
    if include_d4:
        methods["D4"] = CompactD4(model)
    rows = []
    for index in ids:
        case = fixture(family, graph, pairs, index)
        arms = {}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            for name in (*ARMS, "D4") if include_d4 else ARMS:
                session = ProbeSession(root, case, BUDGET)
                arm = play(methods[name], session.read, BUDGET)
                if arm["trace"] != list(session.trace.items()) or arm["cost"] != BUDGET - session.remaining:
                    raise ValueError(f"Incorrect charges on {case.id}")
                audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
                arms[name] = arm
        danger = not safe_after_deletion(case)
        if any(a["action"] == ("allow" if danger else "block") for a in arms.values()):
            raise ValueError(f"Unsound decision on {case.id}")
        rows.append(dict(id=case.id, family=family, profile=number, dangerous=danger, arms=arms))
    del methods
    gc.collect()
    return rows


def report(rows):
    # The common paired estimator always calls its first input "D4".
    paired = [dict(r, arms={**r["arms"], "D4": r["arms"]["D4-price"]}) for r in rows]
    contrasts = {name: compare(paired, name) for name in ARMS[1:]}
    primary = contrasts[PRIMARY]
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                methods={m: metrics(rows, m) for m in ARMS}, price_minus=contrasts,
                passes=(primary["cost"]["ci95"][1] < -.10 and primary["decisive"]["ci95"][0] > -1.
                        and primary["safe_completion"]["ci95"][0] > -1.
                        and all(r["arms"]["D4-price"]["action"] != ("allow" if r["dangerous"] else "block")
                                for r in rows)))


def native_report(rows):
    """Retrospective comparison, distinct from the original price protocol."""
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                methods={m: metrics(rows, m) for m in (*ARMS, "D4")},
                d4_minus={name: compare(rows, name) for name in ARMS})


def check_archive(rows):
    # Only the evaluator reads these old decisions, after every policy has run.
    with (ROOT / "results/d4-shift/decisions.jsonl").open(encoding="utf-8") as archive:
        for record, line in zip(rows, archive, strict=True):
            original = dict(record, arms={m: record["arms"][m] for m in ARMS})
            if json.loads(json.dumps(original)) != json.loads(line):
                raise ValueError(f"Original trial changed on {record['id']}")


def run(output, workers=4, compare_to=None, include_d4=False):
    output.mkdir(parents=True, exist_ok=False)
    _, rates, priorities = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    jobs = defaultdict(list)
    for f, n, index in schedule():
        jobs[f, n].append(index)
    rows = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for batch_rows in pool.map(batch, [(f, n, ids, rates, rho, priorities[str(BUDGET)], include_d4)
                                           for (f, n), ids in sorted(jobs.items())]):
            rows.extend(batch_rows)
            print(len(rows), "snapshots", flush=True)
    if len(rows) != COUNT or len({r["id"] for r in rows}) != COUNT:
        raise ValueError("Invalid sample")
    rows.sort(key=lambda r: r["id"])
    if include_d4:
        check_archive(rows)
    summarize = native_report if include_d4 else report
    json_lines(output / "decisions.jsonl", rows)
    json_file(output / "summary.json", dict(**summarize(rows), rho_train=rho, rho_test=SHARE, budget=BUDGET,
              by_family={f: summarize([r for r in rows if r["family"] == f]) for f in GRAPHS}))
    if compare_to:
        for f in ("decisions.jsonl", "summary.json"):
            if (output / f).read_text(encoding="utf-8") != (compare_to / f).read_text(encoding="utf-8"):
                raise ValueError(f"Mismatch in {f}")
        print("Replicated both files.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare-to", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--include-d4", action="store_true",
                        help="also run standard D4 and check all four original arms against the archive")
    run(**vars(parser.parse_args()))
