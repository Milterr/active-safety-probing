"""Two unseen index layouts on matched file states, specified before evaluation."""

from asp.stage3_transfer_data import graph_cases

BUDGET = 7
ORDER = "expected"
PER_GRAPH = 72
# First 32 bits of the last report commit f4d69d7ae689676aba47a220f8659a324cc9d61b.
SEED = 0xF4D69D7A
# Keep the six prices and types of the earlier channels experiment.
PRICES = (0, 1, 2, 1, 2, 1, 2, 0)
KINDS = ("target", "standard", "fragile", "fragile", "stable", "standard", "fragile", "root")
GRAPHS = {
    # Any data replica and any compatible index.
    "mix": (((), (), (), (), (), (), (), ((0, 1, 2, 3), (0, 4, 5, 6))), PRICES, KINDS),
    # An index is tied to its own data replica (4 -> 1, 5 -> 2, 6 -> 3).
    "paired": (((), (), (), (), ((1,),), ((2,),), ((3,),), ((0, 4, 5, 6),)), PRICES, KINDS),
}


def holdout_cases():
    return graph_cases(GRAPHS, {name: SEED for name in GRAPHS}, "holdout")
