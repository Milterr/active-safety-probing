import json
import unittest

from asp.d4_check import verify
from asp.d4_data import assignments, snapshot
from asp.d4_demo import demo
from asp.d4_run import LOCK, hashes
from asp.d4_stats import PRIMARY, mcnemar, summary
from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines


class Results(unittest.TestCase):
    def test_precommitted_sources_and_paired_result(self):
        self.assertEqual(hashes(), json.loads(LOCK.read_text(encoding="utf-8")))
        data = json.loads((ROOT / "results/d4/summary.json").read_text(encoding="utf-8"))
        self.assertEqual(PRIMARY, data["primary"])
        for regime, expected in (("shared", (115, 35)), ("independent", (50, 19))):
            rows = read_lines(ROOT / f"results/d4/{regime}.jsonl")
            current = summary(rows)
            saved = data["regimes"][regime]
            for key, value in current.items():
                self.assertEqual(value, saved[key])
            main = current["d4_minus"][PRIMARY]["decisive"]
            self.assertEqual((main["wins"], main["losses"]), expected)
            self.assertLess(main["p_exact"], .05)
            self.assertFalse(current["passes"])  # Lower bound below the one-point criterion.
            for result in current["methods"].values():
                self.assertEqual((result["unsafe"], result["false_blocks"]), (0, 0))

    def test_mcnemar_and_empty_discordance(self):
        self.assertEqual(mcnemar(0, 0), 1)
        self.assertEqual(mcnemar(5, 0), .0625)
        self.assertEqual(mcnemar(0, 5), mcnemar(5, 0))

    def test_demo_matches_released_journal_including_d3(self):
        rows = read_lines(ROOT / "results/d4/shared.jsonl")
        for key, methods, safe in demo():
            row = rows[int(key.split("-")[-1])]
            self.assertEqual(row["id"], key)
            self.assertEqual(row["dangerous"], not safe)
            for name, decision in methods.items():
                self.assertEqual(json.loads(json.dumps(decision)), row["arms"][name])

    def test_reject_incorrect_paid_response(self):
        case = snapshot("shared", *next(assignments("shared")))
        row = read_lines(ROOT / "results/d4/shared.jsonl")[0]
        verify(case, row)
        row["arms"]["D4"]["trace"][0][1] = 2
        with self.assertRaises(ValueError):
            verify(case, row)
