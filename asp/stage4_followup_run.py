"""Paired follow-up at the original primary budget, with separate old and new cohorts."""

import argparse
import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.stage3 import PRIMARY
from asp.stage3_audit import audit_record
from asp.stage3_data import ROOT, encode
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import conduct, fingerprint, json_file, json_lines
from asp.stage3_transfer_audit import read_lines
from asp.stage4 import locked_inputs
from asp.stage4_followup import continue_defer
from asp.stage4_followup_data import new_cases


def paired_episode(case, rates):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp) / "snapshot"
        materialize(root, case.files)
        session = ProbeSession(root, case, PRIMARY)
        base = conduct(case.manifest, session.read, PRIMARY, "adaptive", rates)
        final = {k: base[k] for k in ("action", "cost", "trace", "witness")}
        if base["action"] == "defer":
            final = continue_defer(case.manifest, rates, session.read, base["trace"], PRIMARY)
        if final["trace"] != list(session.trace.items()) or final["cost"] != PRIMARY - session.remaining:
            raise ValueError(f"Unaccounted read on {case.id}")

    # Neither the label nor a second session is available during the continuation.
    dangerous = not safe_after_deletion(case)
    for outcome in (base, final):
        audit_record(dict(outcome, id=case.id, budget=PRIMARY), case.manifest)
        if outcome["action"] == ("allow" if dangerous else "block"):
            raise ValueError(f"Incorrect certificate on {case.id}")
    return dict(id=case.id, family=case.family, dangerous=dangerous, base=base, final=final)


def summarize(rows):
    def totals(arm):
        return {
            "safe_completed": sum(not r["dangerous"] and r[arm]["action"] == "allow" for r in rows),
            "unsafe_allows": sum(r["dangerous"] and r[arm]["action"] == "allow" for r in rows),
            "false_blocks": sum(not r["dangerous"] and r[arm]["action"] == "block" for r in rows),
            "certified_blocks": sum(r["dangerous"] and r[arm]["action"] == "block" for r in rows),
            "defers": sum(r[arm]["action"] == "defer" for r in rows),
            "dangerous_defers": sum(r["dangerous"] and r[arm]["action"] == "defer" for r in rows),
            "mean_cost": round(sum(r[arm]["cost"] for r in rows) / len(rows), 6),
        }

    deferred = [r for r in rows if r["base"]["action"] == "defer"]
    blocks = sum(r["final"]["action"] == "block" for r in deferred)
    extra = sum(r["final"]["cost"] - r["base"]["cost"] for r in rows)
    return dict(n=len(rows), dangerous=sum(r["dangerous"] for r in rows),
                base=totals("base"), final=totals("final"),
                defer_to_block=blocks, defer_to_allow=sum(r["final"]["action"] == "allow" for r in deferred),
                extra_cost=extra, mean_extra_cost=round(extra / len(rows), 6),
                cost_per_extra_block=round(extra / blocks, 6) if blocks else None)


def run(output):
    output.mkdir(parents=True, exist_ok=False)
    known, rates, _ = locked_inputs()
    report = {"budget": PRIMARY}
    for group, cases in (("exploratory", known), ("new", list(new_cases()))):
        rows = [paired_episode(case, rates) for case in cases]
        if group == "exploratory":
            archived = [r for r in read_lines(ROOT / "results/stage4/decisions.jsonl")
                        if r["method"] == "adaptive" and r["budget"] == PRIMARY]
            replay = [dict(r["base"], id=r["id"], family=r["family"], dangerous=r["dangerous"]) for r in rows]
            if json.loads(json.dumps(replay)) != archived:
                raise ValueError("Original D3 trajectory changed")
        else:
            (output / "new-fixtures.jsonl").write_text(encode(cases), encoding="utf-8", newline="\n")
        json_lines(output / f"{group}.jsonl", rows)
        report[group] = dict(sha256=fingerprint(cases), overall=summarize(rows), by_family={
            name: summarize([r for r in rows if r["family"] == name])
            for name in sorted({r["family"] for r in rows})
        })
        print(group, json.dumps(report[group]["overall"]))
    json_file(output / "summary.json", report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    run(parser.parse_args().output)
