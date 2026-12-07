import tempfile
import unittest
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import ABLATIONS, METHODS, episode, paired_interval, training_observations
from asp.stage3_data import PASS, fixtures
from asp.stage3_fixture import safe_after_deletion
from asp.stage3_policy import fit_probabilities


class SharedProtocolTests(unittest.TestCase):
    def test_paired_statistics_use_the_selected_baseline(self):
        baseline_costs = {"adaptive": (2, 4), "fixed": (1, 5), "traverse": (3, 5)}
        rows = [{"id": str(case), "family": "fork", "cost": costs[case], "method": method}
                for method, costs in baseline_costs.items() for case in range(2)]
        self.assertEqual(paired_interval(rows, "cost", "fixed")["delta"], 0)
        self.assertEqual(paired_interval(rows, "cost", "traverse")["delta"], -1)

    def test_cost_and_block_reward_ablations_change_one_parameter(self):
        self.assertEqual(ABLATIONS["cheaper_queries"], {"price": 0.005})
        self.assertEqual(ABLATIONS["no_block_bonus"], {"block_value": 0.0})

    def test_selectors_cannot_turn_unobserved_dependencies_into_a_certificate(self):
        examples = list(fixtures("train"))[:12]
        model = fit_probabilities(training_observations(examples))
        cases = list(fixtures("heldout"))
        for case in cases[:6]:
            expected = safe_after_deletion(case)
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory) / "snapshot"
                materialize(root, case.files)
                for method in METHODS:
                    empty = episode(root, case, 0, method, model, {}, seed=3)
                    self.assertEqual(empty["action"], "defer")
                    row = episode(root, case, 9, method, model, {}, seed=3)
                    if row["action"] == "allow":
                        self.assertTrue(expected)
                        self.assertTrue(row["witness"])
                        self.assertTrue(all(dict(row["trace"])[node] == PASS for node in row["witness"]))
