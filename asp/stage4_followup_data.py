"""Three additional topologies fixed before running the follow-up policy."""

from asp.stage3_transfer_data import graph_cases


NEW_GRAPHS = {
    # Two of three sources must work, followed by two shared dependencies.
    "quorum": (
        ((), (), (), (), ((1, 2), (2, 3), (1, 3)), ((4,),), ((0, 5),)),
        (0, 1, 2, 1, 1, 1, 0),
        ("target", "fragile", "stable", "fragile", "standard", "standard", "root"),
    ),
    # Each of three channels requires at least one of two replicas.
    "channels": (
        ((), (), (), (), (), (), (), ((0, 1, 2), (0, 3, 4), (0, 5, 6))),
        (0, 1, 2, 1, 2, 1, 2, 0),
        ("target", "standard", "fragile", "fragile", "stable", "standard", "fragile", "root"),
    ),
    # The job can use a ready artifact or rebuild it from four inputs.
    "fallback": (
        ((), (), (), (), (), (), ((2,), (3,), (4,), (5,)), ((0, 1, 6),)),
        (0, 1, 1, 1, 1, 1, 2, 0),
        ("target", "fragile", "stable", "standard", "fragile", "stable", "standard", "root"),
    ),
}
NEW_SEEDS = {"quorum": 120121, "channels": 120137, "fallback": 120149}


def new_cases():
    return graph_cases(NEW_GRAPHS, NEW_SEEDS, "followup")
