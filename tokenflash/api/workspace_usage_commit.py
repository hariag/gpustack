"""Server-local, request-specific proof that native usage was already recorded."""

from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from fastapi import Request


@dataclass(frozen=True)
class _UsageCommit:
    identity: object
    operation_id: UUID
    detail_id: int
    reply_digest: bytes


def note_native_usage_commit(
    request: Request, identity, detail_id: int, body: bytes
) -> None:
    """Only a successful native transaction caller may attach this proof."""
    if (
        getattr(request.state, "native_workspace_route_identity", None) is not identity
        or type(detail_id) is not int
        or detail_id <= 0
    ):
        raise ValueError("Invalid native usage commit")
    request.state.native_workspace_usage_commit = _UsageCommit(
        identity, identity.operation_id, detail_id, sha256(body).digest()
    )


def has_native_usage_commit(request: Request, body: bytes) -> bool:
    proof = getattr(request.state, "native_workspace_usage_commit", None)
    identity = getattr(request.state, "native_workspace_route_identity", None)
    return (
        type(proof) is _UsageCommit
        and proof.identity is identity
        and proof.operation_id == identity.operation_id
        and proof.reply_digest == sha256(body).digest()
    )
