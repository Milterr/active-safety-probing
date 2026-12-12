"""Reconcile the paired study with the previous run and the paper's tables."""

import json
import unittest
from collections import Counter
from statistics import median

from asp.block_stats import ARMS, METHODS, paired, strata, summarize
from asp.block_study import check_reference
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import transfer_cases
from asp.stage4_followup_data import new_cases


class PairedStudy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = ROOT / "results/block-study"
        cls.report = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        cls.timing = json.loads((folder / "timing.json").read_text(encoding="utf-8"))
        cls.logs = {group: read_lines(folder / f"{group}.jsonl") for group in ("exploratory", "new")}

    def test_complete_pairs_and_identical_paid_prefixes(self):
        for group, source in (("exploratory", transfer_cases("test")), ("new", new_cases())):
            cases = list(source)
            rows = self.logs[group]
            check_reference(group, cases, rows)
            for case, row in zip(cases, rows, strict=True):
                self.assertEqual((row["id"], row["family"]), (case.id, case.family))
                arms = row["arms"]
                self.assertEqual(set(arms), set(METHODS))
                base = arms["d3"]
                for name, result in arms.items():
                    audit_record(dict(result, id=case.id, budget=7), case.manifest)
                    self.assertNotEqual(result["action"], "allow" if row["dangerous"] else "block")
                    self.assertEqual(result["trace"][:len(base["trace"])], base["trace"])
                    if base["action"] != "defer":
                        self.assertEqual((result["action"], result["trace"]), (base["action"], base["trace"]))
                    if name.endswith("_stop"):
                        original = arms[ARMS[name][0]]
                        self.assertEqual(original["trace"][:len(result["trace"])], result["trace"])
                        self.assertEqual(original["action"], result["action"])
                        if result["cost"] < original["cost"]:
                            check = row["bounds"][name][-1]
                            self.assertEqual(check["remaining"], 7 - result["cost"])
                            self.assertTrue(check["minimum"] is None or check["minimum"] > check["remaining"])

    def test_reconstruct_metrics_and_intervals(self):
        for group, rows in self.logs.items():
            saved = self.report[group]
            self.assertEqual(summarize(rows), {k: v for k, v in saved.items() if k != "sha256"})
            methods = saved["overall"]["methods"]
            values = [(methods[m]["certified_blocks"], methods[m]["extra_cost"]) for m in METHODS]
            if group == "new":
                self.assertEqual(values, [(31, 0), (47, 201), (47, 201), (47, 184), (47, 184)])
            else:
                self.assertEqual(values, [(50, 0), (92, 682), (89, 655), (92, 617), (89, 559)])
            for m in METHODS:
                self.assertEqual(methods[m]["safe_completed"], 105 if group == "new" else 157)
                self.assertEqual(methods[m]["unsafe_allows"] + methods[m]["false_blocks"], 0)

    def test_savings_are_concentrated_in_one_new_structure(self):
        for method in ("expected", "cheapest"):
            savings = Counter()
            for row in self.logs["new"]:
                arms = row["arms"]
                saved = arms[method]["cost"] - arms[method + "_stop"]["cost"]
                if saved:
                    savings[row["family"]] += saved
            self.assertEqual(savings, {"channels": 17})
            change = self.report["new"]["paired"][f"{method}_stop_minus_{method}"]
            self.assertEqual(change["cost"], {"delta": -17, "bootstrap95": [-28, -8]})
            self.assertEqual((change["different_decisions"], change["different_traces"]), (0, 11))

    def test_cluster_by_matched_index_even_if_reordered(self):
        rows = [r for r in self.logs["exploratory"] if r["family"] in ("separate", "shared")]
        self.assertEqual(len(strata(rows)[0]), 72)
        self.assertEqual(paired(rows, "expected", "cheapest"), paired(rows[::-1], "expected", "cheapest"))
        for broken in (rows[1:], rows + [rows[0]]):
            with self.assertRaises(ValueError):
                strata(broken)

    def test_timing_medians_and_bound_counts(self):
        for group, rows in self.logs.items():
            times = self.timing[group]
            for name in METHODS:
                batch = times["batch_ns"][name]
                self.assertEqual(len(batch), self.timing["repeats"])
                self.assertGreater(min(batch), 0)
                key = "d3_us_per_case" if name == "d3" else "continuation_us_per_case"
                actual = times[key] if name == "d3" else times[key][name]
                self.assertEqual(actual, round(median(batch) / len(rows) / 1000, 3))
            for name, sample in times["bound_only"].items():
                count = sum(len(r["bounds"].get(name, ())) for r in rows)
                self.assertEqual(count, sample["calls"])
                self.assertEqual(len(sample["batch_ns"]), self.timing["repeats"])
                self.assertEqual(round(median(sample["batch_ns"]) / count / 1000, 3), sample["median_us_per_call"])
