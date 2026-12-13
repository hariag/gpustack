"""Review-only PostgreSQL journal; no bootstrap, router, or billing integration.

The embedding service must supply server-authorized identity, an HMAC of the
validated request, and independent trusted worker observations. This class
does not create an HMAC from client material or validate SSE bytes.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Tuple
from uuid import UUID


class JournalConflict(ValueError):
    """The supplied immutable operation, attempt or observation differs."""


class StreamOutcome(str, Enum):
    # An accepted server send is not a browser delivery acknowledgement.
    ASGI_SENT = "asgi_sent"
    WITHHELD = "withheld"
    INCOMPLETE = "incomplete"


def _uuid(value):
    return isinstance(value, UUID) and value.int != 0


def _positive_id(value):
    return type(value) is int and 0 < value < (1 << 63)


def _mac(value):
    return type(value) is bytes and len(value) == 32


@dataclass(frozen=True)
class UsageIntent:
    """Only the existing authenticated organization text-chat pilot."""

    realm: UUID
    actor: int
    consumer: int
    operation_key: UUID
    route: int
    route_owner: int
    request_mac: bytes

    def __post_init__(self):
        if not (
            _uuid(self.realm)
            and _uuid(self.operation_key)
            and all(
                _positive_id(value)
                for value in (self.actor, self.consumer, self.route, self.route_owner)
            )
            and _mac(self.request_mac)
        ):
            raise ValueError("invalid organization observation intent")

    @property
    def key(self):
        return str(self.realm), self.actor, self.consumer, str(self.operation_key)


@dataclass(frozen=True)
class UsageAttempt:
    intent: UsageIntent
    attempt_id: UUID
    # Model, instance, worker, worker principal, cluster. No URLs or credentials.
    placement: Tuple[int, int, int, int, int]

    def __post_init__(self):
        if not (
            type(self.intent) is UsageIntent
            and _uuid(self.attempt_id)
            and self.attempt_id != self.intent.operation_key
            and type(self.placement) is tuple
            and len(self.placement) == 5
            and all(_positive_id(value) for value in self.placement)
        ):
            raise ValueError("invalid organization observation attempt")


@dataclass(frozen=True)
class Reservation:
    created: bool
    attempt: UsageAttempt


@dataclass(frozen=True)
class EngineEvidence:
    """A trusted EOF-verified observation, not a normalized UI response."""

    evidence_mac: bytes
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: Optional[int]
    finish_reason: str

    def __post_init__(self):
        if not (
            _mac(self.evidence_mac)
            and type(self.input_tokens) is int
            and type(self.output_tokens) is int
            and type(self.total_tokens) is int
            and self.input_tokens > 0
            and self.output_tokens > 0
            and self.total_tokens == self.input_tokens + self.output_tokens
            and self.total_tokens <= 1_000_000
            and (
                self.cached_input_tokens is None
                or (
                    type(self.cached_input_tokens) is int
                    and 0 <= self.cached_input_tokens <= self.input_tokens
                )
            )
            and self.finish_reason in ("stop", "length")
        ):
            raise ValueError("invalid worker terminal observation")

    @property
    def fields(self):
        return (
            self.evidence_mac,
            self.input_tokens,
            self.output_tokens,
            self.total_tokens,
            self.cached_input_tokens,
            self.finish_reason,
        )


_KEY = "realm, actor, consumer, operation_key"
_MATCH = "realm = %s AND actor = %s AND consumer = %s AND operation_key = %s"
_LOAD = (
    "SELECT route, route_owner, request_mac, attempt_id, placement "
    "FROM workspace_usage_pilot.attempt WHERE " + _MATCH
)


class WorkspaceUsageJournal:
    """Append-only with an explicit fresh, private PostgreSQL connection factory."""

    def __init__(self, connect: Callable):
        self._connect = connect

    def _transaction(self, run):
        conn = self._connect()
        try:
            if conn.autocommit:
                raise ValueError("journal requires a dedicated transaction")
            with conn.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
                result = run(cursor)
            # A conflicting/lost commit acknowledgement is ambiguous. No
            # internal retries, fallback, dispatch or error-to-success mapping.
            conn.commit()
            return result
        finally:
            conn.close()

    @staticmethod
    def _load(cursor, intent):
        cursor.execute(_LOAD, intent.key)
        row = cursor.fetchone()
        if row is None:
            raise JournalConflict("attempt was not reserved")
        route, owner, request_mac, attempt_id, placement = row
        if (route, owner, bytes(request_mac)) != (
            intent.route,
            intent.route_owner,
            intent.request_mac,
        ):
            raise JournalConflict("operation has different intent")
        return UsageAttempt(intent, UUID(str(attempt_id)), tuple(placement))

    @classmethod
    def _require_attempt(cls, cursor, attempt):
        if cls._load(cursor, attempt.intent) != attempt:
            raise JournalConflict("observation does not match the reserved attempt")

    def reserve(self, proposed: UsageAttempt) -> Reservation:
        """One caller may dispatch; retries return the original without dispatch."""
        intent = proposed.intent

        def write(cursor):
            cursor.execute(
                "INSERT INTO workspace_usage_pilot.attempt ("
                + _KEY
                + ", route, route_owner, request_mac, attempt_id, placement) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (" + _KEY + ") DO NOTHING RETURNING attempt_id",
                (
                    *intent.key,
                    intent.route,
                    intent.route_owner,
                    intent.request_mac,
                    str(proposed.attempt_id),
                    list(proposed.placement),
                ),
            )
            created = cursor.fetchone() is not None
            # At READ COMMITTED, the following statement sees the winning
            # transaction even if it was not visible to the INSERT snapshot.
            return Reservation(created, self._load(cursor, intent))

        return self._transaction(write)

    def record_engine(self, attempt: UsageAttempt, evidence: EngineEvidence) -> bool:
        """True for new authenticated observation; exact redelivery is a no-op."""

        def write(cursor):
            self._require_attempt(cursor, attempt)
            cursor.execute(
                "INSERT INTO workspace_usage_pilot.engine_terminal ("
                + _KEY
                + ", attempt_id, evidence_mac, input_tokens, output_tokens, "
                "total_tokens, cached_input_tokens, finish_reason) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (" + _KEY + ") DO NOTHING RETURNING attempt_id",
                (*attempt.intent.key, str(attempt.attempt_id), *evidence.fields),
            )
            if cursor.fetchone() is not None:
                return True
            cursor.execute(
                "SELECT attempt_id, evidence_mac, input_tokens, output_tokens, "
                "total_tokens, cached_input_tokens, finish_reason "
                "FROM workspace_usage_pilot.engine_terminal WHERE " + _MATCH,
                attempt.intent.key,
            )
            row = cursor.fetchone()
            if row is None or (str(row[0]), bytes(row[1]), *row[2:]) != (
                str(attempt.attempt_id),
                *evidence.fields,
            ):
                raise JournalConflict("existing worker evidence differs")
            return False

        return self._transaction(write)

    def record_outcome(self, attempt: UsageAttempt, outcome: StreamOutcome) -> bool:
        """Write a distinct trusted transport outcome, never bill or zero-fill."""
        if type(outcome) is not StreamOutcome:
            raise ValueError("unknown transport outcome")

        def write(cursor):
            self._require_attempt(cursor, attempt)
            if outcome is StreamOutcome.ASGI_SENT:
                cursor.execute(
                    "SELECT 1 FROM workspace_usage_pilot.engine_terminal WHERE "
                    + _MATCH,
                    attempt.intent.key,
                )
                if cursor.fetchone() is None:
                    raise JournalConflict("server completion has no worker evidence")
            cursor.execute(
                "INSERT INTO workspace_usage_pilot.stream_outcome ("
                + _KEY
                + ", attempt_id, outcome) VALUES (%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT (" + _KEY + ") DO NOTHING RETURNING attempt_id",
                (*attempt.intent.key, str(attempt.attempt_id), outcome.value),
            )
            if cursor.fetchone() is not None:
                return True
            cursor.execute(
                "SELECT attempt_id, outcome FROM workspace_usage_pilot.stream_outcome "
                "WHERE " + _MATCH,
                attempt.intent.key,
            )
            row = cursor.fetchone()
            if row is None or (str(row[0]), row[1]) != (
                str(attempt.attempt_id),
                outcome.value,
            ):
                raise JournalConflict("existing transport outcome differs")
            return False

        return self._transaction(write)
