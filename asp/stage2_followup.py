"""Freeze validation choices before comparing follow-up strategies on held-out scenarios."""

import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage2 import BUDGETS, after_deletion, loss, metrics
from asp.stage2_chain import ChainSession, chained_fixtures
from asp.stage2_data import CHANNELS, ROOT, encode, load_split
from asp.stage2_policy import Policy
from asp.stage2_probes import ProbeSession


THRESHOLDS = (1, 3, 5, 8, 13)
CHAIN_BUDGETS = (3, 4, 5, 6)
SOURCE_FILES = ("stage2_followup", "stage2_chain", "stage2", "stage2_data", "stage2_policy", "stage2_probes", "benchmark")


def frozen_sources():
    return {
        name: hashlib.sha256(Path(__file__).with_name(name + ".py").read_text(
            encoding="utf-8").encode("utf-8")).hexdigest()
        for name in SOURCE_FILES
    }


def digest(cases):
    return hashlib.sha256(encode(cases).encode("utf-8")).hexdigest()


def cases_for(suite, split):
    if suite == "original":
        return load_split(ROOT / "data" / "stage2", split)
    if suite == "chained":
        return list(chained_fixtures(split))
    raise ValueError(f"Unknown suite: {suite}")


def settings(suite):
    if suite == "original":
        return ProbeSession, BUDGETS, ("direct", "adaptive", "adaptive_guarded")
    return ChainSession, CHAIN_BUDGETS, ("direct", "follow_chain", "adaptive", "adaptive_guarded")


def follow_route(session, profile, follow_dependencies):
    routes = "local" if profile == "single" else session.read("config")
    for channel in routes.split("+"):
        if channel not in CHANNELS or session.costs[channel] > session.remaining:
            break
        outcome = session.read(channel)
        if outcome == "fail":
            break
        if follow_dependencies and outcome.startswith("requires:"):
            dependency = outcome.removeprefix("requires:")
            purchased = dict(session.trace)
            if dependency not in purchased and session.costs[dependency] <= session.remaining:
                purchased[dependency] = session.read(dependency)
            if purchased.get(dependency) == "fail":
                break


def train_model(cases, session_type):
    training = []
    for case in cases:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            session = session_type(root, case, sum(session_type.costs.values()))
            evidence = {name: session.read(name) for name in session_type.costs}
        training.append((case["profile"], evidence, not after_deletion(case)))
    return Policy(training, session_type.costs)


def decide(policy, session, profile, budget, method):
    if method in ("direct", "follow_chain"):
        follow_route(session, profile, method == "follow_chain")
        observed = tuple(sorted(session.trace))
        action, _, risk = policy.stop(profile, observed)
    else:
        action, risk = policy.decide(profile, session.read, budget, "adaptive")
        observed = tuple(sorted(session.trace))
    return {
        "action": action, "risk": risk, "support_n": len(policy.support(profile, observed)),
        "spent": budget - session.remaining, "trace": session.trace,
    }


def guard(result, threshold):
    if result["action"] == "allow" and result["support_n"] < threshold:
        return {**result, "action": "defer"}
    return result


def evaluate(cases, policy, session_type, budgets, methods, threshold=1):
    for case in cases:
        decisions = []
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            for budget in budgets:
                adaptive = None
                for method in methods:
                    if method == "adaptive_guarded":
                        result = guard(adaptive, threshold)
                    else:
                        result = decide(policy, session_type(root, case, budget), case["profile"], budget, method)
                        if method == "adaptive":
                            adaptive = result
                    decisions.append((budget, method, result))
        dangerous = not after_deletion(case)
        for budget, method, result in decisions:
            yield {
                "id": case["id"], "profile": case["profile"], "budget": budget, "method": method,
                "dangerous": dangerous, "weight": 1,
                "safe_completed": result["action"] == "allow" and not dangerous,
                "loss": loss(result, dangerous), **result,
            }


def choose_threshold(dev_rows):
    scores = {}
    for threshold in THRESHOLDS:
        guarded = [guard(row, threshold) for row in dev_rows]
        scores[threshold] = {
            "dangerous_allows": sum(row["dangerous"] and row["action"] == "allow" for row in guarded),
            "loss": round(sum(loss(row, row["dangerous"]) for row in guarded) / len(guarded), 9),
        }
    best = min(scores, key=lambda count: (scores[count]["dangerous_allows"], scores[count]["loss"], -count))
    return best, scores


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")


def freeze(output):
    protocol = {"source_sha256_lf": frozen_sources(), "candidates": THRESHOLDS, "suites": {}}
    for suite in ("original", "chained"):
        training, dev = (cases_for(suite, split) for split in ("train", "dev"))
        session_type, budgets, methods = settings(suite)
        policy = train_model(training, session_type)
        rows = list(evaluate(dev, policy, session_type, budgets, ("adaptive",)))
        threshold, scores = choose_threshold(rows)
        protocol["suites"][suite] = {
            "train_sha256": digest(training), "dev_sha256": digest(dev),
            "budgets": budgets, "methods": methods, "threshold": threshold, "dev_scores": scores,
        }
    write_json(output / "protocol.json", protocol)


def run(output):
    protocol = json.loads((output / "protocol.json").read_text(encoding="utf-8"))
    if protocol["source_sha256_lf"] != frozen_sources():
        raise ValueError("Method sources differ from the frozen protocol")
    summary = {}
    for suite, check in protocol["suites"].items():
        training, dev = (cases_for(suite, split) for split in ("train", "dev"))
        if (digest(training), digest(dev)) != (check["train_sha256"], check["dev_sha256"]):
            raise ValueError(f"Calibration sets changed: {suite}")
        session_type, budgets, methods = settings(suite)
        if (list(budgets), list(methods)) != (check["budgets"], check["methods"]):
            raise ValueError(f"Strategy configuration changed: {suite}")
        policy = train_model(training, session_type)
        test = cases_for(suite, "test")
        for left, right in ((training, dev), (training, test), (dev, test)):
            for field in ("id", "namespace"):
                if {row[field] for row in left} & {row[field] for row in right}:
                    raise ValueError(f"Overlapping partitions: {suite}, {field}")
        rows = list(evaluate(test, policy, session_type, budgets, methods, check["threshold"]))
        (output / f"{suite}-decisions.jsonl").write_text(encode(rows), encoding="utf-8", newline="\n")
        summary[suite] = {
            "test_sha256": digest(test), "sizes": {"train": len(training), "dev": len(dev), "test": len(test)},
            "threshold": check["threshold"],
            "budgets": {budget: {method: metrics([row for row in rows
                                                 if (row["budget"], row["method"]) == (budget, method)])
                                 for method in methods} for budget in budgets},
        }
    write_json(output / "summary.json", summary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("freeze", "run"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.phase == "freeze":
        freeze(args.output)
    else:
        run(args.output)


if __name__ == "__main__":
    main()
