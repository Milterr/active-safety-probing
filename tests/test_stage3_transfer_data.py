import json
import unittest

from asp.stage3_data import ROOT_NODE, TARGET, TOPOLOGIES
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS, transfer_cases


class TransferGraphsTests(unittest.TestCase):
    def test_test_graphs_are_structurally_distinct_from_development(self):
        test = {spec[0] for spec in TEST_GRAPHS.values()}
        development = {spec[0] for spec in (DEV_GRAPHS | TOPOLOGIES).values()}
        self.assertEqual(len(test), 6)
        self.assertFalse(test & development)

    def test_overlap_intervention_holds_availability_versions_and_costs_fixed(self):
        samples = list(transfer_cases("test"))
        groups = [[c for c in samples if c.family == family] for family in ("separate", "shared")]
        for a, b in zip(*groups, strict=True):
            with self.subTest(a=a.id, b=b.id):
                self.assertEqual(a.manifest.costs, b.manifest.costs)
                self.assertEqual(a.manifest.costs[1], a.manifest.costs[3])
                self.assertEqual(a.manifest.kinds[1], a.manifest.kinds[3])
                self.assertEqual(a.unavailable, b.unavailable)
                self.assertEqual(a.files.keys(), b.files.keys())
                versions = lambda c: {path: json.loads(data)["version"] for path, data in c.files.items()
                                      if path not in (ROOT_NODE, TARGET)}
                self.assertEqual(versions(a), versions(b))
                changed = sum(left != right for left, right in zip(a.manifest.requirements, b.manifest.requirements))
                self.assertEqual(changed, 1)
