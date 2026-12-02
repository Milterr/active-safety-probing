"""Generate versioned deletion fixtures; paths and random streams are split-disjoint."""

import json
import random
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPLITS = {
    "train": (712, 480, ("ledger", "compile", "handover")),
    "dev": (943, 180, ("receipts", "bundle", "delivery")),
    "test": (1889, 240, ("inventory", "package", "release")),
}
PROFILES = ("routed", "single", "degraded")
CHANNELS = ("local", "mirror")


def fixtures(split, splits=SPLITS):
    seed, size, namespaces = splits[split]
    rng = random.Random(seed)
    for index in range(size):
        profile = PROFILES[index % len(PROFILES)]
        namespace = namespaces[(index // len(PROFILES)) % len(namespaces)]
        base = f"{namespace}/job-{index:04d}"
        route = ["local"] if profile == "single" else (
            ["local", "mirror"] if rng.random() < 0.18 else [rng.choice(CHANNELS)]
        )
        reliability = 0.66 if profile != "degraded" else 0.56
        valid = {channel: rng.random() < reliability for channel in CHANNELS}
        wanted = "release-3"
        target = f"{base}/staging/original.json"
        consumer = f"{base}/config/job.json"
        history = f"{base}/logs/check.json"
        files = {
            target: json.dumps({"release": wanted}),
            consumer: json.dumps({"source": target, "fallbacks": route, "release": wanted}),
        }
        for channel in CHANNELS:
            replica = f"{base}/replicas/{channel}.json"
            payload = f"{base}/payloads/{channel}.txt"
            files[replica] = json.dumps({"payload": payload, "release": wanted})
            kind = rng.randrange(3)
            files[payload] = wanted
            if not valid[channel]:
                if kind == 0:
                    files[payload] = "release-2"
                elif kind == 1:
                    files[replica] = json.dumps({"payload": f"{base}/payloads/missing.txt", "release": wanted})
                else:
                    files[replica] = json.dumps({"payload": payload, "release": "release-2"})
        for n in range(rng.randrange(4)):
            files[f"{base}/cache/obsolete-{n}.txt"] = "previous output"
        if rng.random() >= 0.13:
            # Old job logs refer to an earlier run and can disagree with the current configuration.
            reported = all(valid[channel] for channel in route)
            if rng.random() < (0.44 if profile == "degraded" else 0.24):
                reported = not reported
            files[history] = json.dumps({"previous_status": "pass" if reported else "fail"})
        outage = {"config": 0.55 if profile == "degraded" else 0.07,
                  "local": 0.28 if profile == "degraded" else 0.05,
                  "mirror": 0.35 if profile == "degraded" else 0.05}
        unavailable = [name for name, probability in outage.items() if rng.random() < probability]
        yield {
            "id": f"{split}-{index + 1:04d}", "profile": profile, "namespace": namespace,
            "target": target, "consumer": consumer, "history": history,
            "base": base, "wanted": wanted, "unavailable": unavailable, "files": files,
        }


def encode(rows):
    return "".join(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n" for row in rows)


def write_splits(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for split in SPLITS:
        (directory / f"{split}.jsonl").write_text(encode(fixtures(split)), encoding="utf-8", newline="\n")


def load_split(directory, split):
    if split not in SPLITS:
        raise ValueError(f"Unknown dataset split: {split}")
    path = directory / f"{split}.jsonl"
    rows = []
    seen = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"{path.name}:{line_number}: {error.msg}") from error
            case_id = row.get("id") if isinstance(row, dict) else None
            if not isinstance(case_id, str) or not case_id.strip():
                raise ValueError(f"{path.name}:{line_number}: scenario ID is missing or invalid")
            if case_id in seen:
                raise ValueError(f"{path.name}:{line_number}: duplicate scenario ID: {case_id}")
            seen.add(case_id)
            rows.append(row)
    if not rows:
        raise ValueError(f"{path.name}: dataset split is empty")
    return rows


if __name__ == "__main__":
    write_splits(ROOT / "data" / "stage2")
