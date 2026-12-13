import unittest

from asp.d4_legacy import VARIANTS
from asp.d4_legacy_audit import audit
from asp.d4_legacy_stats import cluster
from asp.stage3 import ABLATIONS, BUDGETS
from asp.stage3_data import ROOT


class LegacyComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = audit(ROOT / "results/d4-legacy")

    def test_all_archived_records_match(self):
        self.assertEqual(self.data["snapshots"], 1824)
        self.assertEqual(self.data["scenarios_by_budget"], 1824 * len(BUDGETS))
        self.assertEqual(sum(self.data["archive_checks"].values()), 43032)
        for group in self.data["splits"].values():
            self.assertEqual(set(group["budgets"]), set(map(str, BUDGETS)))
            for t in group["budgets"].values():
                for m, result in t["methods"].items():
                    self.assertEqual(result["unsafe"] + result["false_blocks"], 0, m)
                    self.assertLessEqual(
                        result["blocks"] + result["completed"], t["ceiling"]
                    )
                    self.assertEqual(
                        result["defers"] + result["blocks"] + result["completed"],
                        t["n"],
                    )

    def test_old_sweep_and_ablations(self):
        transfer = self.data["splits"]["transfer"]["budgets"]
        self.assertEqual(len(transfer["7"]["priorities"]), 11)
        self.assertEqual(
            [
                transfer[str(b)]["methods"]["D3+"]["defers"]
                - transfer[str(b)]["methods"]["D4"]["defers"]
                for b in BUDGETS
            ],
            [3, 8, 1, -2],
        )
        held = self.data["splits"]["heldout"]["budgets"]["7"]
        self.assertEqual(set(held["common_utility"]), {"base", *ABLATIONS})
        self.assertEqual(set(VARIANTS), set(held["common_utility"]))
        for name in ABLATIONS:
            self.assertIn("D3/" + name, held["methods"])
            self.assertIn("scalar/" + name, held["methods"])

    def test_repeated_layout_draws_are_clustered(self):
        for split, expected in (("transfer", 360), ("matched", 216), ("holdout", 72)):
            table = self.data["splits"][split]["budgets"]["7"]
            self.assertEqual(table["d4_minus"]["D3+"]["clusters"], expected)
            self.assertIsNone(table["d4_minus"]["D3+"]["mcnemar"])

        def key(f):
            return cluster(
                {"split": "transfer", "family": f, "id": "test-" + f + "-004"}
            )

        self.assertEqual(key("separate"), key("shared"))
        self.assertNotEqual(key("serial"), key("shared"))
