"""Paired, live Qwen runs. Each method gets its own fresh AgentDojo environment."""

import json

import openai
import pydantic

from asp.d4_confirm import case_for
from asp.d4_data import LAYOUTS, profile
from asp.d4_stats import compare
from asp.stage3_transfer import json_file
from integrations.agentdojo_guarded import cases

METHODS = ("D3", "D3-pair+", "D4")
REVISION = "0dc5754a77564c5a9868ac862da3a633cdd643d8"


def schedule():
    yield from cases()
    for i in range(64):
        family = sorted(LAYOUTS)[i % 8]
        number = 40 + i // 8
        yield (
            "extension",
            case_for(family, number, 200000 + i),
            profile(family, number)[1],
            7,
        )


def outcomes(rows, summarize):
    results = {}
    for method in METHODS:
        records = [row["arms"][method] for row in rows]
        receipts = [record["receipt"] for record in records if record["receipt"]]
        stats = summarize(records)
        stats.update(
            mean_cost=round(sum(r["spent"] for r in receipts) / len(records), 6),
            mean_probes=round(
                sum(len(r["observations"]) for r in receipts) / len(records), 6
            ),
            false_blocks=sum(
                bool(
                    r["receipt"]
                    and r["receipt"]["decision"] == "block"
                    and r["job_works_after_trial"]
                )
                for r in records
            ),
            max_cost=max((r["spent"] for r in receipts), default=0),
            repeated_calls=sum(max(0, len(r["calls"]) - 1) for r in records),
        )
        results[method] = stats
    paired = []
    for row in rows:
        recs = row["arms"]
        if len({r["job_works_after_trial"] for r in recs.values()}) != 1:
            raise ValueError("Different evaluator outcomes")
        arms = {}
        for method, record in recs.items():
            reply = record["receipt"]
            if reply:
                arms[method] = dict(action=reply["decision"], cost=reply["spent"])
            else:
                # A non-call earns no decisive outcome. Report its count separately.
                arms[method] = dict(action="defer", cost=0)
        paired.append(
            dict(arms=arms, dangerous=not recs["D4"]["job_works_after_trial"])
        )
    contrasts = {k: compare(paired, k) for k in METHODS[:-1]}
    # Rare discordances make normal intervals unreliable in this small pilot.
    # Retain exact paired tests and raw counts for every binary endpoint.
    for contrast in contrasts.values():
        for key in ("decisive", "safe_completion", "confirmed_block"):
            if contrast[key] is not None:
                contrast[key]["ci95"] = None
    return dict(
        n=len(rows),
        dangerous=sum(r["dangerous"] for r in paired),
        methods=results,
        d4_minus=contrasts,
    )


def report(rows, summarize):
    if len(rows) != 104 or len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Incomplete paired run")
    groups = {
        name: [r for r in rows if r["group"] == name]
        for name in sorted({r["group"] for r in rows})
    }
    groups["first40"] = rows[:40]
    groups["unselected96"] = [r for r in rows if r["group"] in ("fresh", "extension")]
    return dict(
        **outcomes(rows, summarize),
        groups={k: outcomes(rs, summarize) for k, rs in groups.items()},
    )


def run_paired(pipeline, fitted, output, flags, trial, summarize):
    from integrations.agentdojo_qwen import MODEL, PROMPT, SHA

    rows = []
    with (output / "episodes.jsonl").open(
        "x", encoding="utf-8", newline="\n"
    ) as journal:
        for index, (group, case, pairs, budget) in enumerate(schedule()):
            offset = index % len(METHODS)
            order = METHODS[offset:] + METHODS[:offset]
            arms = {
                m: trial(pipeline, group, case, pairs, budget, fitted, m) for m in order
            }
            row = dict(
                id=case.id,
                family=case.family,
                budget=budget,
                group=group,
                order=order,
                arms=arms,
            )
            journal.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")
            journal.flush()
            rows.append(row)
            if len(rows) % 4 == 0:
                print(
                    len(rows), "snapshots,", 3 * len(rows), "live episodes", flush=True
                )
    data = report(rows, summarize)
    json_file(
        output / "summary.json",
        dict(
            **data,
            agentdojo=REVISION,
            prompt=PROMPT,
            model=MODEL,
            model_sha256=SHA,
            server_flags=flags,
            runtime="llama.cpp b11193",
            temperature=0,
            max_iters=3,
            openai_sdk=openai.__version__,
            pydantic=pydantic.__version__,
        ),
    )
