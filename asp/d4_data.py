"""Public layouts and private, seeded file states for the D4 comparison."""

import json
from hashlib import sha256
from random import Random

from asp.stage3_data import Case, Manifest, RATES, ROOT_NODE, TARGET, VERSION, node_path

# Eight real files per layout. Node 0 is the target and 9 is the job.
LAYOUTS = {
    # Two services each need an indexed copy.
    "services": ((), (), (), (), (), ((1,),), ((2,),), ((3,),), ((4,),), ((0, 5, 6), (0, 7, 8))),
    # Four alternatives, each requiring a private index.
    "indexes": ((), (), (), (), (), ((1,),), ((2,),), ((3,),), ((4,),), ((0, 5, 6, 7, 8),)),
    # Four shards, each has two copies.
    "shards": ((),) * 9 + (((0, 1, 2), (0, 3, 4), (0, 5, 6), (0, 7, 8)),),
    # Four overlapping backup segments.
    "ring": ((), (), (), (), (), ((1,), (2,)), ((2,), (3,)), ((3,), (4,)), ((4,), (1,)), ((0, 5, 6, 7, 8),)),
    # Cache hit or a rebuild with three groups of source files.
    "cache": ((),) * 9 + (((0, 1, 2, 3), (0, 1, 4, 5), (0, 1, 6, 7, 8)),),
    # One mandatory key, three choices of data, two of index and two of schema.
    "key": ((),) * 9 + (((0, 1), (0, 2, 3, 4), (0, 5, 6), (0, 7, 8)),),
    # Three independent rebuilds of different lengths.
    "rebuild": ((), (), (), (), ((2,),), ((3,),), ((1,),), ((4,),), ((5,),), ((0, 6, 7, 8),)),
    # Two pipelines with a common tail.
    "tail": ((), (), (), ((1,),), ((2,),), ((3,),), ((4,),), ((5, 6),), ((7,),), ((0, 8),)),
}
PROFILES = 8
BUDGET = 7
# Public protocol constants, never passed to a selector.
REGIMES = {"shared": (0.70, 6144), "independent": (0., 2048)}
MASTER = "f3278a60e9e573df093fa68f3e0077a5d2210cda"


def rng_for(label):
    return Random(int.from_bytes(sha256(f"{MASTER}/{label}".encode()).digest(), "big"))


def profile(family, number):
    rng = rng_for(f"layout/{family}/{number}")
    ids = list(range(1, 9))
    rng.shuffle(ids)
    pairs = tuple(zip(ids[::2], ids[1::2]))
    types = ["stable", "standard", "fragile", ("stable", "standard", "fragile")[number % 3]]
    kinds = ["target"] + [""] * 8 + ["root"]
    for (a, b), kind in zip(pairs, types, strict=True):
        kinds[a] = kinds[b] = kind
    prices = [1, 1, 1, 1, 2, 2, 2, 3]
    rng.shuffle(prices)
    return Manifest(LAYOUTS[family], (0, *prices, 0), tuple(kinds)), pairs


def draw(rng, kind):
    current, outage = RATES[kind]
    return rng.random() < current, rng.random() < outage, rng.random() < .65


def sample(rng, kind, share):
    first = draw(rng, kind)
    second = draw(rng, kind)
    return first, first if rng.random() < share else second


def calibration(regime):
    """Separate training pairs. Expose read results, never the sharing coin."""
    rng = rng_for(f"train/{regime}")
    for _ in range(1536):
        kind = rng.choice(sorted(RATES))
        a, b = sample(rng, kind, REGIMES[regime][0])
        yield kind, tuple(3 if outage else 1 if current else 2 for current, outage, _ in (a, b))


def estimate_coupling(training, rates):
    # P(equal) = rho + (1 - rho) sum_y p_y^2.
    excess = scale = 0.
    for kind, (a, b) in training:
        chance = sum(p * p for p in rates[kind])
        excess += (a == b) - chance
        scale += 1 - chance
    return min(1., max(0., excess / scale))


def assignments(regime):
    # Each independent episode draws a template and profile with replacement.
    rng = rng_for(f"allocation/{regime}")
    for index in range(REGIMES[regime][1]):
        yield rng.choice(sorted(LAYOUTS)), rng.randrange(PROFILES), index


def snapshot(regime, family, number, index):
    graph, pairs = profile(family, number)
    key = f"{regime}-{index:05d}"
    rng = rng_for(f"test/{key}")
    files = {TARGET: json.dumps({"version": VERSION}),
             ROOT_NODE: json.dumps({"requires": graph.requirements[-1]}, sort_keys=True)}
    unavailable = []
    for a, b in pairs:
        outcomes = sample(rng, graph.kinds[a], REGIMES[regime][0])
        for node, (valid, outage, stale) in zip((a, b), outcomes, strict=True):
            if outage:
                unavailable.append(node)
            if valid or stale:
                files[node_path(node)] = json.dumps(
                    {"requires": graph.requirements[node], "version": VERSION if valid else VERSION - 1},
                    sort_keys=True)
    return Case(key, family, graph, files, tuple(sorted(unavailable)))
