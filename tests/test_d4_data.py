import unittest

from asp.d4 import PairModel
from asp.d4_data import LAYOUTS, PROFILES, REGIMES, assignments, profile, snapshot
from asp.holdout_data import GRAPHS
from asp.stage3_data import Manifest, TOPOLOGIES
from asp.stage3_demo import demo_cases
from asp.stage3_proof import witnesses
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS
from asp.stage4_followup_data import NEW_GRAPHS


def sizes(graph):
    return tuple(sorted(w.bit_count() for w in witnesses(graph) if not w & 1))


class Layouts(unittest.TestCase):
    def test_graphs_differ_even_after_relabeling(self):
        old = {sizes(Manifest(*spec)) for group in (TOPOLOGIES, DEV_GRAPHS, TEST_GRAPHS, GRAPHS, NEW_GRAPHS)
               for spec in group.values()}
        old.update(sizes(case.manifest) for case in matched_cases())
        old.update(sizes(case.manifest) for case in demo_cases())
        new = {sizes(profile(f, 0)[0]) for f in LAYOUTS}
        self.assertEqual(len(new), 8)
        self.assertFalse(old & new)

    def test_all_files_have_a_unique_same_kind_peer(self):
        for family in LAYOUTS:
            for number in range(PROFILES):
                graph, pairs = profile(family, number)
                model = PairModel(graph, {}, pairs, .7)
                self.assertEqual(set(model.mate), set(range(1, 9)))
                self.assertEqual(sorted(graph.costs[1:-1]), [1, 1, 1, 1, 2, 2, 2, 3])

    def test_disjoint_reproducible_ids(self):
        keys = set()
        for regime, (_, count) in REGIMES.items():
            batch = list(assignments(regime))
            self.assertEqual(batch, list(assignments(regime)))
            self.assertEqual(len(batch), count)
            for family, number, i in batch:
                key = (regime, i)
                self.assertNotIn(key, keys)
                keys.add(key)
            self.assertEqual(snapshot(regime, *batch[-1]), snapshot(regime, *batch[-1]))
