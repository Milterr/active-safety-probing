"""Read-only, budgeted observations from a materialized synthetic job."""

import json

from asp.benchmark import fixture_path


COSTS = {"config": 1, "local": 2, "mirror": 2, "log": 1}


class ProbeSession:
    def __init__(self, root, case, budget):
        self._root = root
        self._case = case
        self.remaining = budget
        self.trace = []

    def _json(self, name):
        path = fixture_path(self._root, name)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def _inspect(self, name):
        case = self._case
        if name in case["unavailable"]:
            return "unknown"
        if name == "config":
            config = self._json(case["consumer"])
            return "+".join(config["fallbacks"]) if config else "unknown"
        if name == "log":
            log = self._json(case["history"])
            return log["previous_status"] if log else "unknown"
        replica = self._json(f'{case["base"]}/replicas/{name}.json')
        if replica is None or replica["release"] != case["wanted"]:
            return "fail"
        payload = fixture_path(self._root, replica["payload"])
        if not payload.is_file():
            return "fail"
        return "pass" if payload.read_text(encoding="utf-8").strip() == case["wanted"] else "fail"

    def read(self, name):
        cost = COSTS[name]
        if cost > self.remaining or any(prior == name for prior, _ in self.trace):
            raise ValueError(f"Probe cannot be purchased: {name}")
        outcome = self._inspect(name)
        self.remaining -= cost
        self.trace.append((name, outcome))
        return outcome
