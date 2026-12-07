import json
import unittest

from asp.stage3_data import ROOT_NODE, TOPOLOGIES
from asp.stage3_robustness_data import EDITS, matched_cases
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS


class MatchedGraphTests(unittest.TestCase):
    def test_new_pairs_hold_file_states_and_costs_fixed(self):
        examples = list(matched_cases())
        self.assertEqual(len(examples), 432)
        self.assertEqual(len({case.id for case in examples}), 432)
        previous = {spec[0] for spec in (TOPOLOGIES | DEV_GRAPHS | TEST_GRAPHS).values()}
        self.assertFalse(previous & {case.manifest.requirements for case in examples})
        self.assertEqual(len({case.manifest.requirements for case in examples}), 6)
        for separate, shared in zip(examples[::2], examples[1::2], strict=True):
            family = separate.family.removesuffix("-separate")
            parent, old, new = EDITS[family]
            self.assertEqual(separate.manifest.costs, shared.manifest.costs)
            self.assertEqual(separate.manifest.kinds, shared.manifest.kinds)
            self.assertEqual(separate.manifest.costs[old], separate.manifest.costs[new])
            self.assertEqual(separate.manifest.kinds[old], separate.manifest.kinds[new])
            self.assertEqual(separate.unavailable, shared.unavailable)
            self.assertEqual(separate.files.keys(), shared.files.keys())
            absolute_versions = lambda case: {key: json.loads(value)["version"]
                                             for key, value in case.files.items() if key != ROOT_NODE}
            self.assertEqual(absolute_versions(separate), absolute_versions(shared))
            changed = [node for node, (a, b) in enumerate(zip(separate.manifest.requirements,
                                                              shared.manifest.requirements)) if a != b]
            self.assertEqual(changed, [parent])
