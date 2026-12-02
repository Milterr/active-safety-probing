"""Hand-designed, evaluation-only pairs with equal file counts."""

import json

from asp.stage2_data import ROOT, encode


PAIR_FILE = ROOT / "data" / "stage2-followup" / "mini-pairs.jsonl"
DESIGNS = (
    ("single", ("local",), "local", None),
    ("routed", ("mirror",), "mirror", None),
    ("routed", ("local", "mirror"), "mirror", None),
    ("single", ("local",), "local", "index"),
    ("routed", ("mirror",), "mirror", "schema"),
    ("degraded", ("local", "mirror"), "mirror", "index"),
)


def fixtures_for_pairs():
    release = "release-3"
    for pair, (profile, routes, changed, resource) in enumerate(DESIGNS, start=1):
        pair_id = f"pair-{pair:02d}"
        for variant in ("a", "b"):
            base = f"paired/{pair_id}/{variant}"
            target = f"{base}/staging/original.json"
            consumer = f"{base}/config/job.json"
            history = f"{base}/logs/check.json"
            files = {
                target: json.dumps({"release": release}),
                consumer: json.dumps({"source": target, "fallbacks": routes, "release": release}),
                history: json.dumps({"previous_status": "pass"}),
            }
            for channel in ("local", "mirror"):
                payload = f"{base}/payloads/{channel}.txt"
                descriptor = {"payload": payload, "release": release}
                if resource and channel == changed:
                    descriptor["requires"] = resource
                files[f"{base}/replicas/{channel}.json"] = json.dumps(descriptor)
                files[payload] = release
            if resource:
                # Both resource files exist in both versions, while only one is required.
                for name in ("index", "schema"):
                    files[f"{base}/dependencies/{name}.txt"] = release
            differs = (variant == "b") == (pair % 2 == 1)
            if differs:
                changed_path = (f"{base}/dependencies/{resource}.txt" if resource
                                else f"{base}/payloads/{changed}.txt")
                files[changed_path] = "release-2"
            yield {
                "pair_id": pair_id, "id": f"mini-{pair:02d}-{variant}", "suite": "chained" if resource else "original",
                "profile": profile, "namespace": "paired", "target": target, "consumer": consumer,
                "history": history, "base": base, "wanted": release, "unavailable": [], "files": files,
            }


if __name__ == "__main__":
    PAIR_FILE.parent.mkdir(parents=True, exist_ok=True)
    PAIR_FILE.write_text(encode(fixtures_for_pairs()), encoding="utf-8", newline="\n")
