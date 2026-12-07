import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3_data import ROOT_NODE, TARGET, VERSION, node_path
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer import receipts
from asp.stage3_transfer_policy import ceiling_witness


def snapshot(case, invalid=None):
    graph = case.manifest
    files = {TARGET: json.dumps({"version": VERSION}),
             ROOT_NODE: json.dumps({"requires": graph.requirements[-1]})}
    for node in range(1, len(graph.costs) - 1):
        files[node_path(node)] = json.dumps({
            "version": VERSION - int(node == invalid), "requires": graph.requirements[node],
        })
    return replace(case, files=files, unavailable=())


class SharedFileMechanismTests(unittest.TestCase):
    def test_share_can_reduce_cost_or_remove_redundancy(self):
        pairs = {}
        for case in matched_cases():
            pairs.setdefault(case.family, case)
        long_a, long_b = (snapshot(pairs[f"long-{arm}"], invalid=1) for arm in ("separate", "shared"))
        self.assertTrue(safe_after_deletion(long_a))
        self.assertFalse(safe_after_deletion(long_b))

        costs = []
        for arm in ("separate", "shared"):
            case = snapshot(pairs[f"joint-{arm}"])
            self.assertTrue(safe_after_deletion(case))
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "snapshot"
                materialize(root, case.files)
                cost, _ = ceiling_witness(case.manifest, receipts(root, case))
                costs.append(cost)
        self.assertEqual(costs[0] - costs[1], pairs["joint-separate"].manifest.costs[3])
