import unittest
from collections import Counter

from asp.stage3_data import ROOT, TOPOLOGIES, Manifest
from asp.stage3_proof import witnesses
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import DEV_GRAPHS, TEST_GRAPHS
from asp.stage4_followup_data import NEW_GRAPHS, NEW_SEEDS


def sizes(manifest):
    return tuple(sorted(mask.bit_count() for mask in witnesses(manifest) if not mask & 1))


class FollowupDataTests(unittest.TestCase):
    def test_graphs_differ_even_under_relabeling(self):
        old = {sizes(Manifest(*spec)) for graphs in (TOPOLOGIES, DEV_GRAPHS, TEST_GRAPHS)
               for spec in graphs.values()}
        old.update(sizes(case.manifest) for case in matched_cases())
        new = {name: sizes(Manifest(*spec)) for name, spec in NEW_GRAPHS.items()}
        self.assertEqual(new, {"quorum": (4, 4, 4), "channels": (3,) * 8, "fallback": (1, 5)})
        self.assertTrue(old.isdisjoint(new.values()))
        self.assertEqual(set(new), set(NEW_SEEDS))

    def test_the_oracle_result_depends_on_graph_structure(self):
        path = ROOT / "results/stage4"
        def primary(row):
            return row["method"] == "adaptive" and row["budget"] == 7

        serial = [r for r in read_lines(path / "decisions.jsonl") if primary(r) and r["family"] == "serial"]
        self.assertEqual(len(serial), 72)
        self.assertTrue(all(not r["trace"] and r["action"] == "defer" for r in serial))
        groups = Counter((r["family"] == "serial", r["group"]) for r in
                         read_lines(path / "dangerous-defers.jsonl") if primary(r))
        self.assertEqual(groups, {(True, "remaining"): 30, (True, "unavailable"): 8,
                                  (False, "remaining"): 19, (False, "reorder"): 7,
                                  (False, "unavailable"): 22})
