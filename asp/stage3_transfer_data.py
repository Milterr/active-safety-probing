"""Unseen graphs and a matched overlap intervention for the transfer test."""

import json
import random

from asp.stage3_data import ROOT_NODE, TARGET, VERSION, Case, Manifest, node_path, RATES


CASES_PER_FAMILY = 72

TEST_GRAPHS = {
    "serial": (
        ((), (), ((1,),), ((2,),), ((3,),), ((0, 4),)),
        (0, 1, 2, 2, 2, 0), ("target", "stable", "standard", "fragile", "stable", "root"),
    ),
    "separate": (
        ((), (), (), (), (), ((1,), (2,)), ((3,), (4,)), ((0, 5, 6),)),
        (0, 2, 1, 2, 1, 2, 2, 0), ("target", "fragile", "stable", "fragile", "stable", "standard", "standard", "root"),
    ),
    "shared": (
        ((), (), (), (), (), ((1,), (2,)), ((1,), (4,)), ((0, 5, 6),)),
        (0, 2, 1, 2, 1, 2, 2, 0), ("target", "fragile", "stable", "fragile", "stable", "standard", "standard", "root"),
    ),
    "staggered": (
        ((), (), (), ((1,),), ((2,),), ((3,),), ((4,),), ((0, 5, 6),)),
        (0, 1, 2, 2, 1, 2, 2, 0), ("target", "stable", "fragile", "standard", "stable", "fragile", "stable", "root"),
    ),
    "bridge": (
        ((), (), (), (), ((1,), (2,)), ((2,), (3,)), ((4, 5),), ((0, 6),)),
        (0, 1, 1, 2, 2, 1, 1, 0), ("target", "stable", "standard", "fragile", "standard", "stable", "stable", "root"),
    ),
    "mesh": (
        ((), (), (), (), ((1, 2),), ((2, 3),), ((1, 3),), ((0, 4, 5), (0, 5, 6))),
        (0, 2, 1, 2, 1, 3, 1, 0), ("target", "stable", "fragile", "standard", "stable", "standard", "stable", "root"),
    ),
}

DEV_GRAPHS = {
    "dev-split": (
        ((), (), ((1,),), (), ((2, 3),), ((0, 4),)),
        (0, 2, 1, 1, 2, 0), ("target", "fragile", "stable", "standard", "standard", "root"),
    ),
    "dev-join": (
        ((), (), (), ((1,),), ((1,), (2,)), ((0, 3), (0, 4))),
        (0, 1, 2, 2, 1, 0), ("target", "stable", "fragile", "standard", "stable", "root"),
    ),
}

TEST_SEEDS = {"serial": 48211, "separate": 49117, "shared": 49117, "staggered": 51809,
              "bridge": 50131, "mesh": 52711}
DEV_SEEDS = {"dev-split": 45613, "dev-join": 46061}


def graph_cases(graphs, seeds, split):
    for family, spec in graphs.items():
        requirements, prices, kinds = spec
        rng = random.Random(seeds[family])
        price_slots = tuple(1 if node == 3 and family in ("separate", "shared") else node
                            for node in range(len(prices)))
        for index in range(CASES_PER_FAMILY):
            costs = tuple(price + int(price > 0 and (slot + index) % 4 == 0)
                          for price, slot in zip(prices, price_slots, strict=True))
            manifest = Manifest(requirements, costs, kinds)
            files = {TARGET: json.dumps({"version": VERSION}),
                     ROOT_NODE: json.dumps({"requires": requirements[-1]}, sort_keys=True)}
            unavailable = []
            for node in range(1, len(requirements) - 1):
                current, outage = RATES[kinds[node]]
                if rng.random() < outage:
                    unavailable.append(node)
                present = rng.random() < current
                stale = rng.random() < 0.65
                if present or stale:
                    files[node_path(node)] = json.dumps(
                        {"version": VERSION if present else VERSION - 1, "requires": requirements[node]},
                        sort_keys=True,
                    )
            yield Case(f"{split}-{family}-{index + 1:03d}", family, manifest, files, tuple(unavailable))


def transfer_cases(split):
    if split == "dev":
        return graph_cases(DEV_GRAPHS, DEV_SEEDS, split)
    if split == "test":
        return graph_cases(TEST_GRAPHS, TEST_SEEDS, split)
    raise ValueError(f"Unknown transfer split: {split}")
