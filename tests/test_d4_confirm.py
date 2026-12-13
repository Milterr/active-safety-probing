import json
import unittest

from asp.d4_confirm import ARMS, COUNT, check_lock, sources, summary
from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines


class Confirmation(unittest.TestCase):
    root = ROOT / "results/d4-confirm"

    def test_paired_results_and_locked_decision_criteria(self):
        check_lock()
        archived = json.loads((self.root / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(archived["sha256_lf"], sources())
        rows = read_lines(self.root / "decisions.jsonl")
        result = summary(rows)
        for key, value in result.items():
            self.assertEqual(value, archived[key], key)
        self.assertTrue(result["passes"])
        self.assertTrue(result["safe_superiority"])
        main = result["d4_minus"]["D3-pair+"]["decisive"]
        self.assertEqual((main["wins"], main["losses"]), (409, 118))
        self.assertEqual(sum(r["n"] for r in archived["catalog"]), COUNT)

    def test_cost_ceiling_and_completeness(self):
        data = json.loads((self.root / "audit.json").read_text(encoding="utf-8"))
        self.assertEqual(sum(data["ceilings"].values()), COUNT)
        self.assertEqual(data["original_d4_trace_matches"], COUNT)
        self.assertEqual(data["replayed"], COUNT * len(ARMS))
        self.assertTrue(data["compared_summary"])
        self.assertEqual(set(data["maximum_cost"]), set(ARMS))
        self.assertLessEqual(max(data["maximum_cost"].values()), 7)

    def test_analytic_results_use_all_profiles(self):
        population = json.loads((self.root / "population.json").read_text(encoding="utf-8"))
        for budget in (5, 7, 10):
            catalog = [r for r in population["profiles"] if r["budget"] == budget]
            self.assertEqual(len({(r["family"], r["profile"]) for r in catalog}), 128)
            self.assertEqual(len(catalog), 128)
            for row in catalog:
                self.assertGreaterEqual(row["gap_pp"], -1e-7)
                self.assertLessEqual(max(row["d4_cost"], row["rival_cost"]), budget + 1e-9)
            overall = population["by_budget"][str(budget)]["overall"]
            self.assertAlmostEqual(overall["delta_pp"], sum(r["delta_pp"] for r in catalog)/128)
