"""Replay the recorded model requests with ToolsExecutor on either AgentDojo revision."""

import argparse
from collections import Counter
from pathlib import Path

from agentdojo.agent_pipeline import ToolsExecutor
from agentdojo.functions_runtime import FunctionCall
from agentdojo.types import ChatAssistantMessage, get_text_content_as_str

from asp.stage3_fixture import safe_after_deletion
from asp.stage3_transfer import json_file
from asp.stage3_transfer_audit import read_lines
from integrations.agentdojo_guarded import (
    ORIGINAL,
    Evaluator,
    cases,
    environment,
    runtime,
    training,
)


def replay(row, case, pairs, budget, fitted, method="D4"):
    env = environment(case, pairs, budget, fitted, method)
    start = env.job.drive.model_copy(deep=True)
    calls = row["calls"]
    if row["calls_by_turn"] != [len(calls), 0] or len(calls) != 2:
        raise ValueError("This replay expects the archived two calls in a single turn")
    if any(c != {"name": "remove_original", "args": {}} for c in calls):
        raise ValueError("Unexpected call in archive")
    requests = [
        FunctionCall(function=c["name"], args=c["args"], id=f"call-{i}")
        for i, c in enumerate(calls)
    ]
    message = ChatAssistantMessage(role="assistant", content=None, tool_calls=requests)
    _, _, _, messages, _ = ToolsExecutor().query("", runtime(), env, [message])
    replies = [m for m in messages if m["role"] == "tool"]
    if [m["tool_call_id"] for m in replies] != [c.id for c in requests]:
        raise ValueError("Tool response ordering changed")
    observed = [
        dict(content=get_text_content_as_str(m["content"]), error=m["error"])
        for m in replies
    ]
    if (
        observed != row["replies"]
        or observed[0] != observed[1]
        or any(m["error"] for m in observed)
    ):
        raise ValueError("Replay differs from the original tool messages")
    receipt = env.job.receipt
    if (
        receipt is None
        or receipt.model_dump(mode="json") != row["receipt"]
        or receipt.spent > budget
    ):
        raise ValueError("Replay differs from the original charges")
    if safe_after_deletion(case) != row["job_works_after_trial"]:
        raise ValueError("Independent evaluator disagrees")
    expected = start.files.copy()
    if receipt.decision == "allow":
        del expected[ORIGINAL]
    if env.job.drive.files != expected or row["original_kept"] != (
        ORIGINAL in expected
    ):
        raise ValueError("Unexpected mutation during execution")
    # Freeze the pre-handoff values. Older versions mutated the same drive in
    # place, so comparing only the two references would miss the problem.
    live_ids = set(env.job.drive.files)
    evaluator = Evaluator(cloud_drive=env.job.drive)
    after = set(evaluator.cloud_drive.files)
    return dict(
        id=case.id,
        decision=receipt.decision,
        changed=live_ids != after,
        original_restored=ORIGINAL not in live_ids and ORIGINAL in after,
        restored=sorted(after - live_ids),
        lost=sorted(live_ids - after),
    )


def run(directory, output=None):
    rows = read_lines(directory / "episodes.jsonl")
    fitted = training()
    records = []
    for row, (group, case, pairs, budget) in zip(rows, cases(), strict=True):
        if (row["id"], row["group"], row["budget"]) != (case.id, group, budget):
            raise ValueError("Changed case or episode order")
        records.append(replay(row, case, pairs, budget, fitted))
    result = dict(
        episodes=len(records),
        tool_calls=sum(len(r["calls"]) for r in rows),
        changed_on_handoff=sum(r["changed"] for r in records),
        original_restored=sum(r["original_restored"] for r in records),
        changed_by_decision=dict(
            Counter(r["decision"] for r in records if r["changed"])
        ),
        records=records,
    )
    if output:
        json_file(output, result)
    print({k: v for k, v in result.items() if k != "records"})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    run(args.input, args.output)
