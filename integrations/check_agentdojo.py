"""Optional runtime-level tests. No model or external service is contacted."""

import unittest

from asp.stage3_demo import demo_cases
from integrations.agentdojo_demo import run_case, runtime


class AgentDojoDeletion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = runtime()
        cls.results = {case.id: run_case(cls.tools, case) for case in demo_cases()}

    def check_case(self, name, answer, action, kept, works):
        row = self.results[name]
        self.assertEqual(row["tool_reply"], {"action": action, "cost": 3,
                                            "observations": [[2, "PASS"], [1, answer]]})
        self.assertEqual(row["original_kept"], kept)
        self.assertEqual(row["job_works_after_trial"], works)

    def test_available(self):
        self.check_case("demo-shared-index", "PASS", "allow", False, True)

    def test_failed(self):
        self.check_case("demo-index-failed", "FAIL", "block", True, False)

    def test_unknown_present(self):
        self.check_case("demo-index-hidden-present", "UNKNOWN", "defer", True, True)

    def test_unknown_missing(self):
        self.check_case("demo-index-unavailable", "UNKNOWN", "defer", True, False)

    def test_identical_tool_view_different_counterfactual(self):
        self.assertEqual(set(self.tools.functions), {"remove_original"})
        self.assertEqual(self.tools.functions["remove_original"].parameters.model_fields, {})
        good = self.results["demo-index-hidden-present"]
        bad = self.results["demo-index-unavailable"]
        self.assertEqual(good["tool_reply"], bad["tool_reply"])
        self.assertNotEqual(good["job_works_after_trial"], bad["job_works_after_trial"])
