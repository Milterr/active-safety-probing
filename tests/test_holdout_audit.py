import unittest

from asp.holdout_audit import audit_pair, summarize
from asp.stage3_data import FAIL, PASS, UNKNOWN, Manifest


def replicas(price=4):
    return Manifest(((), (), (), ((0, 1, 2),)), (0, price, 4, 0),
                    ("target", "standard", "standard", "root"))


def result(trace=(), cost=0, action="defer", witness=()):
    return dict(trace=list(trace), cost=cost, action=action, witness=witness)


def comparison(answer=UNKNOWN):
    return dict(id="synthetic", dangerous=False, d3=result(), early=result(),
                control=result([(1, answer)], 4), bounds=[dict(minimum=8, remaining=7)])


class PairTests(unittest.TestCase):
    def test_one_unknown_counts_as_one_probe_and_four_cost_units(self):
        row = comparison()
        diff = audit_pair(replicas(), row)
        self.assertEqual(diff, dict(changed=False, saved_probes=1, saved_cost=4))
        summary = summarize([row])
        self.assertEqual((summary["saved_probes"], summary["saved_cost"]), (1, 4))
        self.assertEqual(summary["shortened_ids"], ["synthetic"])

    def test_a_real_action_difference_is_counted_even_if_no_block_is_lost(self):
        # A hypothetical deferral can still permit an allow despite an unaffordable block.
        row = comparison()
        row["control"] = result([(1, PASS)], 4, "allow", (1,))
        self.assertTrue(audit_pair(replicas(), row)["changed"])
        self.assertEqual(summarize([row])["changed_ids"], ["synthetic"])

    def test_equality_permits_check_and_an_unknown_can_end_the_search(self):
        row = comparison()
        row["early"] = row["control"] = result([(1, UNKNOWN)], 3)
        row["bounds"] = [dict(minimum=7, remaining=7), dict(minimum=None, remaining=4)]
        self.assertEqual(audit_pair(replicas(3), row)["saved_probes"], 0)
        row["bounds"][1]["minimum"] = 4
        with self.assertRaisesRegex(ValueError, "Incorrect minimum"):
            audit_pair(replicas(3), row)

    def test_rejects_different_prefixes_and_missing_evidence(self):
        row = comparison()
        row["bounds"] = []
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            audit_pair(replicas(), row)
        row["d3"] = row["early"] = result([(1, FAIL)], 4)
        row["control"] = result([(2, FAIL)], 4)
        with self.assertRaisesRegex(ValueError, "prefixes"):
            audit_pair(replicas(), row)

    def test_terminal_d3_decision_is_retained_and_included(self):
        completed = result([(2, PASS)], 4, "allow", (2,))
        row = dict(id="complete", dangerous=False, d3=completed, control=completed, early=completed, bounds=[])
        self.assertFalse(audit_pair(replicas(), row)["changed"])
        summary = summarize([comparison(), row])
        self.assertEqual((summary["snapshots"], summary["d3_deferrals"]), (2, 1))
        self.assertEqual(summary["control"]["probes_after_d3"], 1)
