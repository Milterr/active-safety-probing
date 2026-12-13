"""Independent DAG, charges, exact decision replay and offline certificate ceilings."""

import argparse
import gc
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from asp.d4 import PairModel, D4, play
from asp.d4_confirm import (ARMS, BUDGET, assignments, case_for, check_lock, policies, sources, summary)
from asp.d4_data import calibration, estimate_coupling, profile
from asp.stage3_audit import audit_record
from asp.stage3_data import FAIL, PASS, UNKNOWN, VERSION, encode, node_path
from asp.stage3_fixture import ROOT_NODE, TARGET
from asp.stage3_transfer import json_file
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_policy import ceiling_witness
from asp.stage4 import locked_inputs
from asp.stage4_cases import optimum, possible_job


def truth(case):
    graph = case.manifest
    real = set(range(1, len(graph.costs) - 1))
    failed = set()
    for i in real:
        data = json.loads(case.files.get(node_path(i), "{}"))
        if data.get("version") != VERSION or data.get("requires") != list(map(list, graph.requirements[i])):
            failed.add(i)
    if TARGET not in case.files or json.loads(case.files[ROOT_NODE]) != {
            "requires": list(map(list, graph.requirements[-1]))}:
        raise ValueError(f"Untrusted manifest in {case.id}")
    answers = {i: UNKNOWN if i in case.unavailable else FAIL if i in failed else PASS for i in real}
    return not possible_job(graph, failed), answers


def verify(case, row, methods):
    graph = case.manifest
    danger, answers = truth(case)
    if row["dangerous"] != danger or set(row["arms"]) != set(ARMS):
        raise ValueError(f"Coverage or label changed for {case.id}")
    for name, policy in methods.items():
        arm = row["arms"]["D4" if name == "original-D4" else name]
        audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
        pos = {i for i, value in arm["trace"] if value == PASS}
        neg = {i for i, value in arm["trace"] if value == FAIL}
        allowed = possible_job(graph, set(answers) - pos)
        blocked = not possible_job(graph, neg)
        expected = "allow" if allowed else "block" if blocked else "defer"
        if arm["action"] != expected or arm["action"] == ("allow" if danger else "block"):
            raise ValueError(f"Bad certificate for {case.id}/{name}")
        # The policy receives a single selected answer at a time, never the truth table.
        result = play(policy, answers.__getitem__, BUDGET)
        if json.loads(json.dumps(result)) != arm:
            raise ValueError(f"Different trajectory for {case.id}/{name}")
    cost, _ = optimum(graph, answers, {}) if danger else ceiling_witness(graph, answers)
    return ("unavailable" if cost is None else "over_limit" if cost > BUDGET
            else "attainable_block" if danger else "attainable_allow")


def batch(job):
    family, number, items, rates, rho = job
    graph, pairs = profile(family, number)
    model = PairModel(graph, rates, pairs, rho)
    methods = policies(model, rates)
    methods["original-D4"] = D4(model)
    digest = hashlib.sha256()
    ceilings, prices, max_paid = Counter(), Counter(), Counter()
    for i, row in items:
        case = case_for(family, number, i)
        digest.update(encode([case]).encode())
        ceilings[verify(case, row, methods)] += 1
        for name, arm in row["arms"].items():
            prices[name] += arm["cost"]
            max_paid[name] = max(max_paid[name], arm["cost"])
    item = dict(family=family, profile=number, n=len(items), snapshot_sha256=digest.hexdigest(),
                d4_nonterminal_states=methods["D4"].solve.cache_info().currsize)
    del methods
    gc.collect()
    return item, ceilings, prices, max_paid


def audit(directory, workers=6, output=None):
    check_lock()
    _, rates, _ = locked_inputs()
    rho = estimate_coupling(calibration("shared"), rates)
    rows = read_lines(directory / "decisions.jsonl")
    stored = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    groups = defaultdict(list)
    for (f, n, i), row in zip(assignments(), rows, strict=True):
        if (row["id"], row["family"], row["profile"]) != (f"shared-{100000+i}", f, n):
            raise ValueError("Unexpected snapshot assignment")
        groups[f, n].append((i, row))
    jobs = [(f, n, items, rates, rho) for (f, n), items in sorted(groups.items())]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        catalog, ceilings, totals, peaks = [], Counter(), Counter(), Counter()
        for item, counts, paid, max_paid in pool.map(batch, jobs):
            catalog.append(item)
            ceilings.update(counts)
            totals.update(paid)
            peaks |= max_paid
    expected = dict(**summary(rows), catalog=catalog, rho=rho, rates=rates, sha256_lf=sources())
    if stored != json.loads(json.dumps(expected)):
        raise ValueError("Recomputed summary differs from archive")
    proof = dict(n=len(rows), replayed=len(rows)*len(ARMS), original_d4_trace_matches=len(rows),
                 compared_summary=True, ceilings=ceilings, total_cost=totals, maximum_cost=peaks)
    if output is not None:
        json_file(output, proof)
    elif (directory / "audit.json").exists():
        if json.loads((directory / "audit.json").read_text(encoding="utf-8")) != proof:
            raise ValueError("Different audit results")
    print(json.dumps(proof, sort_keys=True))
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    audit(args.input, args.workers, args.output)
