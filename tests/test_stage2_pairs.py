import json
import unittest
from collections import defaultdict

from asp.stage2 import after_deletion
from asp.stage2_data import encode
from asp.stage2_pairs import PAIR_FILE, fixtures_for_pairs


class PairTests(unittest.TestCase):
    def test_registered_pairs_have_equal_counts_and_opposite_outcomes(self):
        serialized = PAIR_FILE.read_text(encoding="utf-8")
        self.assertEqual(serialized, encode(fixtures_for_pairs()))
        pairs = defaultdict(list)
        for line in serialized.splitlines():
            case = json.loads(line)
            pairs[case["pair_id"]].append(case)
        self.assertEqual(len(pairs), 6)
        self.assertTrue(any(case["suite"] == "chained" for cases in pairs.values() for case in cases))
        for cases in pairs.values():
            first, second = cases
            self.assertEqual(len(first["files"]), len(second["files"]))
            self.assertNotEqual(after_deletion(first), after_deletion(second))
