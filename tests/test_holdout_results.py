"""Reconstruct the table from raw receipts and replay the key scenarios on fresh files."""

import json
import unittest
from collections import Counter

from asp.holdout import PROTOCOL, episode, verify_design
from asp.holdout_audit import audit_pair, summarize
from asp.holdout_data import BUDGET, GRAPHS, ORDER, PER_GRAPH, SEED, holdout_cases
from asp.stage3_data import FAIL, PASS, ROOT, UNKNOWN, encode
from asp.stage3_transfer import fingerprint
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs

DIRECTORY = ROOT / "results/holdout"


class HoldoutReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(holdout_cases())
        cls.rows = read_lines(DIRECTORY / "decisions.jsonl")
        cls.summary = json.loads((DIRECTORY / "summary.json").read_text(encoding="utf-8"))

    def test_registered_inputs_and_every_paid_trace(self):
        verify_design()
        self.assertEqual(encode(self.cases), (DIRECTORY / "fixtures.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(self.summary["fixtures_sha256"], fingerprint(self.cases))
        for key, value in dict(protocol=PROTOCOL, seed=SEED, pairs=PER_GRAPH, budget=BUDGET, strategy=ORDER).items():
            self.assertEqual(self.summary[key], value)
        for case, row in zip(self.cases, self.rows, strict=True):
            self.assertEqual((row["id"], row["family"]), (case.id, case.family))
            self.assertEqual(audit_pair(case.manifest, row), row["difference"])
        self.assertEqual(self.summary["total"], summarize(self.rows))
        for name in GRAPHS:
            group = [r for r in self.rows if r["family"] == name]
            self.assertEqual(self.summary["by_graph"][name], summarize(group))

    def test_count_probes_and_changes_directly_from_the_paired_records(self):
        for name, numbers in {"mix": (5, 1, 0, 1, 0), "paired": (14, 5, 5, 9, 9)}.items():
            group = [r for r in self.rows if r["family"] == name]
            self.assertEqual(len(group), 72)
            self.assertTrue(all(r["early"]["action"] == r["control"]["action"] for r in group))
            counts = [sum(r["d3"]["action"] == "defer" for r in group)]
            for metric in (lambda r: len(r["trace"]), lambda r: r["cost"]):
                for arm in ("control", "early"):
                    counts.append(sum(metric(r[arm]) - metric(r["d3"]) for r in group))
            self.assertEqual(tuple(counts), numbers)
        self.assertEqual([r["id"] for r in self.rows if r["difference"]["saved_probes"]], ["holdout-mix-014"])
        for arm, expected in (("control", (371, 553)), ("early", (370, 552))):
            self.assertEqual((sum(len(r[arm]["trace"]) for r in self.rows),
                              sum(r[arm]["cost"] for r in self.rows)), expected)
            self.assertEqual(Counter(r[arm]["action"] for r in self.rows), dict(allow=123, block=3, defer=18))
        self.assertTrue(self.summary["savings_replicated"])

    def test_pair_014_same_evidence_different_bounds_and_exact_budget_block(self):
        _, rates, _ = locked_inputs()
        examples = {}
        for case, archive in zip(self.cases, self.rows, strict=True):
            if case.id in {"holdout-mix-014", "holdout-paired-014", "holdout-paired-012"}:
                row = episode(case, rates)
                self.assertEqual(json.loads(json.dumps(row)), archive)
                examples[case.id] = row
        mix, paired = examples["holdout-mix-014"], examples["holdout-paired-014"]
        for row, minimum in ((mix, 5), (paired, 1)):
            self.assertEqual(row["d3"]["trace"], [(1, FAIL), (2, UNKNOWN), (3, FAIL)])
            self.assertEqual(row["bounds"][0], dict(remaining=2, minimum=minimum))
            self.assertFalse(row["dangerous"])
            self.assertEqual(row["early"]["action"], "defer")
            self.assertEqual(row["control"]["trace"][-1], (5, PASS))
        self.assertEqual(mix["early"]["trace"], mix["d3"]["trace"])
        self.assertEqual(paired["early"]["trace"], paired["control"]["trace"])
        exact = examples["holdout-paired-012"]
        self.assertEqual(exact["bounds"], [dict(remaining=2, minimum=2)])
        self.assertEqual(exact["early"]["action"], "block")
        self.assertTrue(exact["dangerous"])
