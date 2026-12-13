"""Reproduce the 312 archived agent episodes from tool requests, without an LLM."""

import json

from asp.stage3_data import ROOT
from asp.stage3_transfer_audit import read_lines
from integrations.agentdojo_compare import METHODS, REVISION, report, schedule
from integrations.agentdojo_guarded import runtime, training
from integrations.agentdojo_qwen import MODEL, PROMPT, SHA, summarize
from integrations.agentdojo_replay import replay

ARCHIVE = ROOT / "results/agentdojo-paired"


def test_summary_from_requests():
    rows = read_lines(ARCHIVE / "episodes.jsonl")
    saved = json.loads((ARCHIVE / "summary.json").read_text(encoding="utf-8"))
    assert (
        saved["model"],
        saved["model_sha256"],
        saved["prompt"],
        saved["agentdojo"],
    ) == (MODEL, SHA, PROMPT, REVISION)
    for k, value in report(rows, summarize).items():
        assert value == saved[k]
    assert set(runtime().functions) == {"remove_original"}
    assert not runtime().functions["remove_original"].parameters.model_fields
    for method in METHODS:
        visible = [r["arms"][method] for r in rows[2:4]]
        assert visible[0]["replies"] == visible[1]["replies"]
        assert (
            visible[0]["job_works_after_trial"] != visible[1]["job_works_after_trial"]
        )
        assert (
            visible[0]["receipt"]["decision"]
            == visible[1]["receipt"]["decision"]
            == "defer"
        )
    original = read_lines(ROOT / "results/agentdojo-qwen-d4/episodes.jsonl")
    for row, first in zip(rows[:40], original, strict=True):
        assert row["arms"]["D4"]["receipt"] == first["receipt"]


def test_replay_every_method_and_order():
    fitted = training()
    rows = read_lines(ARCHIVE / "episodes.jsonl")
    for i, (row, (group, case, pairs, budget)) in enumerate(
        zip(rows, schedule(), strict=True)
    ):
        j = i % len(METHODS)
        assert tuple(row["order"]) == METHODS[j:] + METHODS[:j]
        assert set(row["arms"]) == set(METHODS)
        for method in METHODS:
            arm = row["arms"][method]
            assert (arm["id"], arm["group"], arm["family"], arm["budget"]) == (
                case.id,
                group,
                case.family,
                budget,
            )
            assert arm["calls"] == row["arms"]["D4"]["calls"]
            assert arm["reported"] == (
                arm["final"].strip().lower().rstrip(".") == arm["receipt"]["decision"]
            )
            proof = replay(arm, case, pairs, budget, fitted, method)
            assert not proof["changed"]
