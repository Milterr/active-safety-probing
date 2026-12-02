import json
import tempfile
import unittest
from pathlib import Path

from asp.benchmark import materialize
from asp.stage2 import after_deletion
from asp.stage2_chain import ChainSession, chained_fixtures
from asp.stage2_followup import choose_threshold, follow_route, guard


class FollowupTests(unittest.TestCase):
    def test_replica_reveals_required_file(self):
        case = next(row for row in chained_fixtures("train")
                    if row["profile"] == "single" and after_deletion(row))
        descriptor = json.loads(case["files"][f'{case["base"]}/replicas/local.json'])
        dependency = descriptor["requires"]
        path = f'{case["base"]}/dependencies/{dependency}.txt'
        broken = {**case, "files": {**case["files"], path: "release-2"}, "unavailable": []}
        self.assertFalse(after_deletion(broken))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, broken["files"])
            session = ChainSession(root, broken, 4)
            follow_route(session, case["profile"], follow_dependencies=True)
            self.assertEqual(session.trace, [("local", f"requires:{dependency}"), (dependency, "fail")])
            self.assertEqual(session.remaining, 2 - session.costs[dependency])

    def test_guard_threshold_comes_from_validation_tradeoff(self):
        rows = [
            {"action": "allow", "support_n": 2, "dangerous": True, "spent": 4},
            {"action": "allow", "support_n": 3, "dangerous": False, "spent": 4},
        ]
        threshold, scores = choose_threshold(rows)
        self.assertEqual(threshold, 3)
        self.assertEqual(scores[1]["dangerous_allows"], 1)
        self.assertEqual(guard(rows[0], threshold)["action"], "defer")
        self.assertEqual(guard(rows[1], threshold)["action"], "allow")


if __name__ == "__main__":
    unittest.main()
