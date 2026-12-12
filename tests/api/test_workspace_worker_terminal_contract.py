"""Regression tests for the unregistered, default-closed workspace pilot."""

import asyncio
import hashlib
import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID

from gpustack.api.workspace_inference import CanonicalRoute, WorkspaceInferenceDecision
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.api.workspace_terminal_receipt import (
    ObservedWorkerReply,
    PilotAttempt,
    PilotTerminalStatus,
    ReceiptProvenance,
    validate_workspace_terminal,
)
from gpustack.api.workspace_worker_binding import (
    DedicatedLabBinding,
    DedicatedPilotPolicy,
    VettedPilotTarget,
    bind_dedicated_workspace_worker,
)
from gpustack.schemas.model_usage import OperationEnum


class NoDatabase:
    """Early placement denials must not try to query a database."""

    def __getattr__(self, name):
        raise AssertionError(f"Unexpected database access: {name}")


class WorkspaceWorkerTerminalContractTests(unittest.TestCase):
    def setUp(self):
        instant = datetime(2026, 1, 1, tzinfo=timezone.utc)
        decision = WorkspaceInferenceDecision(
            actor_id=7,
            consumer_principal_id=11,
            route=CanonicalRoute(id=19, owner_principal_id=13),
            operation=OperationEnum.CHAT_COMPLETION,
            api_key_id=None,
        )
        self.active = CanonicalLocalTarget(decision, route_target_id=23, model_id=29)
        self.target = VettedPilotTarget(self.active, 31, 37, 41, 43, instant, instant)
        self.attempt = PilotAttempt(
            UUID(int=51), UUID(int=52), self.target, "lab-engine"
        )
        self.payload = {
            "id": "local-test-completion",
            "object": "chat.completion",
            "model": "lab-engine",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": "Example response."},
                }
            ],
            "usage": {
                "prompt_tokens": 26,
                "completion_tokens": 11,
                "total_tokens": 37,
                "prompt_tokens_details": {"cached_tokens": 3},
            },
        }
        self.reply = self.with_body(self.payload)

    def with_body(self, data):
        return ObservedWorkerReply(
            self.attempt.attempt_id,
            self.target,
            True,
            200,
            "application/json; charset=utf-8",
            json.dumps(data).encode("utf-8"),
        )

    def assert_rejected(self, expected, *, attempt=None, reply=None, enabled=True):
        checked = validate_workspace_terminal(
            attempt or self.attempt, reply or self.reply, enabled=enabled
        )
        self.assertIs(checked.status, expected)
        self.assertIsNone(checked.receipt)
        self.assertIsNone(checked.text)

    def test_worker_gate_default_and_ineligible_paths_do_not_read_database(self):
        allow = DedicatedLabBinding(29, 37, 41, 43)
        key = replace(self.active.decision, api_key_id=99)
        paths = (
            (self.active, None),
            (self.active, DedicatedPilotPolicy(False, allow)),
            (self.active, DedicatedPilotPolicy(True, None)),
            (replace(self.active, model_id=30), DedicatedPilotPolicy(True, allow)),
            (replace(self.active, decision=key), DedicatedPilotPolicy(True, allow)),
        )
        for target, policy in paths:
            with self.subTest(target=target, policy=policy):
                result = asyncio.run(
                    bind_dedicated_workspace_worker(NoDatabase(), target, policy=policy)
                )
                self.assertIsNone(result)

    def test_observation_is_bound_to_distinct_ids_and_exact_target(self):
        checked = validate_workspace_terminal(self.attempt, self.reply, enabled=True)
        self.assertIs(checked.status, PilotTerminalStatus.WORKER_COMPLETED)
        self.assertEqual(checked.text, "Example response.")
        receipt = checked.receipt
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt.operation_key, self.attempt.operation_key)
        self.assertEqual(receipt.attempt_id, self.attempt.attempt_id)
        self.assertEqual(receipt.target, self.target)
        decision = receipt.target.active_target.decision
        self.assertEqual(decision.consumer_principal_id, 11)
        self.assertEqual(decision.route.owner_principal_id, 13)
        self.assertEqual(receipt.usage.total_tokens, 37)
        self.assertEqual(receipt.usage.cached_input_tokens, 3)
        self.assertEqual(
            receipt.response_sha256, hashlib.sha256(self.reply.body).hexdigest()
        )
        self.assertIs(receipt.provenance, ReceiptProvenance.DIRECT_WORKER_TERMINAL_JSON)

    def test_terminal_gate_disabled_by_default_even_for_well_formed_reply(self):
        result = validate_workspace_terminal(self.attempt, self.reply)
        self.assertIs(result.status, PilotTerminalStatus.DISABLED)
        self.assertIsNone(result.receipt)

    def test_mismatched_attempt_or_worker_never_returns_a_receipt(self):
        for reply in (
            replace(self.reply, attempt_id=UUID(int=98)),
            replace(self.reply, target=replace(self.target, worker_id=99)),
        ):
            with self.subTest(reply=reply):
                self.assert_rejected(PilotTerminalStatus.UNCORRELATED, reply=reply)
        self.assert_rejected(
            PilotTerminalStatus.UNCORRELATED,
            attempt=replace(self.attempt, operation_key=self.attempt.attempt_id),
        )

    def test_incomplete_and_failed_http_are_not_successful_terminals(self):
        self.assert_rejected(
            PilotTerminalStatus.TRANSPORT_INCOMPLETE,
            reply=replace(self.reply, complete_transport=False),
        )
        self.assert_rejected(
            PilotTerminalStatus.UPSTREAM_FAILURE, reply=replace(self.reply, status=503)
        )
        self.assert_rejected(
            PilotTerminalStatus.INVALID_TERMINAL,
            reply=replace(self.reply, content_type="text/event-stream"),
        )

    def test_usage_must_be_original_complete_and_internally_consistent(self):
        for usage in (
            None,
            {"prompt_tokens": 26, "completion_tokens": 11},
            {"prompt_tokens": 26, "completion_tokens": 11, "total_tokens": 38},
            {"prompt_tokens": 26, "completion_tokens": True, "total_tokens": 27},
            {"prompt_tokens": 0, "completion_tokens": 11, "total_tokens": 11},
            {
                "prompt_tokens": 26,
                "completion_tokens": 11,
                "total_tokens": 37,
                "prompt_tokens_details": {"cached_tokens": 27},
            },
        ):
            with self.subTest(usage=usage):
                self.assert_rejected(
                    PilotTerminalStatus.INVALID_TERMINAL,
                    reply=self.with_body({**self.payload, "usage": usage}),
                )

    def test_rejects_wrong_model_duplicate_members_and_non_text(self):
        for candidate in (
            self.with_body({**self.payload, "model": "other-model"}),
            replace(self.reply, body=b'{"id":"first","id":"second"}'),
            replace(self.reply, body=b" " * (128 * 1024 + 1)),
            self.with_body(
                {
                    **self.payload,
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "stop",
                            "message": {"role": "assistant", "content": " "},
                        }
                    ],
                }
            ),
        ):
            with self.subTest(candidate_size=len(candidate.body)):
                self.assert_rejected(
                    PilotTerminalStatus.INVALID_TERMINAL, reply=candidate
                )


if __name__ == "__main__":
    unittest.main()
