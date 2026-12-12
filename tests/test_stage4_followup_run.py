import json
import unittest

from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, encode
from asp.stage3_transfer import fingerprint
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import transfer_cases
from asp.stage4_followup_data import new_cases
from asp.stage4_followup_run import summarize


class PairedResults(unittest.TestCase):
    def test_paired_trajectories_and_totals(self):
        folder = ROOT / "results/stage4-followup"
        report = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(report["budget"], 7)
        reference = {r["id"]: r for r in read_lines(ROOT / "results/stage4/decisions.jsonl")
                     if r["budget"] == 7 and r["method"] == "adaptive"}
        possible = {r["id"] for r in read_lines(ROOT / "results/stage4/dangerous-defers.jsonl")
                    if r["budget"] == 7 and r["method"] == "adaptive" and r["group"] == "remaining"}
        for group, source, expected in (("exploratory", transfer_cases("test"), (432, 86, 42, 682)),
                                        ("new", new_cases(), (216, 29, 16, 201))):
            cases = list(source)
            rows = read_lines(folder / f"{group}.jsonl")
            self.assertEqual(report[group]["sha256"], fingerprint(cases))
            if group == "new":
                self.assertEqual((folder / "new-fixtures.jsonl").read_text(encoding="utf-8"), encode(cases))
            for case, row in zip(cases, rows, strict=True):
                self.assertEqual((row["id"], row["family"]), (case.id, case.family))
                before, after = row["base"], row["final"]
                for arm in (before, after):
                    audit_record(dict(arm, id=case.id, budget=7), case.manifest)
                    self.assertNotEqual(arm["action"], "allow" if row["dangerous"] else "block")
                self.assertEqual(after["trace"][:len(before["trace"])], before["trace"])
                if before["action"] != "defer":
                    self.assertEqual(after, {k: before[k] for k in after})
                if group == "exploratory":
                    self.assertEqual(dict(before, id=case.id, family=case.family, dangerous=row["dangerous"]),
                                     reference[case.id])
                    if before["action"] == "defer" and after["action"] == "block":
                        self.assertIn(case.id, possible)
            totals = summarize(rows)
            self.assertEqual(report[group]["overall"], totals)
            self.assertEqual((len(rows), totals["base"]["dangerous_defers"], totals["defer_to_block"],
                              totals["extra_cost"]), expected)
            self.assertEqual(totals["defer_to_allow"], 0)
            for name in {case.family for case in cases}:
                self.assertEqual(report[group]["by_family"][name],
                                 summarize([r for r in rows if r["family"] == name]))
