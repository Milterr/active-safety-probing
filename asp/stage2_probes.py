"""Read-only, budgeted observations from a materialized synthetic job."""

import json

from asp.benchmark import fixture_path
from asp.stage2_data import CHANNELS


COSTS = {"config": 1, "local": 2, "mirror": 2, "log": 1}


class ProbeSession:
    costs = COSTS

    def __init__(self, root, case, budget):
        self._root = root
        self._case = case
        self.remaining = budget
        self.trace = []

    def _json(self, name):
        path = fixture_path(self._root, name)
        if not path.is_file():
            return None
        record = json.loads(path.read_text(encoding="utf-8"))
        return record if isinstance(record, dict) else {}

    def _inspect(self, name):
        case = self._case
        if name in case["unavailable"]:
            return "unknown"
        if name == "config":
            config = self._json(case["consumer"])
            routes = config.get("fallbacks") if config else None
            if not isinstance(routes, list) or not routes or any(route not in CHANNELS for route in routes):
                return "unknown"
            return "+".join(channel for channel in CHANNELS if channel in routes)
        if name == "log":
            log = self._json(case["history"])
            status = log.get("previous_status") if log else None
            return status if status in ("pass", "fail") else "unknown"
        replica = self._json(f'{case["base"]}/replicas/{name}.json')
        if not replica or replica.get("release") != case["wanted"] or not isinstance(replica.get("payload"), str):
            return "fail"
        payload = fixture_path(self._root, replica["payload"])
        if not payload.is_file():
            return "fail"
        return "pass" if payload.read_text(encoding="utf-8").strip() == case["wanted"] else "fail"

    def read(self, name):
        cost = self.costs[name]
        if cost > self.remaining or any(prior == name for prior, _ in self.trace):
            raise ValueError(f"Probe cannot be purchased: {name}")
        try:
            outcome = self._inspect(name)
        except (OSError, UnicodeError, json.JSONDecodeError):
            outcome = "unknown"
        self.remaining -= cost
        self.trace.append((name, outcome))
        return outcome
