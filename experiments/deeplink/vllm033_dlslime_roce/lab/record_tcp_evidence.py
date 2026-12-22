"""Persist decode counters before independently verifying transported KV copies."""
import json
from pathlib import Path
import re


def record_round(label, destination, endpoints, attempt, expected_sha256, read_metrics, hash_remote):
    """Snapshot counters, then verify hashes on each explicitly paired endpoint.

    The map binds P/D to private roots, not physical host ordering. A failed
    digest or inaccessible staging file never discards the counter snapshot.
    """
    if label not in ("positive", "negative"):
        raise ValueError("invalid round label")
    if not re.fullmatch(r"[0-9a-f]{32}", attempt):
        raise ValueError("invalid attempt")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
        raise ValueError("invalid digest")
    if set(endpoints) != {"P", "D"} or not all(Path(r).is_absolute() for r in endpoints.values()):
        raise ValueError("expected explicit absolute producer and consumer roots")
    result = read_metrics()
    out = Path(destination) / f"metric-after-{label}.json"
    with out.open("x") as report:
        json.dump(result, report, sort_keys=True)
        report.write("\n")
        report.flush()
    for role in ("P", "D"):
        candidate = str(Path(endpoints[role]) / "stage" / f"{attempt}.kv")
        if hash_remote(role, candidate) != expected_sha256:
            raise ValueError(f"payload verification failed for role {role}")
    return result
