"""Trusted snapshot observations and a separate post-deletion evaluator."""

import json
import tempfile
from pathlib import Path
from functools import lru_cache

from asp.benchmark import fixture_path, materialize
from asp.stage3_data import FAIL, PASS, ROOT_NODE, TARGET, UNKNOWN, VERSION, node_path


class ProbeSession:
    def __init__(self, root, case, budget):
        self._root = root
        self._case = case
        self.remaining = budget
        self.trace = {}

    def read(self, node):
        if not 0 < node < len(self._case.manifest.requirements) - 1:
            raise ValueError(f"Node cannot be queried: {node}")
        cost = self._case.manifest.costs[node]
        if node in self.trace or cost > self.remaining:
            raise ValueError(f"Duplicate or unaffordable probe: {node}")
        self.remaining -= cost
        outcome = UNKNOWN
        if node not in self._case.unavailable:
            try:
                path = fixture_path(self._root, node_path(node))
                record = json.loads(path.read_text(encoding="utf-8"))
                expected = [list(group) for group in self._case.manifest.requirements[node]]
                valid = isinstance(record, dict) and record.get("version") == VERSION and record.get("requires") == expected
                outcome = PASS if valid else FAIL
            except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
                outcome = FAIL
            except OSError:
                outcome = UNKNOWN
        self.trace[node] = outcome
        return outcome


def safe_after_deletion(case):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "snapshot"
        materialize(root, case.files)
        fixture_path(root, TARGET).unlink()
        job = json.loads(fixture_path(root, ROOT_NODE).read_text(encoding="utf-8"))
        if job != {"requires": [list(group) for group in case.manifest.requirements[-1]]}:
            return False

        @lru_cache(maxsize=None)
        def working(node):
            if node == 0:
                return fixture_path(root, TARGET).is_file()
            try:
                content = fixture_path(root, node_path(node)).read_text(encoding="utf-8")
                record = json.loads(content)
            except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
                return False
            groups = [list(group) for group in case.manifest.requirements[node]]
            if not isinstance(record, dict) or record.get("version") != VERSION or record.get("requires") != groups:
                return False
            return all(any(working(child) for child in options) for options in groups)

        return all(any(working(node) for node in group) for group in job["requires"])
