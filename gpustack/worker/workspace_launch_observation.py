"""Opt-in private launch diagnostics; none of these fields authorize a call."""

import logging
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

logger = logging.getLogger(__name__)
_attempt: ContextVar[UUID | None] = ContextVar(
    "private_workspace_launch_attempt", default=None
)


def _mark(value: bool | None) -> str:
    return "yes" if value is True else "no" if value is False else "unknown"


@contextmanager
def trace_workspace_launch(
    attempt_id: UUID,
    *,
    fence_passed: bool,
    epoch_matches: bool,
    tuple_matches: bool,
):
    token = _attempt.set(attempt_id)
    try:
        logger.info(
            "workspace_launch_fence attempt=%s pass=%s epoch_match=%s tuple_match=%s",
            attempt_id.hex,
            _mark(fence_passed),
            _mark(epoch_matches),
            _mark(tuple_matches),
        )
        yield
    finally:
        _attempt.reset(token)


def note_workspace_process_observation(
    *,
    proc_alive: bool | None,
    same_start: bool | None,
    listener_owned: bool | None,
) -> None:
    """Only emit in the active trusted prepare attempt, without raw IDs/ports."""
    attempt_id = _attempt.get()
    if attempt_id is not None:
        logger.info(
            "workspace_launch_process attempt=%s proc_alive=%s same_start=%s listener_owned=%s",
            attempt_id.hex,
            _mark(proc_alive),
            _mark(same_start),
            _mark(listener_owned),
        )
