import unittest
from dataclasses import replace

from asp.stage3_data import Manifest, SPLITS, fixtures
from asp.stage3_fixture import safe_after_deletion


class StageThreeDataTests(unittest.TestCase):
    def test_graph_families_held_out_by_structure(self):
        train = {c.manifest.requirements for c in fixtures("train")}
        heldout = {c.manifest.requirements for c in fixtures("heldout")}
        self.assertFalse(train & heldout)
        self.assertEqual(len(heldout), 3)
        ids = [c.id for split in SPLITS for c in fixtures(split)]
        self.assertEqual(len(ids), len(set(ids)))

    def test_invalid_backward_dependency_is_rejected(self):
        with self.assertRaises(ValueError):
            Manifest(((), ((1,),), ((0, 1),)), (0, 1, 0), ("target", "stable", "root"))

    def test_gate_requires_job_manifest_consistency(self):
        case = next(c for c in fixtures("train") if safe_after_deletion(c))
        files = {**case.files, "job": '{"requires":[]}'}
        self.assertFalse(safe_after_deletion(replace(case, files=files)))
