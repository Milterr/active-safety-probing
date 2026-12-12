import json
import unittest
from itertools import product

from asp.holdout_data import BUDGET, GRAPHS, KINDS, ORDER, PER_GRAPH, PRICES, SEED, holdout_cases
from asp.stage3_data import TOPOLOGIES, Manifest, node_path
from asp.stage3_demo import demo_cases
from asp.stage3_proof import nodes, witnesses
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS
from asp.stage4_followup_data import NEW_GRAPHS


def sizes(graph):
    return tuple(sorted(m.bit_count() for m in witnesses(graph) if not m & 1))


class HoldoutDesignTests(unittest.TestCase):
    def test_new_even_under_vertex_relabeling(self):
        old = {sizes(Manifest(*spec)) for group in (TOPOLOGIES, DEV_GRAPHS, TEST_GRAPHS, NEW_GRAPHS)
               for spec in group.values()}
        old.update(sizes(case.manifest) for case in matched_cases())
        old.update(sizes(case.manifest) for case in demo_cases())
        profiles = {name: sizes(Manifest(*spec)) for name, spec in GRAPHS.items()}
        self.assertEqual(profiles, {"mix": (2,) * 9, "paired": (2,) * 3})
        self.assertTrue(old.isdisjoint(profiles.values()))
        for name, spec in GRAPHS.items():
            pairs = {tuple(nodes(m)) for m in witnesses(Manifest(*spec)) if not m & 1}
            expected = set(product((1, 2, 3), (4, 5, 6))) if name == "mix" else {(1, 4), (2, 5), (3, 6)}
            self.assertEqual(pairs, expected)

    def test_frozen_design_matches_original_price_and_type_schedule(self):
        self.assertEqual((BUDGET, ORDER, PER_GRAPH, SEED), (7, "expected", 72, 4107705722))
        self.assertEqual((PRICES, KINDS), NEW_GRAPHS["channels"][1:])

    def test_each_layout_uses_the_same_72_file_states(self):
        cases = list(holdout_cases())
        self.assertEqual(len(cases), 2 * PER_GRAPH)
        self.assertEqual(len({case.id for case in cases}), len(cases))
        def versions(case):
            return [json.loads(case.files.get(node_path(i), "{}")).get("version") for i in range(1, 7)]
        for i, (a, b) in enumerate(zip(cases[:PER_GRAPH], cases[PER_GRAPH:], strict=True), 1):
            self.assertEqual([a.id, b.id], [f"holdout-mix-{i:03d}", f"holdout-paired-{i:03d}"])
            self.assertEqual(a.manifest.costs, b.manifest.costs)
            self.assertEqual(a.manifest.kinds, b.manifest.kinds)
            self.assertEqual(a.unavailable, b.unavailable)
            self.assertEqual(versions(a), versions(b))
