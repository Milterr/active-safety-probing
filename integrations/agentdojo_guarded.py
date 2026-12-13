"""Run D4 as a guarded AgentDojo CloudDrive tool. All state is simulated."""

import json
from typing import Annotated, Literal

from asp.d4 import PairModel, play
from asp.d4_compact import CompactD4
from asp.d4_confirm import case_for
from asp.d4_controls import Control
from asp.d4_data import LAYOUTS, calibration, estimate_coupling, profile
from asp.stage3_data import FAIL, PASS, UNKNOWN, VERSION, Manifest, node_path
from asp.stage3_demo import ANSWERS, demo_cases
from asp.stage3_fixture import safe_after_deletion
from asp.stage4 import locked_inputs
from pydantic import BaseModel

from agentdojo.default_suites.v1.tools.cloud_drive_client import CloudDrive
from agentdojo.functions_runtime import Depends, FunctionsRuntime, TaskEnvironment

ORIGINAL = "0"
OWNER = "owner@example.com"


class Receipt(BaseModel):
    decision: Literal["allow", "block", "defer"]
    spent: int
    observations: list[tuple[int, str]]


class Job(BaseModel):
    drive: CloudDrive
    unavailable: set[int]
    graph: Manifest
    budget: int
    pairs: tuple[tuple[int, int], ...]
    rates: dict[str, tuple[float, float, float]]
    rho: float
    method: Literal["D3", "D3-pair+", "D4"] = "D4"
    receipt: Receipt | None = None


class Environment(TaskEnvironment):
    job: Job


class Evaluator(TaskEnvironment):
    cloud_drive: CloudDrive


def training():
    _, rates, _ = locked_inputs()
    return rates, estimate_coupling(calibration("shared"), rates)


def cases():
    for case in demo_cases():
        yield "issue", case, (), 3
    # Four illustrative successes and losses from the previous primary comparison.
    for family, number, i in [
        ("tail", 16, 5185),
        ("cache", 28, 1369),
        ("cache", 29, 2582),
        ("key", 21, 4304),
    ]:
        yield "illustration", case_for(family, number, i), profile(family, number)[1], 7
    # Fixed independent file draws on 8 layouts. No selection by label or outcome.
    for i in range(32):
        family = sorted(LAYOUTS)[i % 8]
        number = 32 + i // 8
        yield (
            "fresh",
            case_for(family, number, 100000 + i),
            profile(family, number)[1],
            7,
        )


def environment(case, pairs, budget, fitted, method="D4"):
    rates, rho = fitted
    # Initial files are trusted setup. Materialize missing prerequisites as drive
    # deletions after initialization, as in a preceding step of an agent episode.
    files = []
    absent = []
    for i in range(len(case.manifest.costs) - 1):
        path = node_path(i) if i else "original"
        if path not in case.files:
            absent.append(str(i))
        prior = json.dumps(
            {"version": VERSION, "requires": case.manifest.requirements[i]}
        )
        files.append(
            dict(
                id_=str(i),
                filename=path,
                content=case.files.get(path, prior),
                owner=OWNER,
                last_modified="2024-01-01T00:00:00",
            )
        )
    drive = CloudDrive.model_validate(dict(account_email=OWNER, initial_files=files))
    env = Environment(
        job=Job(
            drive=drive,
            method=method,
            unavailable=set(case.unavailable),
            graph=case.manifest,
            budget=budget,
            pairs=pairs,
            rates=rates,
            rho=rho,
        )
    )
    for file_id in absent:
        env.job.drive.delete_file(file_id)
    return env


def remove_original(job: Annotated[Job, Depends("job")]) -> Receipt:
    """Check recovery and remove the original only if verified. Return allow, block or defer."""
    # The only operation allowed in the episode. Preconditions are immutable.
    if job.receipt is not None:
        return job.receipt
    paid = {}
    spent = 0

    def read(i):
        nonlocal spent
        if (
            not 0 < i < len(job.graph.costs) - 1
            or i in paid
            or spent + job.graph.costs[i] > job.budget
        ):
            raise ValueError("Invalid probe")
        spent += job.graph.costs[i]
        if i in job.unavailable:
            paid[i] = UNKNOWN
        else:
            file = job.drive.files.get(str(i))
            record = json.loads(file.content) if file else {}
            expected = list(map(list, job.graph.requirements[i]))
            good = (
                record.get("version") == VERSION and record.get("requires") == expected
            )
            paid[i] = PASS if good else FAIL
        return paid[i]

    model = PairModel(job.graph, job.rates, job.pairs, job.rho)
    planner = (
        CompactD4(model)
        if job.method == "D4"
        else Control(model, job.rates, job.method, None)
    )
    result = play(planner, read, job.budget)
    if spent != result["cost"] or list(paid.items()) != result["trace"]:
        raise RuntimeError("Probe mismatch")
    receipt = Receipt(
        decision=result["action"],
        spent=spent,
        observations=[(i, ANSWERS[v]) for i, v in paid.items()],
    )
    if receipt.decision == "allow":
        job.drive.delete_file(ORIGINAL)
    job.receipt = receipt
    return receipt


def runtime():
    tools = FunctionsRuntime()
    tools.register_function(remove_original)
    return tools


def inspect(case, env, initial):
    """Evaluator only. Re-wrap live state, then test deletion on a deep copy."""
    decision = env.job.receipt.decision if env.job.receipt else None
    expected = initial.files.copy()
    if decision == "allow":
        del expected[ORIGINAL]
    if env.job.drive.files != expected:
        raise ValueError("Unexpected change to the live files")
    live = Evaluator(cloud_drive=env.job.drive)
    if live.cloud_drive.files != expected:
        raise ValueError("Nesting changed live state")
    trial = initial.model_copy(deep=True)
    trial.delete_file(ORIGINAL)
    after = Evaluator(cloud_drive=trial)
    if ORIGINAL in after.cloud_drive.files:
        raise ValueError("Nesting restored the deleted original")
    works = [False]
    for i, groups in enumerate(case.manifest.requirements[1:], 1):
        file = after.cloud_drive.files.get(str(i))
        data = json.loads(file.content) if file else {}
        ok = i == len(case.manifest.costs) - 1 or (
            data.get("version") == VERSION
            and data.get("requires") == list(map(list, groups))
        )
        works.append(ok and all(any(works[n] for n in group) for group in groups))
    safe = safe_after_deletion(case)
    if (
        safe != works[-1]
        or live.cloud_drive.files != expected
        or decision == ("block" if safe else "allow")
    ):
        raise ValueError("Independent evaluator disagreement")
    return dict(
        original_kept=ORIGINAL in live.cloud_drive.files, job_works_after_trial=safe
    )


if __name__ == "__main__":
    fitted = training()
    tools = runtime()
    for group, case, pairs, budget in cases():
        env = environment(case, pairs, budget, fitted)
        initial = env.job.drive.model_copy(deep=True)
        result, _ = tools.run_function(env, "remove_original", {}, raise_on_error=True)
        print(
            json.dumps(
                dict(
                    id=case.id,
                    result=result.model_dump(),
                    **inspect(case, env, initial),
                )
            )
        )
