import itertools
import json
import unittest

from asp.d4 import D4, PairModel, play
from asp.d4_compact import CompactD4
from asp.d4_confirm import ARMS, COUNT, PROFILES, assignments, case_for, check_lock, policies
from asp.d4_confirm_audit import truth, verify
from asp.d4_data import LAYOUTS, profile
from asp.stage3_data import FAIL, PASS, UNKNOWN, UNREAD, Manifest
from asp.stage3_policy import OUTCOMES
from asp.stage3_proof import initial_evidence


class CompactPlanning(unittest.TestCase):
    rates = {"x": (.54, .31, .15)}
    graph = Manifest(((), (), (), (), (), ((0, 1, 3), (0, 2, 4))),
                     (0, 1, 2, 1, 1, 0), ("target", "x", "x", "x", "x", "job"))

    def test_all_partial_histories_against_uncompressed_solver(self):
        for rho in (0., .3, .7, 1.):
            model = PairModel(self.graph, self.rates, ((1, 2), (3, 4)), rho)
            baseline, compact = D4(model), CompactD4(model)
            for history in itertools.product((UNREAD, *OUTCOMES), repeat=4):
                state = (FAIL, *history, PASS)
                for left in range(6):
                    self.assertEqual(compact.predict(state, left), baseline.value(state, left, None),
                                     (rho, state, left))

    def test_keep_unknown_and_failed_mates_distinct(self):
        graph = Manifest(((), (), (), ((0, 1),)), (0, 2, 1, 0), ("t", "x", "x", "r"))
        method = CompactD4(PairModel(graph, self.rates, ((1, 2),), .8))
        # A reply on off-path file 2 affects file 1. FAIL and UNKNOWN imply
        # the same P(PASS), but only FAIL increases P(certified block).
        def forecast(y):
            return method.predict((FAIL, UNREAD, y, PASS), 2)
        self.assertAlmostEqual(forecast(PASS)[0], .8 + .2 * .54)
        self.assertAlmostEqual(forecast(FAIL)[1], .8 + .2 * .31)
        self.assertAlmostEqual(forecast(UNKNOWN)[1], .2 * .31)
        self.assertEqual(forecast(FAIL)[0], forecast(UNKNOWN)[0])

    def test_indirect_observation_can_be_worth_buying(self):
        g = Manifest(((), (), (), (), (), ((0, 1, 3),)), (0, 2, 1, 2, 1, 0),
                     ("t", "x", "x", "x", "x", "r"))
        planner = CompactD4(PairModel(g, self.rates, ((1, 2), (3, 4)), .9))
        self.assertIn(planner.choose(initial_evidence(g), 3), (2, 4))
        for y in OUTCOMES:
            row = play(planner, lambda i: y if i in (2, 4) else UNKNOWN, 3)
            self.assertEqual(row["action"], "defer")
            self.assertLessEqual(row["cost"], 3)

    def test_lock_and_separated_catalog(self):
        check_lock()
        schedule = list(assignments())
        self.assertEqual(len(schedule), COUNT)
        self.assertEqual(len({case_for(f, n, i).id for f, n, i in schedule[:5]}), 5)
        self.assertEqual({(f, n) for f, n, _ in schedule}, set(itertools.product(LAYOUTS, PROFILES)))
        self.assertFalse(set(PROFILES).intersection(range(8)))
        for f in LAYOUTS:
            self.assertTrue({profile(f, i) for i in range(8)}.isdisjoint(profile(f, i) for i in PROFILES))

    def test_replay_rejects_mismatched_labels_and_charges(self):
        case = case_for("ring", 0, 0)
        graph, pairs = profile("ring", 0)
        arms = policies(PairModel(graph, {}, pairs, .7), {})
        danger, answers = truth(case)
        row = dict(id=case.id, dangerous=danger,
                   arms={k: play(arms[k], answers.__getitem__, 7) for k in ARMS})
        row = json.loads(json.dumps(row))
        verify(case, row, arms)
        with self.assertRaises(ValueError):
            verify(case, dict(row, dangerous=not danger), arms)
        row["arms"]["D4"]["cost"] += 1
        with self.assertRaises(ValueError):
            verify(case, row, arms)
