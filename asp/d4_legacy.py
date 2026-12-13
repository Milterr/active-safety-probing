"""Paired D3/D4 replay of the archived stage-three and stage-four filesystem designs."""

import argparse
import gc
import json
import tempfile
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import D4, PairModel, play
from asp.d4_compact import CompactD4
from asp.d4_confirm import policies
from asp.d4_controls import Control
from asp.holdout_data import holdout_cases
from asp.stage3 import ABLATIONS, BUDGETS, PRIMARY, episode, training_observations
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, encode, fixtures
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_policy import (
    DEFAULT_BLOCK,
    DEFAULT_DEPTH,
    DEFAULT_PRICE,
    fit_probabilities,
)
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer import conduct, fingerprint, json_file, json_lines, receipts
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import PRIORITIES, ceiling_witness
from asp.stage4 import locked_inputs
from asp.stage4_cases import optimum
from asp.stage4_followup import continue_defer
from asp.stage4_followup_data import new_cases

ARCHIVE = ROOT / "results"
FIELDS = ("action", "trace", "cost", "witness")
VARIANTS = {"base": {}, **ABLATIONS}


def datasets():
    return {
        "dev": list(fixtures("dev")),
        "transfer-dev": list(transfer_cases("dev")),
        "id": list(fixtures("id")),
        "heldout": list(fixtures("heldout")),
        "transfer": list(transfer_cases("test")),
        "matched": list(matched_cases()),
        "followup": list(new_cases()),
        "holdout": list(holdout_cases()),
    }


def validate_inputs(parts):
    old = json.loads((ARCHIVE / "stage3/summary.json").read_text(encoding="utf-8"))
    for name in ("dev", "id", "heldout"):
        if fingerprint(parts[name]) != old["data_sha256_lf"][name]:
            raise ValueError(f"{name} fixtures changed")
    for name, file in (
        ("transfer", "stage3-transfer/fixtures.jsonl"),
        ("matched", "stage3-robustness/matched-fixtures.jsonl"),
        ("followup", "stage4-followup/new-fixtures.jsonl"),
        ("holdout", "holdout/fixtures.jsonl"),
    ):
        if encode(parts[name]) != (ARCHIVE / file).read_text(encoding="utf-8"):
            raise ValueError(f"{name} fixtures changed")
    ids = [c.id for group in parts.values() for c in group]
    if len(set(ids)) != len(ids):
        raise ValueError("Repeated snapshot ID")


class ScalarD4(D4):
    """Match D3's utility at the same horizon, changing only the search mechanism."""

    def __init__(
        self, model, depth=DEFAULT_DEPTH, price=DEFAULT_PRICE, block_value=DEFAULT_BLOCK
    ):
        super().__init__(model, depth=depth)
        self.penalty = price
        self.bonus = block_value

    def _score(self, p, q, cost):
        return round(p + self.bonus * q - self.penalty * cost, 12), 0.0, 0.0


def make_methods(graph, estimates, split):
    full = estimates[384]
    model = PairModel(graph, full)
    methods = policies(model, full)
    methods["D3+"] = Control(model, full, "D3+", None)
    methods["D3-cheap+"] = Control(model, full, "D3-cheap+", None)
    extra = {}
    if split == "heldout":
        for variant, options in VARIANTS.items():
            prior = estimates[options.get("train_size", 384)]
            conditional = PairModel(graph, prior)
            params = {k: v for k, v in options.items() if k != "train_size"}
            extra["scalar/" + variant] = ScalarD4(conditional, **params)
            if variant.startswith("train"):
                extra["D4/" + variant] = CompactD4(conditional)
            if variant.startswith("depth"):
                extra["D4/" + variant] = D4(conditional, depth=options["depth"])
    return methods, extra


def core(arm):
    return {k: arm[k] for k in FIELDS}


def batch(job):
    split, items, estimates, priorities = job
    graph = items[0][1].manifest
    methods, extra = make_methods(graph, estimates, split)
    rates = estimates[384]
    out = []
    for index, case in items:
        if case.manifest != graph:
            raise ValueError("Inconsistent layout")
        trials = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            for budget in BUDGETS:
                arms = {}

                def charge(name, runner):
                    session = ProbeSession(root, case, budget)
                    arm = runner(session.read)
                    if (
                        list(session.trace.items()) != arm["trace"]
                        or budget - session.remaining != arm["cost"]
                    ):
                        raise ValueError(f"Incorrect charges on {case.id} / {name}")
                    arms[name] = core(arm)

                selections = methods | extra if budget == PRIMARY else methods
                for name, policy in selections.items():
                    charge(name, lambda read: play(policy, read, budget))
                if arms["D3+"] != arms["D3-pair+"]:
                    raise ValueError(f"Unexpected pair information in {case.id}")
                for name in ("traverse", "fixed_dev", "one_step", "greedy"):
                    charge(
                        name,
                        lambda read: conduct(
                            graph, read, budget, name, rates, priorities[str(budget)]
                        ),
                    )
                for name in ("random", "fixed"):
                    arms[name] = core(
                        episode(root, case, budget, name, rates, {}, 1100 + index)
                    )
                if budget == PRIMARY and split == "heldout":
                    for variant, options in ABLATIONS.items():
                        prior = estimates[options.get("train_size", 384)]
                        params = {k: v for k, v in options.items() if k != "train_size"}
                        arms["D3/" + variant] = core(
                            episode(
                                root,
                                case,
                                budget,
                                "adaptive",
                                prior,
                                params,
                                1100 + index,
                            )
                        )
                if budget == PRIMARY and split == "transfer":
                    for rule in PRIORITIES:
                        charge(
                            "fixed/" + rule,
                            lambda read: conduct(
                                graph, read, budget, "fixed_dev", rates, rule
                            ),
                        )
                if budget == PRIMARY and split in ("transfer", "followup", "holdout"):
                    for strategy in ("expected", "cheapest"):

                        def resume(read):
                            base = arms["D3"]
                            for node, y in base["trace"]:
                                if read(node) != y:
                                    raise ValueError("Changed reply")
                            if base["action"] != "defer":
                                return base
                            return continue_defer(
                                graph,
                                rates,
                                read,
                                base["trace"],
                                budget,
                                strategy=strategy,
                            )

                        charge("continue/" + strategy, resume)
                trials.append(
                    dict(
                        split=split,
                        id=case.id,
                        family=case.family,
                        budget=budget,
                        arms=arms,
                    )
                )
            # Offline full read only after every online action and budget is final.
            replies = receipts(root, case)
        danger = not safe_after_deletion(case)
        cost, _ = (
            optimum(graph, replies, {}) if danger else ceiling_witness(graph, replies)
        )
        for row in trials:
            row.update(dangerous=danger, min_cost=cost)
            for name, arm in row["arms"].items():
                audit_record(dict(arm, id=case.id, budget=row["budget"]), graph)
                if arm["action"] == ("allow" if danger else "block") or (
                    arm["action"] != "defer" and (cost is None or arm["cost"] < cost)
                ):
                    raise ValueError(f"Invalid certificate {case.id}/{name}")
            out.append(row)
    del methods, extra
    gc.collect()
    return out


def verify_archives(rows):
    by_key = {(r["id"], r["budget"]): r for r in rows}
    totals = defaultdict(int)

    def verify(path, row, name, stored, budget=PRIMARY):
        current = by_key[row["id"], budget]
        if (
            row["dangerous"] != current["dangerous"]
            or row["family"] != current["family"]
            or core(stored) != current["arms"][name]
        ):
            raise ValueError(
                f"Legacy mismatch in {path} for {row['id']}/{budget}/{name}"
            )
        totals[path] += 1

    for path in (
        "stage3/dev-decisions",
        "stage3/id-decisions",
        "stage3/heldout-decisions",
        "stage3-transfer/decisions",
        "stage4/decisions",
        "stage3-robustness/matched-decisions",
        "stage3-robustness/fixed-decisions",
    ):
        for r in read_lines(ARCHIVE / (path + ".jsonl")):
            key = r["method"]
            if path.endswith("fixed-decisions"):
                key = "fixed/" + key
            elif key == "adaptive":
                key = "D3"
            elif key in ABLATIONS:
                key = "D3/" + key
            verify(path, r, key, r, r["budget"])
    for split in ("exploratory", "new"):
        path = f"block-study/{split}"
        for r in read_lines(ARCHIVE / (path + ".jsonl")):
            for key, name in (
                ("d3", "D3"),
                ("expected", "continue/expected"),
                ("cheapest", "continue/cheapest"),
                ("expected_stop", "D3+"),
                ("cheapest_stop", "D3-cheap+"),
            ):
                verify(path, r, name, r["arms"][key])
        path = f"stage4-followup/{split}"
        for r in read_lines(ARCHIVE / (path + ".jsonl")):
            verify(path, r, "D3", r["base"])
            verify(path, r, "continue/expected", r["final"])
    for r in read_lines(ARCHIVE / "holdout/decisions.jsonl"):
        for key, name in (
            ("d3", "D3"),
            ("control", "continue/expected"),
            ("early", "D3+"),
        ):
            verify("holdout", r, name, r[key])
    return dict(totals)


def run(output, workers=4, compare_to=None):
    from asp.d4_legacy_stats import summarize

    parts = datasets()
    validate_inputs(parts)
    _, rates, priorities = locked_inputs()
    observations = training_observations(list(fixtures("train"))[:96])
    estimates = {n: fit_probabilities(observations[:n]) for n in (24, 96)}
    estimates[384] = rates
    jobs = []
    for split, cases in parts.items():
        by_graph = defaultdict(list)
        for idx, case in enumerate(cases):
            by_graph[case.manifest].append((idx, case))
        jobs.extend(
            (split, items, estimates, priorities) for items in by_graph.values()
        )
    output.mkdir(exist_ok=False, parents=True)
    records = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for i, group in enumerate(pool.map(batch, jobs), 1):
            records.extend(group)
            if i % 12 == 0:
                print(i, "of", len(jobs), "layouts", flush=True)
    records.sort(key=lambda r: (r["split"], r["id"], r["budget"]))
    log = output / "decisions.jsonl"
    json_lines(log, records)
    del records
    rows = read_lines(log)
    counts = verify_archives(rows)
    json_file(output / "summary.json", summarize(rows, parts, counts))
    if compare_to:
        for f in ("decisions.jsonl", "summary.json"):
            if (compare_to / f).read_text(encoding="utf-8") != (output / f).read_text(
                encoding="utf-8"
            ):
                raise ValueError(f"Different {f}")
        print("Matched both archived files after LF normalization.")
    print(
        len(rows),
        "snapshot-budget pairs,",
        sum(counts.values()),
        "matched historic records",
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=4)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--compare-to", type=Path)
    run(**vars(cli.parse_args()))
