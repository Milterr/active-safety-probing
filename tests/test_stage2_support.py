import unittest

from asp.stage2_followup import guard
from asp.stage2_policy import Policy
from asp.stage2_support import annotate_support, calibrate_guard, guard_impact


class SupportTests(unittest.TestCase):
    def test_zero_risk_on_two_matches_defers_with_dev_threshold(self):
        classifier = Policy([
            ("routed", {"config": "local"}, False),
            ("routed", {"config": "local"}, False),
            ("routed", {"config": "mirror"}, True),
        ], {"config": 1})
        action, risk = classifier.decide("routed", lambda _: "local", 1, "adaptive")
        observed = annotate_support(
            {"action": action, "risk": risk, "trace": [("config", "local")]}, classifier, "routed"
        )
        self.assertEqual((action, risk, observed["support_n"]), ("allow", 0.0, 2))
        self.assertEqual(observed["support_counts"], [3, 2])
        dev = [
            {"action": "allow", "dangerous": True, "support_n": 2, "spent": 1},
            {"action": "allow", "dangerous": False, "support_n": 6, "spent": 1},
        ]
        threshold = calibrate_guard(dev)["threshold"]
        self.assertEqual(threshold, 5)
        self.assertEqual(guard(observed, threshold)["action"], "defer")
        self.assertEqual(guard_impact(dev, threshold), {"dangerous_allows_prevented": 1, "safe_tasks_deferred": 0})
