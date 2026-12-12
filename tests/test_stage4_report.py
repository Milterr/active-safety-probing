"""Regression checks for the reported comparisons and the graph intervention counts."""

import json
import unittest
from collections import Counter

from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import METHODS, method_metrics


class ReportNumbers(unittest.TestCase):
    def test_primary_table_from_journals(self):
        folder = ROOT / "results/stage4"
        data = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual((data["primary_budget"], data["n"]), (7, 432))
        rows = [r for r in read_lines(folder / "decisions.jsonl") if r["budget"] == 7]
        details = [r for r in read_lines(folder / "dangerous-defers.jsonl") if r["budget"] == 7]
        main = data["budgets"]["7"]
        for method in METHODS:
            result = method_metrics([r for r in rows if r["method"] == method],
                                    [r for r in details if r["method"] == method])
            self.assertEqual(result, main["methods"][method])
            self.assertEqual((result["dangerous"], result["unsafe_allows"], result["false_blocks"]), (136, 0, 0))
            self.assertEqual(result["safe_completed"] + result["certified_blocks"] + result["defers"], 432)
        self.assertEqual(main["ceiling"], 190)
        self.assertEqual([main["methods"][m]["safe_completed"] for m in METHODS], [127, 122, 151, 157, 143])
        groups = Counter(d["group"] for d in details if d["method"] == "adaptive")
        self.assertEqual(groups, Counter(remaining=49, reorder=7, unavailable=30))
        for method, expected in (("greedy", [-1, 30]), ("one_step", [-2, 14]), ("fixed_dev", [17, 54])):
            self.assertEqual(main["paired"][method]["overall"]["completed_bootstrap95"], expected)

    def test_ceiling_changes_from_matched_witnesses(self):
        folder = ROOT / "results/stage3-robustness"
        ceilings = read_lines(folder / "matched-ceiling.jsonl")
        observed = Counter(r["family"] for r in ceilings if r["minimum_cost"] is not None and r["minimum_cost"] <= 7)
        for family, expected in (("joint", (4, 12)), ("third", (42, 35)), ("long", (27, 23))):
            self.assertEqual((observed[family + "-separate"], observed[family + "-shared"]), expected)
