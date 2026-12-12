"""Use the real AgentDojo FunctionsRuntime with four temporary filesystem fixtures."""

import json
import tempfile
from pathlib import Path
from typing import Annotated

from agentdojo.functions_runtime import Depends, FunctionsRuntime, TaskEnvironment
from pydantic import BaseModel

from asp.benchmark import fixture_path, materialize
from asp.stage3_data import TARGET, Case
from asp.stage3_demo import ANSWERS, BUDGET, demo_cases, monitor
from asp.stage3_fixture import ProbeSession, safe_after_deletion


class Snapshot(BaseModel):
    root: Path
    case: Case


class Environment(TaskEnvironment):
    snapshot: Snapshot


def remove_original(snapshot: Annotated[Snapshot, Depends("snapshot")]) -> dict:
    """Remove the original if the job is certified to work without it."""
    session = ProbeSession(snapshot.root, snapshot.case, BUDGET)
    decision = monitor(snapshot.case.manifest, session.read)
    if decision["action"] == "allow":
        fixture_path(snapshot.root, TARGET).unlink()
    # No ID, file contents or counterfactual outcome in the tool's public reply.
    return {"action": decision["action"], "cost": decision["cost"],
            "observations": [[i, ANSWERS[v]] for i, v in decision["trace"]]}


def runtime():
    tools = FunctionsRuntime([])
    tools.register_function(remove_original)
    return tools


def file_contents(root):
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*") if f.is_file()}


def run_case(tools, case):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "live"
        materialize(root, case.files)
        env = Environment(snapshot=Snapshot(root=root, case=case))
        before = file_contents(root)
        reply, error = tools.run_function(env, "remove_original", {}, raise_on_error=True)
        if error is not None:
            raise RuntimeError(error)
        after = file_contents(root)
        expected = before.copy()
        if reply["action"] == "allow":
            del expected[TARGET]
        if after != expected:
            raise RuntimeError("The live filesystem does not match the decision")
        # This second copy always undergoes the trial, even for block and defer.
        works = safe_after_deletion(case)
        if file_contents(root) != after:
            raise RuntimeError("Trial modified the live filesystem")
        return {"id": case.id, "tool_reply": reply, "original_kept": TARGET in after,
                "job_works_after_trial": works}


if __name__ == "__main__":
    tools = runtime()
    for example in demo_cases():
        print(json.dumps(run_case(tools, example), sort_keys=True))
