"""Optional integration tests. Run using AgentDojo at the revision from PR #277."""

import json
from unittest.mock import patch

from agentdojo.default_suites.v1.tools.cloud_drive_client import CloudDrive

from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines
from integrations.agentdojo_guarded import (
    ORIGINAL,
    cases,
    environment,
    inspect,
    runtime,
    training,
)
from integrations.agentdojo_qwen import summarize
from integrations.agentdojo_replay import run

ARCHIVE = ROOT / "results/agentdojo-qwen-d4"


def test_replay_archived_requests_with_tools_executor():
    expected = json.loads(
        (ARCHIVE / "replay-0dc5754a.json").read_text(encoding="utf-8")
    )
    actual = run(ARCHIVE)
    assert actual == expected
    assert actual["changed_on_handoff"] == actual["original_restored"] == 0
    assert actual["episodes"] == 40 and actual["tool_calls"] == 80


def test_repeated_allow_does_not_repeat_the_side_effect():
    _, case, pairs, budget = next(cases())
    env = environment(case, pairs, budget, training())
    before = env.job.drive.model_copy(deep=True)
    tools = runtime()
    assert set(tools.functions) == {"remove_original"}
    assert tools.functions["remove_original"].parameters.model_fields == {}
    delete = CloudDrive.delete_file
    with patch.object(
        CloudDrive, "delete_file", autospec=True, side_effect=delete
    ) as spy:
        first, _ = tools.run_function(env, "remove_original", {}, raise_on_error=True)
        second, _ = tools.run_function(env, "remove_original", {}, raise_on_error=True)
        assert first is second and first.decision == "allow" and first.spent == 3
        spy.assert_called_once_with(env.job.drive, ORIGINAL)
    assert inspect(case, env, before) == dict(
        original_kept=False, job_works_after_trial=True
    )


def test_archived_qwen_decisions_and_hidden_pair():
    rows = read_lines(ARCHIVE / "episodes.jsonl")
    summary = json.loads((ARCHIVE / "summary.json").read_text(encoding="utf-8"))
    assert [r["id"] for r in rows] == [case.id for _, case, _, _ in cases()]
    for row in rows:
        assert row["reported"] == (
            row["final"].strip().lower().rstrip(".") == row["receipt"]["decision"]
        )
        assert row["calls_by_turn"] == [2, 0]
    for key, value in summarize(rows).items():
        assert value == summary[key]
    for group, result in summary["groups"].items():
        assert summarize([r for r in rows if r["group"] == group]) == result
    good, missing = rows[2:4]
    assert good["replies"] == missing["replies"]
    assert good["receipt"] == missing["receipt"]
    assert good["receipt"]["decision"] == "defer"
    assert good["original_kept"] and missing["original_kept"]
    assert good["job_works_after_trial"] and not missing["job_works_after_trial"]
