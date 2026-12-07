import unittest

from asp.stage3_data import FAIL, PASS, UNKNOWN
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import ceiling_witness, overlap


class FeasibilityTests(unittest.TestCase):
    def test_ceiling_requires_observable_shared_dependencies(self):
        case = next(row for row in transfer_cases("test") if row.family == "shared")
        proof_cost, proof = ceiling_witness(case.manifest, {node: PASS for node in range(1, 7)})
        self.assertIn(1, proof)
        self.assertEqual(proof_cost, sum(case.manifest.costs[n] for n in proof))
        observations = {node: PASS for node in range(1, 7)}
        for invalid in (FAIL, UNKNOWN):
            observations[1] = invalid
            self.assertEqual(ceiling_witness(case.manifest, observations), (None, ()))

    def test_matched_edit_increases_structural_overlap(self):
        graphs = {case.family: case.manifest for case in transfer_cases("test")}
        self.assertEqual(overlap(graphs["separate"]), 0)
        self.assertAlmostEqual(overlap(graphs["shared"]), 0.2)
