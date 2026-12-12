"""Check the specific counterexamples in the report on physical snapshots."""

import tempfile
import unittest
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3_data import FAIL, UNKNOWN, ROOT
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_robustness_data import matched_cases
from asp.stage3_transfer import receipts
from asp.stage3_transfer_audit import read_lines
from asp.stage3_transfer_data import transfer_cases
from asp.stage3_transfer_policy import ceiling_witness
from asp.stage4_cases import check_diagnosis
from asp.stage4_diagnostics import diagnose


def observe(case):
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary) / "snapshot"
        materialize(root, case.files)
        return receipts(root, case)


class ReportExamples(unittest.TestCase):
    def test_deferral_examples_and_stopping_conditions(self):
        cases = {c.id: c for c in transfer_cases("test")}
        records = {(r["id"], r["budget"]): r for r in read_lines(ROOT / "results/stage4/decisions.jsonl")
                   if r["method"] == "adaptive"}
        scenarios = [
            ("test-separate-002", 7, "remaining", 3, 1, [2]),
            ("test-shared-013", 7, "unavailable", 5, None, []),
            ("test-shared-030", 7, "reorder", 0, 1, [2]),
            ("test-separate-036", 5, "higher_budget", 5, 6, [1, 3]),
        ]
        for key, budget, group, residual, cost, failures in scenarios:
            case = cases[key]
            self.assertFalse(safe_after_deletion(case))
            row, answers = records[key, budget], observe(case)
            detail = diagnose(case.manifest, row, answers)
            check_diagnosis(case.manifest, answers, row, detail)
            self.assertEqual(detail["stop"], "no_affordable_allow_path")
            self.assertEqual((detail["group"], detail["remaining"], detail["extra_cost"]),
                             (group, residual, cost))
            self.assertEqual(list(detail["extra_failures"]), failures)
            if group == "remaining":
                self.assertEqual(row["trace"], [[1, UNKNOWN], [3, FAIL]])
            elif group == "unavailable":
                self.assertEqual(row["trace"], [[1, UNKNOWN]])
                self.assertEqual(detail["unrefuted_even_offline"], [(1, 2, 5)])

    def test_common_dependency_changes_cost_or_physical_outcome(self):
        cases = {c.id: c for c in matched_cases()}
        for name, expected in (("joint-008", [(True, 9), (True, 7)]),
                               ("third-007", [(True, 6), (False, None)])):
            pair = [cases[f"overlap-{name}-{arm}"] for arm in ("separate", "shared")]
            a, b = pair
            self.assertEqual(a.manifest.costs, b.manifest.costs)
            self.assertEqual(a.manifest.kinds, b.manifest.kinds)
            self.assertEqual(observe(a), observe(b))
            self.assertEqual([(safe_after_deletion(c), ceiling_witness(c.manifest, observe(c))[0])
                              for c in pair], expected)
