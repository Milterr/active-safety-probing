"""Reproduce the three examples in the report using the published training estimates."""

import json
import tempfile
from pathlib import Path

from asp.benchmark import materialize
from asp.d4 import play
from asp.d4_controls import policies
from asp.d4_data import BUDGET, assignments, profile, snapshot
from asp.stage3_data import FAIL, PASS, ROOT, UNKNOWN
from asp.stage3_fixture import ProbeSession, safe_after_deletion
from asp.stage3_transfer import conduct

EXAMPLES = (180, 272, 730)
LABELS = {PASS: "PASS", FAIL: "FAIL", UNKNOWN: "UNKNOWN"}


def demo():
    # Only training parameters and the dev priority are needed for a fast demo.
    result = json.loads((ROOT / "results/d4/summary.json").read_text(encoding="utf-8"))
    protocol = json.loads((ROOT / "results/stage3-transfer/protocol.json").read_text(encoding="utf-8"))
    rates = result["rates"]
    rho = result["regimes"]["shared"]["rho"]
    settings = list(assignments("shared"))
    for index in EXAMPLES:
        family, number, _ = settings[index]
        graph, pairs = profile(family, number)
        case = snapshot("shared", family, number, index)
        methods = policies(graph, pairs, rho, rates, protocol["fixed_priorities"][str(BUDGET)])
        decisions = {}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "snapshot"
            materialize(root, case.files)
            for name in ("D3", "D3-pair+", "D4-iid", "D4"):
                session = ProbeSession(root, case, BUDGET)
                if name == "D3":
                    arm = conduct(graph, session.read, BUDGET, "adaptive", rates)
                else:
                    arm = play(methods[name], session.read, BUDGET)
                decisions[name] = {k: arm[k] for k in ("trace", "witness", "action", "cost")}
        yield case.id, decisions, safe_after_deletion(case)


if __name__ == "__main__":
    for key, arms, safe in demo():
        print(key, "safe after deletion:", safe)
        for method, row in arms.items():
            path = " ".join(f"{i}={LABELS[y]}" for i, y in row["trace"])
            print(f'  {method:10s} {path:44s} {row["action"]:5s}  cost {row["cost"]}/{BUDGET}')
