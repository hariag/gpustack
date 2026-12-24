"""Stable BW150 workload ownership identity within runtime label grammar."""

import base64
import hashlib
import json

STAGED_BACKEND = "deeplink-bw150-managed-stage-lab"


def bw150_attempt_label(
    instance_id: int, revision_id: int, execution_id: str, restart_count: int
) -> str:
    """Encode the complete identity into a bounded, collision-resistant label."""
    if (
        type(instance_id) is not int
        or instance_id <= 0
        or type(revision_id) is not int
        or revision_id <= 0
        or not isinstance(execution_id, str)
        or not execution_id
        or type(restart_count) is not int
        or restart_count < 0
    ):
        raise ValueError("invalid BW150 launch identity")
    material = json.dumps(
        [instance_id, revision_id, execution_id, restart_count],
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("ascii")
    return (
        "v1-"
        + base64.b32encode(hashlib.sha256(material).digest())
        .decode("ascii")
        .rstrip("=")
        .lower()
    )
