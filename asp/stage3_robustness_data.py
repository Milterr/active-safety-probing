"""Matched graph edits that hold the file state and the query schedule fixed."""

import json
from dataclasses import replace

from asp.stage3_data import node_path
from asp.stage3_transfer_data import graph_cases


PAIR_GRAPHS = {
    "long": (
        ((), (), (), ((1,),), ((2,),), ((3,),), ((4,),), ((5,),), ((6,),), ((0, 7, 8),)),
        (0, 1, 1, 1, 2, 2, 1, 1, 2, 0),
        ("target", "fragile", "fragile", "standard", "stable", "standard",
         "standard", "stable", "standard", "root"),
    ),
    "joint": (
        ((), (), (), (), (), ((1,), (2,)), ((3,), (4,)), ((0, 5), (0, 6))),
        (0, 1, 1, 1, 1, 1, 1, 0),
        ("target", "stable", "standard", "stable", "standard", "standard", "standard", "root"),
    ),
    "third": (
        ((), (), (), (), (), ((1,), (2,)), ((3,), (4,)), ((1,), (2,)), ((0, 5, 6, 7),)),
        (0, 2, 1, 2, 1, 2, 2, 1, 0),
        ("target", "fragile", "stable", "fragile", "stable", "standard", "standard", "standard", "root"),
    ),
}
PAIR_SEEDS = {"long": 88177, "joint": 89327, "third": 90311}
# Edit the dependency of one node, redirecting one edge to an already used file.
EDITS = {"long": (4, 2, 1), "joint": (6, 3, 1), "third": (6, 3, 1)}


def matched_cases():
    for template in graph_cases(PAIR_GRAPHS, PAIR_SEEDS, "overlap"):
        parent, old_child, new_child = EDITS[template.family]
        costs = list(template.manifest.costs)
        costs[old_child] = costs[new_child]
        base = replace(template, manifest=replace(template.manifest, costs=tuple(costs)))
        requirements = list(base.manifest.requirements)
        group = requirements[parent]
        requirements[parent] = tuple(tuple(new_child if child == old_child else child for child in options)
                                     for options in group)
        shared_files = dict(base.files)
        path = node_path(parent)
        if path in shared_files:
            data = json.loads(shared_files[path])
            data["requires"] = requirements[parent]
            shared_files[path] = json.dumps(data, sort_keys=True)
        yield replace(base, id=base.id + "-separate", family=base.family + "-separate")
        yield replace(base, id=base.id + "-shared", family=base.family + "-shared", files=shared_files,
                      manifest=replace(base.manifest, requirements=tuple(requirements)))
