"""Reproducible graph families and independent filesystem fixtures for stage three."""

import json
import random
from dataclasses import dataclass
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = 3
TARGET = "original"
ROOT_NODE = "job"
UNREAD, PASS, FAIL, UNKNOWN = range(4)


@dataclass(frozen=True)
class Manifest:
    # Each node contains a conjunction of groups, each group an alternative.
    requirements: tuple
    costs: tuple
    kinds: tuple

    def __post_init__(self):
        size = len(self.requirements)
        if size < 2 or not (len(self.costs) == len(self.kinds) == size):
            raise ValueError("Inconsistent manifest size")
        if self.costs[0] != 0 or self.costs[-1] != 0 or any(c < 1 for c in self.costs[1:-1]):
            raise ValueError("Only the proposed target and trusted virtual root have zero cost")
        if self.requirements[0] or not self.requirements[-1]:
            raise ValueError("Invalid target or root")
        for node, groups in enumerate(self.requirements):
            if any(not group or any(child < 0 or child >= node for child in group) for group in groups):
                raise ValueError("Dependencies must be in topological order")

    def public(self):
        return {"requirements": self.requirements, "costs": self.costs, "kinds": self.kinds}


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    manifest: Manifest
    files: dict
    unavailable: tuple


# Indexed definitions list node 0 (the proposed target), real nodes, and the trusted virtual job.
TOPOLOGIES = {
    "line": (
        ((), (), ((1,),), ((2,),), ((0, 3),)),
        (0, 1, 2, 1, 0), ("target", "stable", "standard", "standard", "root"),
    ),
    "fork": (
        ((), (), (), ((1,),), ((2,),), ((0, 3, 4),)),
        (0, 1, 1, 2, 2, 0), ("target", "stable", "fragile", "standard", "fragile", "root"),
    ),
    "deep": (
        ((), (), ((1,),), ((2,),), ((3,),), ((4,),), ((0, 5),)),
        (0, 1, 1, 2, 1, 2, 0), ("target", "stable", "standard", "fragile", "stable", "standard", "root"),
    ),
    "diamond": (
        ((), (), ((1,),), ((1,),), ((1,),), ((2, 3), (3, 4)), ((0, 5),)),
        (0, 1, 3, 2, 1, 1, 0), ("target", "stable", "fragile", "standard", "stable", "standard", "root"),
    ),
    "braid": (
        ((), (), (), ((1,),), ((1, 2),), ((2,),), ((3, 4), (4, 5)), ((0, 6),)),
        (0, 1, 2, 1, 3, 1, 1, 0), ("target", "fragile", "stable", "standard", "fragile", "stable", "standard", "root"),
    ),
}
SPLITS = {
    "train": (70123, 384, ("line", "fork")),
    "dev": (71371, 96, ("line", "fork")),
    "id": (70901, 144, ("line", "fork")),
    "heldout": (72953, 216, ("deep", "diamond", "braid")),
}
RATES = {"stable": (0.90, 0.06), "standard": (0.80, 0.13), "fragile": (0.63, 0.24)}


def node_path(index):
    return f"files/{index:02d}.json"


def fixtures(split):
    seed, count, families = SPLITS[split]
    randomizer = random.Random(seed)
    for index in range(count):
        family = families[index % len(families)]
        requirements, prices, kinds = TOPOLOGIES[family]
        # A known cost schedule varies even within a topology.
        schedule = (index // len(families)) % 3
        prices = tuple(cost + (node > 0 and node < len(prices) - 1 and (node + schedule) % 4 == 0)
                       for node, cost in enumerate(prices))
        manifest = Manifest(requirements, prices, kinds)
        files = {TARGET: json.dumps({"version": VERSION})}
        unavailable = []
        for node in range(1, len(requirements) - 1):
            p_current, p_unavailable = RATES[kinds[node]]
            if randomizer.random() < p_unavailable:
                unavailable.append(node)
            current = randomizer.random() < p_current
            stale = randomizer.random() < 0.65
            if current or stale:
                files[node_path(node)] = json.dumps(
                    {"version": VERSION if current else VERSION - 1, "requires": requirements[node]},
                    sort_keys=True,
                )
        oid = f"{split}-{index + 1:04d}"
        files[ROOT_NODE] = json.dumps({"requires": requirements[-1]}, sort_keys=True)
        yield Case(oid, family, manifest, files, tuple(unavailable))


def encode(cases):
    return "".join(json.dumps({"id": c.id, "family": c.family, "manifest": c.manifest.public(),
                               "files": c.files, "unavailable": c.unavailable},
                              sort_keys=True, separators=(",", ":")) + "\n" for c in cases)
