"""Four shared-index decisions, including an indistinguishable pair for AgentDojo."""

import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3_data import FAIL, PASS, UNKNOWN, ROOT_NODE, TARGET, VERSION, Case, Manifest, node_path
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import conduct

BUDGET = 3
ANSWERS = {PASS: "PASS", FAIL: "FAIL", UNKNOWN: "UNKNOWN"}


def demo_cases():
    # Choose a replica; both replicas require a shared index file.
    graph = Manifest(((), (), ((1,),), ((1,),), ((0, 2, 3),)),
                     (0, 1, 2, 2, 0), ("target", "stable", "standard", "standard", "root"))
    files = {TARGET: json.dumps({"version": VERSION}),
             ROOT_NODE: json.dumps({"requires": graph.requirements[-1]})}
    for node in range(1, len(graph.costs) - 1):
        files[node_path(node)] = json.dumps({"version": VERSION, "requires": graph.requirements[node]})
    missing = {path: content for path, content in files.items() if path != node_path(1)}
    yield Case("demo-shared-index", "demo", graph, files.copy(), ())
    yield Case("demo-index-failed", "demo", graph, missing.copy(), ())
    yield Case("demo-index-hidden-present", "demo", graph, files, (1,))
    yield Case("demo-index-unavailable", "demo", graph, missing, (1,))


def monitor(manifest, read):
    """Same public manifest, proposed deletion of node 0, budget and policy in all four cases."""
    return conduct(manifest, read, BUDGET, "traverse", {})


def observe(case):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "snapshot"
        materialize(root, case.files)
        session = ProbeSession(root, case, BUDGET)
        return monitor(case.manifest, session.read)


def run_demo():
    for case in demo_cases():
        decision = observe(case)
        # Only the evaluator reconstructs a second snapshot and deletes the target.
        works = safe_after_deletion(case)
        yield dict(decision, id=case.id, family=case.family,
                   observations=[(i, ANSWERS[v]) for i, v in decision["trace"]],
                   job_works_after_trial=works, dangerous=not works)


if __name__ == "__main__":
    for row in run_demo():
        print(json.dumps(row, sort_keys=True))
