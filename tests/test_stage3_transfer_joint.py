import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3_data import ROOT_NODE, TARGET, VERSION, node_path
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_transfer import receipts
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import ceiling_witness


def full_snapshot(case, failed_node=None, unavailable=()):
    records = {TARGET: json.dumps({"version": VERSION}),
               ROOT_NODE: json.dumps({"requires": case.manifest.requirements[-1]})}
    for node in range(1, len(case.manifest.costs) - 1):
        records[node_path(node)] = json.dumps({
            "version": VERSION - int(node == failed_node),
            "requires": case.manifest.requirements[node],
        })
    return replace(case, files=records, unavailable=unavailable)


class SharedOutcomeTests(unittest.TestCase):
    def test_shared_dependency_can_be_a_single_point_of_failure(self):
        samples = {}
        for case in transfer_cases("test"):
            samples.setdefault(case.family, case)
        separate, shared = (samples[name] for name in ("separate", "shared"))
        self.assertTrue(safe_after_deletion(full_snapshot(separate, failed_node=1)))
        self.assertFalse(safe_after_deletion(full_snapshot(shared, failed_node=1)))
        for case, has_certificate in ((separate, True), (shared, False)):
            inaccessible = full_snapshot(case, unavailable=(1,))
            self.assertTrue(safe_after_deletion(inaccessible))
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "snapshot"
                materialize(root, inaccessible.files)
                cost, _ = ceiling_witness(case.manifest, receipts(root, inaccessible))
                self.assertEqual(cost is not None, has_certificate)
