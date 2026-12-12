"""Paired, fixed-order evaluation on two previously unused graph structures."""

import argparse
import hashlib
import json
import math
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.holdout_audit import audit_pair, summarize
from asp.holdout_data import BUDGET, GRAPHS, ORDER, PER_GRAPH, SEED, holdout_cases
from asp.stage3_data import ROOT, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import conduct, fingerprint, json_file, json_lines
from asp.stage4 import locked_inputs
from asp.stage4_followup import continue_defer

PROTOCOL = "42f60b57e18a10d7dd55faa215e4e629d8d8e9d6"
FILES = ("fixtures.jsonl", "decisions.jsonl", "summary.json")


def verify_design():
    lock = json.loads((ROOT / "docs/holdout-lock.json").read_text(encoding="utf-8"))
    for name, digest in lock.items():
        data = (ROOT / name).read_text(encoding="utf-8").encode()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Pre-registered file changed: {name}")


def check_session(case, session, decision):
    if (session.remaining != BUDGET - decision["cost"] or
            list(session.trace.items()) != decision["trace"]):
        raise ValueError(f"Inconsistent payment for {case.id}")


def episode(case, rates):
    graph = case.manifest
    row = dict(id=case.id, family=case.family, bounds=[])
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "snapshot"
        materialize(root, case.files)
        first = ProbeSession(root, case, BUDGET)
        base = conduct(graph, first.read, BUDGET, "adaptive", rates)
        check_session(case, first, base)
        row["d3"] = base

        def record_bound(state, remaining, price):
            row["bounds"].append(dict(remaining=remaining, minimum=None if math.isinf(price) else price))

        for name, stop in (("control", False), ("early", True)):
            if base["action"] != "defer":
                row[name] = {k: base[k] for k in ("trace", "cost", "action", "witness")}
                continue
            # Reproduce the same paid evidence in private sessions on immutable files.
            session = ProbeSession(root, case, BUDGET)
            for node, answer in base["trace"]:
                if session.read(node) != answer:
                    raise ValueError(f"Changed D3 observation on {case.id}")
            check_session(case, session, base)
            row[name] = continue_defer(graph, rates, session.read, base["trace"], BUDGET,
                                       strategy=ORDER, early_stop=stop,
                                       on_bound=record_bound if stop else None)
            check_session(case, session, row[name])

    # The independent evaluator sees the files only after both decisions are final.
    row["dangerous"] = not safe_after_deletion(case)
    row["difference"] = audit_pair(graph, row)
    return row


def run(output, compare=None):
    verify_design()
    output.mkdir(parents=True, exist_ok=False)
    _, rates, _ = locked_inputs()
    cases = list(holdout_cases())
    ids = [f"holdout-{family}-{i:03d}" for family in GRAPHS for i in range(1, PER_GRAPH + 1)]
    if [case.id for case in cases] != ids:
        raise ValueError("Unexpected holdout cohort")
    (output / "fixtures.jsonl").write_text(encode(cases), encoding="utf-8", newline="\n")
    rows = [episode(case, rates) for case in cases]
    json_lines(output / "decisions.jsonl", rows)
    by_graph = {family: summarize([r for r in rows if r["family"] == family]) for family in GRAPHS}
    total = summarize(rows)
    report = dict(protocol=PROTOCOL, seed=SEED, budget=BUDGET, strategy=ORDER,
                  pairs=PER_GRAPH, fixtures_sha256=fingerprint(cases), by_graph=by_graph, total=total,
                  savings_replicated=total["decision_changes"] == 0 and total["saved_probes"] > 0)
    json_file(output / "summary.json", report)
    print("Graph    snapshots  changed  probes (control -> early)  saved  cost saved")
    for label, stats in [*by_graph.items(), ("total", total)]:
        before = stats["control"]["probes_after_d3"]
        after = stats["early"]["probes_after_d3"]
        print(f'{label:8} {stats["snapshots"]:9} {stats["decision_changes"]:8} {before:11} -> {after:5}'
              f' {stats["saved_probes"]:8} {stats["saved_cost"]:11}')
    if compare is not None:
        for name in FILES:
            if (output / name).read_text(encoding="utf-8") != (compare / name).read_text(encoding="utf-8"):
                raise ValueError(f"Reproduction differs in {name}")
        print("Fixtures, all paired decisions and summary match after LF normalization.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="A new directory")
    parser.add_argument("--compare", type=Path, help="Archived results to check")
    run(**vars(parser.parse_args()))
