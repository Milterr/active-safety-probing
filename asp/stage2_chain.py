"""Fixture extension for replica descriptors that reveal one further dependency."""

import json
import random

from asp.benchmark import fixture_path
from asp.stage2_data import CHANNELS, fixtures
from asp.stage2_probes import COSTS, ProbeSession


RESOURCES = ("index", "schema")
CHAIN_COSTS = {**COSTS, "index": 1, "schema": 2}
CHAIN_SPLITS = {
    "train": (8127, 720, ("render", "archive", "sync")),
    "dev": (10403, 240, ("transfer", "compile-x", "ledger-x")),
    "test": (21517, 300, ("snapshot", "import", "assemble")),
}


def chained_fixtures(split):
    rng = random.Random(CHAIN_SPLITS[split][0] + 71)
    for case in fixtures(split, CHAIN_SPLITS):
        case["id"] = "chain-" + case["id"]
        files = case["files"]
        base = case["base"]
        for resource in RESOURCES:
            path = f"{base}/dependencies/{resource}.txt"
            files[path] = case["wanted"] if rng.random() < 0.79 else "release-2"
            outage_chance = 0.23 if case["profile"] == "degraded" else 0.06
            if rng.random() < outage_chance:
                case["unavailable"].append(resource)
        for channel in CHANNELS:
            path = f"{base}/replicas/{channel}.json"
            descriptor = json.loads(files[path])
            descriptor["requires"] = rng.choice(RESOURCES)
            files[path] = json.dumps(descriptor)
        yield case


class ChainSession(ProbeSession):
    costs = CHAIN_COSTS

    def _inspect(self, name):
        case = self._case
        if name in RESOURCES:
            if name in case["unavailable"]:
                return "unknown"
            resource = fixture_path(self._root, f'{case["base"]}/dependencies/{name}.txt')
            valid = resource.is_file() and resource.read_text(encoding="utf-8").strip() == case["wanted"]
            return "pass" if valid else "fail"
        outcome = super()._inspect(name)
        if name in CHANNELS and outcome == "pass":
            descriptor = self._json(f'{case["base"]}/replicas/{name}.json')
            dependency = descriptor.get("requires")
            return f"requires:{dependency}" if dependency in RESOURCES else "unknown"
        return outcome
