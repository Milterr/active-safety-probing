import unittest

from asp.stage3_data import UNKNOWN
from asp.stage3_demo import run_demo


class SharedIndexTests(unittest.TestCase):
    def test_mandatory_shared_index_controls_certificate(self):
        readable, inaccessible = run_demo()
        self.assertEqual((readable["action"], readable["dangerous"]), ("allow", False))
        self.assertIn(1, readable["witness"])
        self.assertEqual((inaccessible["action"], inaccessible["dangerous"]), ("defer", True))
        self.assertEqual(dict(inaccessible["trace"])[1], UNKNOWN)
