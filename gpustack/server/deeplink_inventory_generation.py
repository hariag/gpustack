"""Private server-issued native inventory generations.

This is a registration fence, not proof of hardware attestation. An authorized
registration can rotate the capability. Callers must first lock the live Worker
row, and commit this table and the worker status in the same transaction.
"""

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from typing import Optional

import sqlalchemy as sa

from gpustack.schemas.deeplink_inventory import NativeBW150Inventory

_TABLE = "worker_native_inventory_generations"

# This private table is deliberately not a Worker field, relationship, or
# public response model. The DDL is handled by a forward-only migration.
generation_table = sa.table(
    _TABLE,
    sa.column("worker_id", sa.Integer()),
    sa.column("generation", sa.String(36)),
    sa.column("capability_digest", sa.String(64)),
    sa.column("sequence", sa.BigInteger()),
    sa.column("process_incarnation", sa.String(36)),
)


async def require_inventory_schema(session) -> None:
    """Ordinary Worker flushes need this migration even without a native DCU."""
    try:
        # Project every required column without loading any inventory records.
        await session.execute(sa.select(generation_table).limit(0))
    except sa.exc.SQLAlchemyError as exc:
        raise RuntimeError(
            "Cannot read worker_native_inventory_generations. Check migration "
            "9299d1f807ab, the active database schema and read permissions."
        ) from exc


@dataclass(frozen=True)
class GenerationReceipt:
    generation: str
    sequence: int


def _digest(capability: str) -> str:
    return hashlib.sha256(capability.encode("ascii")).hexdigest()


def _valid_capability(capability: Optional[str]) -> bool:
    return bool(
        isinstance(capability, str)
        and len(capability) == 64
        and all(c in "0123456789abcdef" for c in capability)
    )


async def rotate_generation(session, worker_id: int, capability: Optional[str]) -> None:
    """Revoke the previous process on every authorized registration."""
    await session.execute(
        generation_table.delete().where(generation_table.c.worker_id == worker_id)
    )
    if capability is None:
        return
    if not _valid_capability(capability):
        raise ValueError("invalid generated capability")
    await session.execute(
        generation_table.insert().values(
            worker_id=worker_id,
            generation=str(uuid.uuid4()),
            capability_digest=_digest(capability),
            sequence=0,
            process_incarnation=None,
        )
    )


async def active_generation_ids(session, worker_ids: list[int]) -> set[int]:
    if not worker_ids:
        return set()
    rows = await session.execute(
        sa.select(generation_table.c.worker_id).where(
            generation_table.c.worker_id.in_(worker_ids)
        )
    )
    return set(rows.scalars().all())


async def accept_generation(
    session,
    worker_id: int,
    capability: Optional[str],
    sequence: Optional[int],
    inventory: Optional[NativeBW150Inventory],
) -> Optional[GenerationReceipt]:
    """Advance exactly one current, authenticated generation under Worker lock."""
    if (
        not _valid_capability(capability)
        or type(sequence) is not int
        or not 0 < sequence < 2**63
    ):
        return None
    result = await session.execute(
        sa.select(generation_table).where(generation_table.c.worker_id == worker_id)
    )
    row = result.mappings().one_or_none()
    if (
        row is None
        or not hmac.compare_digest(row["capability_digest"], _digest(capability))
        or sequence <= row["sequence"]
    ):
        return None
    process = str(inventory.process_incarnation) if inventory is not None else None
    bound_process = row["process_incarnation"]
    if process is not None and bound_process is not None and process != bound_process:
        return None
    # The monotone sequence and bound process are stored with the same
    # transaction as the native report; a rollback must roll back both.
    await session.execute(
        generation_table.update()
        .where(generation_table.c.worker_id == worker_id)
        .values(sequence=sequence, process_incarnation=bound_process or process)
    )
    return GenerationReceipt(generation=row["generation"], sequence=sequence)
