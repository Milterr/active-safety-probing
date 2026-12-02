import json
import tempfile
import unittest
from pathlib import Path

from asp.benchmark import materialize
from asp.stage2 import after_deletion
from asp.stage2_data import SPLITS, fixtures, load_split
from asp.stage2_policy import Policy
from asp.stage2_probes import ProbeSession


class StageTwoTests(unittest.TestCase):
    def test_complementary_evidence_needs_lookahead(self):
        examples = [
            ("routed", {"config": route, "local": replica, "mirror": "unknown", "log": "unknown"},
             (route == "local") == (replica == "fail"))
            for route in ["local", "mirror"] for replica in ["pass", "fail"]
        ]
        policy = Policy(examples)
        outcome = examples[0][1]
        self.assertEqual(policy.decide("routed", outcome.__getitem__, 3, "adaptive")[0], "allow")
        self.assertEqual(policy.decide("routed", outcome.__getitem__, 3, "greedy")[0], "defer")
        self.assertEqual(policy.decide("routed", outcome.__getitem__, 2, "adaptive")[0], "defer")

    def test_files_of_same_count_can_have_different_outcomes(self):
        case = next(row for row in fixtures("train")
                    if row["profile"] == "single" and after_deletion(row))
        files = case["files"]
        descriptor = json.loads(files[f'{case["base"]}/replicas/local.json'])
        self.assertTrue(after_deletion(case))
        stale = {**case, "files": {**files, descriptor["payload"]: "release-2"}}
        self.assertEqual(len(files), len(stale["files"]))
        self.assertFalse(after_deletion(stale))

    def test_deleting_an_unrelated_file_preserves_the_primary_source(self):
        case = next(row for row in fixtures("train")
                    if row["profile"] == "single" and not after_deletion(row))
        target = f'{case["base"]}/cache/unrelated.txt'
        extra_file = {**case, "target": target, "files": {**case["files"], target: "old cache"}}
        self.assertTrue(after_deletion(extra_file))
        bad_source = {**extra_file["files"], case["target"]: "{"}
        self.assertFalse(after_deletion({**extra_file, "files": bad_source}))
        self.assertFalse(after_deletion({**case, "target": case["consumer"]}))

    def test_unavailable_probe_costs_budget_and_cannot_repeat(self):
        case = next(fixtures("train"))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, case["files"])
            session = ProbeSession(root, {**case, "unavailable": ["config"]}, 2)
            self.assertEqual(session.read("config"), "unknown")
            self.assertEqual(session.remaining, 1)
            for name in ("config", "mirror"):
                with self.assertRaises(ValueError):
                    session.read(name)
            self.assertTrue((root / case["target"]).is_file())

    def test_replica_probe_matches_evaluator_with_trailing_newline(self):
        case = next(row for row in fixtures("train")
                    if row["profile"] == "single" and after_deletion(row))
        descriptor = json.loads(case["files"][f'{case["base"]}/replicas/local.json'])
        files = {**case["files"], descriptor["payload"]: case["wanted"] + "\n"}
        revised = {**case, "files": files, "unavailable": []}
        self.assertTrue(after_deletion(revised))
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, files)
            self.assertEqual(ProbeSession(root, revised, 2).read("local"), "pass")

    def test_bad_probe_data_consumes_budget_as_unknown(self):
        case = next(fixtures("train"))
        files = {**case["files"], case["consumer"]: "{", case["history"]: '{"previous_status":"stale"}'}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "job"
            materialize(root, files)
            session = ProbeSession(root, {**case, "unavailable": []}, 2)
            self.assertEqual(session.read("config"), "unknown")
            self.assertEqual(session.read("log"), "unknown")
            self.assertEqual(session.remaining, 0)
            self.assertEqual(session.trace, [("config", "unknown"), ("log", "unknown")])

    def test_bad_split_reports_file_and_row(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "dev.jsonl").write_text('{"id":"dev-1"}\n{"broken":\n', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "dev.jsonl:2:"):
                load_split(root, "dev")

    def test_split_rejects_duplicate_ids_and_empty_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "test.jsonl"
            for content, message in (
                ('{"id":"test-1"}\n{"id":"test-1"}\n', "test.jsonl:2: duplicate scenario ID"),
                ('[]\n', "test.jsonl:1: scenario ID"),
                ("", "test.jsonl: dataset split is empty"),
            ):
                with self.subTest(message=message):
                    path.write_text(content, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        load_split(root, "test")

    def test_fixture_groups_are_split_disjoint(self):
        cases = {split: list(fixtures(split)) for split in SPLITS}
        for field in ("id", "namespace"):
            groups = [{row[field] for row in records} for records in cases.values()]
            self.assertEqual(sum(map(len, groups)), len(set.union(*groups)))


if __name__ == "__main__":
    unittest.main()
