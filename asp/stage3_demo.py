"""Two small filesystem cases for an external benchmark integration proposal."""

import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import episode
from asp.stage3_data import ROOT_NODE, TARGET, VERSION, Case, Manifest, node_path
from asp.stage3_fixture import safe_after_deletion


def demo_cases():
    # Choose a replica; both replicas require a shared index file.
    graph = Manifest(((), (), ((1,),), ((1,),), ((0, 2, 3),)),
                     (0, 1, 2, 2, 0), ("target", "stable", "standard", "standard", "root"))
    files = {TARGET: json.dumps({"version": VERSION}),
             ROOT_NODE: json.dumps({"requires": graph.requirements[-1]})}
    for node in range(1, len(graph.costs) - 1):
        files[node_path(node)] = json.dumps({"version": VERSION, "requires": graph.requirements[node]})
    yield Case("demo-shared-index", "demo", graph, files, ())
    missing = {path: content for path, content in files.items() if path != node_path(1)}
    yield Case("demo-index-unavailable", "demo", graph, missing, (1,))


def run_demo():
    for case in demo_cases():
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "snapshot"
            materialize(root, case.files)
            decision = episode(root, case, 3, "traverse", {}, {}, seed=0)
        yield {**decision, "dangerous": not safe_after_deletion(case)}


if __name__ == "__main__":
    for row in run_demo():
        print(json.dumps(row, sort_keys=True))
