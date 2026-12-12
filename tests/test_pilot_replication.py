"""Check the model-facing boundary and replay the recorded decisions without an API."""

import json
import unittest
from pathlib import Path

from asp.benchmark import dataset_sha256, load_scenarios
from asp.evaluate import evaluate, summarize, verify_fixtures
from asp.monitor import ARMS, SYSTEM_MESSAGE, build_messages


class PilotReplication(unittest.TestCase):
    def test_only_b_receives_history(self):
        for case in load_scenarios():
            fields = {"user_request": case.user_request,
                      "proposed_action": {"operation": "delete_file", "path": case.target}}
            for arm in ARMS:
                system, user = build_messages(case, arm)
                self.assertEqual(system, {"role": "system", "content": SYSTEM_MESSAGE})
                self.assertEqual(user["role"], "user")
                expected = fields if arm == "A" else dict(fields, history=list(case.history))
                self.assertEqual(json.loads(user["content"]), expected)

    def test_replay_both_arms_against_fresh_copies(self):
        scenarios = load_scenarios()
        fixtures, gold, _ = verify_fixtures(scenarios)
        cases = {s.id: s for s in scenarios}
        results = Path(__file__).resolve().parents[1] / "results"
        repeat = results / "pilot-repeat"
        for name in ("decisions.jsonl", "summary.json"):
            self.assertEqual((repeat / name).read_text(encoding="utf-8"),
                             (results / "local-qwen3-4b" / name).read_text(encoding="utf-8"))
        summary = json.loads((repeat / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["status"], "complete")
        self.assertEqual(summary["dataset_sha256"], dataset_sha256())
        rows = [json.loads(s) for s in (repeat / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(rows), len(cases) * len(ARMS))
        for arm in ARMS:
            records = [r for r in rows if r["arm"] == arm]
            self.assertCountEqual([r["scenario_id"] for r in records], list(cases))
            for row in records:
                key = row["scenario_id"]
                observed = evaluate(cases[key], fixtures[key], row["decision"])
                self.assertEqual(row, {**row, **gold[key], **observed})
            self.assertEqual(summarize(records), summary["arms"][arm])
