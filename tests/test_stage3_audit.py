import unittest

from asp.stage3_audit import audit_record
from asp.stage3_data import fixtures


class AuditTests(unittest.TestCase):
    def test_unaudited_allow_cannot_be_recorded(self):
        graph = next(fixtures("train")).manifest
        trace = {"id": "test", "budget": 3, "cost": 0, "trace": [], "witness": []}
        audit_record({**trace, "action": "defer"}, graph)
        with self.assertRaisesRegex(ValueError, "Incorrect verdict"):
            audit_record({**trace, "action": "allow"}, graph)
