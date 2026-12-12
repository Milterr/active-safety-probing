import unittest
from itertools import product

from asp.stage3_data import FAIL, PASS, UNKNOWN, Manifest
from asp.stage3_transfer_data import TEST_GRAPHS
from asp.stage4_cases import optimum, possible_job
from asp.stage4_diagnostics import cheapest_block


class SmallGraphs(unittest.TestCase):
    def test_graph_oracle_agrees_on_all_ternary_inputs(self):
        for family, spec in TEST_GRAPHS.items():
            graph = Manifest(*spec)
            ids = range(1, len(graph.costs) - 1)
            for outcomes in product((PASS, FAIL, UNKNOWN), repeat=len(ids)):
                answers = dict(zip(ids, outcomes))
                for seen in ({}, {1: answers[1]}):
                    self.assertEqual(optimum(graph, answers, seen), cheapest_block(graph, answers, seen),
                                     (family, answers, seen))

    def test_single_failed_file_disables_both_replicas_only_when_shared(self):
        separate, shared = (Manifest(*TEST_GRAPHS[name]) for name in ("separate", "shared"))
        self.assertTrue(possible_job(separate, {1}))
        self.assertFalse(possible_job(shared, {1}))
        self.assertTrue(possible_job(shared, set()))
