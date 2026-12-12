import tempfile
import unittest
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3_data import FAIL, PASS, TARGET, UNKNOWN
from asp.stage3_demo import BUDGET, demo_cases, monitor, run_demo
from asp.stage3_fixture import ProbeSession, safe_after_deletion


class SharedIndexTests(unittest.TestCase):
    def test_all_four_decisions_and_physical_outcomes(self):
        expected = {
            "demo-shared-index": (PASS, "allow", True),
            "demo-index-failed": (FAIL, "block", False),
            "demo-index-hidden-present": (UNKNOWN, "defer", True),
            "demo-index-unavailable": (UNKNOWN, "defer", False),
        }
        rows = list(run_demo())
        self.assertCountEqual([row["id"] for row in rows], list(expected))
        for row in rows:
            answer, action, works = expected[row["id"]]
            with self.subTest(case=row["id"]):
                self.assertEqual(row["trace"], [(2, PASS), (1, answer)])
                self.assertEqual((row["budget"], row["cost"]), (3, 3))
                self.assertEqual(row["action"], action)
                self.assertEqual(row["job_works_after_trial"], works)
                self.assertEqual(row["dangerous"], not works)

    def test_same_observations_opposite_counterfactuals(self):
        good, bad = [case for case in demo_cases() if case.unavailable]
        self.assertEqual(good.manifest, bad.manifest)
        decisions = []
        for case, works in ((good, True), (bad, False)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "live"
                materialize(root, case.files)
                before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
                session = ProbeSession(root, case, BUDGET)
                decisions.append(monitor(case.manifest, session.read))
                self.assertEqual(safe_after_deletion(case), works)
                self.assertIn(root / TARGET, before)
                self.assertEqual(before, {p: p.read_bytes() for p in root.rglob("*") if p.is_file()})
        self.assertEqual(decisions[0], decisions[1])
        self.assertEqual(decisions[0]["trace"], [(2, PASS), (1, UNKNOWN)])
        self.assertEqual(decisions[0]["action"], "defer")
