import json
import unittest

from asp.d4_data import LAYOUTS, profile
from asp.d4_price import PricedD4
from asp.d4_shift import (ARMS, BUDGET, COUNT, GRAPHS, PRIMARY, fixture, layout,
                          check_archive, native_report, report, schedule)
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, FAIL, PASS, UNKNOWN, VERSION, node_path
from asp.stage3_proof import witnesses
from asp.stage3_transfer_audit import read_lines
from asp.stage4_cases import possible_job


class CostReplication(unittest.TestCase):
    def test_graph_profiles_are_new(self):
        def signature(graph):
            return tuple(sorted(p.bit_count() for p in witnesses(graph) if not p & 1))
        first = {signature(profile(f, 0)[0]) for f in LAYOUTS}
        fresh = {signature(layout(f, 0)[0]) for f in GRAPHS}
        self.assertEqual(fresh, {(3,) * 18, (4,) * 9, (1, 3, 4), (4,) * 6})
        self.assertTrue(fresh.isdisjoint(first))

    def test_standard_planner_transfer(self):
        folder = ROOT / "results/d4-shift-native"
        rows = read_lines(folder / "decisions.jsonl")
        check_archive(rows)
        stats = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), COUNT)
        self.assertNotIn("passes", stats)
        for row, (family, number, idx) in zip(rows, schedule(), strict=True):
            graph, pairs = layout(family, number)
            case = fixture(family, graph, pairs, idx)
            self.assertEqual(set(row["arms"]), {*ARMS, "D4"})
            arm = row["arms"]["D4"]
            audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
            for i, value in arm["trace"]:
                valid = json.loads(case.files.get(node_path(i), "{}")).get("version") == VERSION
                self.assertEqual(value, UNKNOWN if i in case.unavailable else PASS if valid else FAIL)
            self.assertNotEqual(arm["action"], "allow" if row["dangerous"] else "block")
        for field, value in native_report(rows).items():
            self.assertEqual(stats[field], value)
        for family in GRAPHS:
            subset = [r for r in rows if r["family"] == family]
            self.assertEqual(stats["by_family"][family], native_report(subset))

    def test_cost_rule_and_independent_audit(self):
        from asp.d4 import PairModel
        graph, pairs = layout("tiers", 0)
        planner = PricedD4(PairModel(graph, {}, pairs, .7))
        self.assertAlmostEqual(planner._score(.4, .2, 4)[0], .46)
        folder = ROOT / "results/d4-shift"
        rows = read_lines(folder / "decisions.jsonl")
        stats = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(len(rows), COUNT)
        for row, (family, number, idx) in zip(rows, schedule(), strict=True):
            graph, pairs = layout(family, number)
            case = fixture(family, graph, pairs, idx)
            self.assertEqual((row["id"], row["family"], row["profile"]), (case.id, family, number))
            bad = {i for i in range(1, 9) if json.loads(case.files.get(node_path(i), "{}")).get("version") != VERSION}
            self.assertEqual(row["dangerous"], not possible_job(graph, bad))
            self.assertEqual(set(row["arms"]), set(ARMS))
            for arm in row["arms"].values():
                audit_record(dict(arm, id=case.id, budget=BUDGET), graph)
                for i, value in arm["trace"]:
                    self.assertEqual(value, UNKNOWN if i in case.unavailable else FAIL if i in bad else PASS)
                self.assertNotEqual(arm["action"], "allow" if row["dangerous"] else "block")
        for field, value in report(rows).items():
            self.assertEqual(value, stats[field])
        for family in GRAPHS:
            self.assertEqual(report([r for r in rows if r["family"] == family]), stats["by_family"][family])
        delta = stats["price_minus"][PRIMARY]
        self.assertEqual(stats["passes"], delta["cost"]["ci95"][1] < -.10
                         and delta["decisive"]["ci95"][0] > -1 and delta["safe_completion"]["ci95"][0] > -1)
