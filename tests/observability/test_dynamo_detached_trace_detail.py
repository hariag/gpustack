from dataclasses import replace

import pytest

from tokenflash.observability.request_traces import _requests, _Span
from tokenflash.observability.tracing import DYNAMO_V1_TRACE_BRIDGE


def _scope():
    attrs = {
        "tokenflash.model_id": 7,
        "tokenflash.model_instance_id": 11,
        "tokenflash.request_id": "request-a",
        "http.route": "/v1/chat/completions",
    }
    ingress = _Span(
        "0000000000000001",
        None,
        "POST /v1/chat/completions",
        "tokenflash.server",
        0,
        140,
        "ok",
        attrs,
    )
    worker = replace(
        ingress,
        id="0000000000000002",
        parent_id=ingress.id,
        service="tokenflash.worker",
        name="POST inference proxy",
        start=10,
        duration=110,
        attrs={**attrs, DYNAMO_V1_TRACE_BRIDGE: True},
    )
    prefill = _Span(
        "0000000000000003",
        "ffffffffffffffff",
        "llm_request",
        "vllm.prefill",
        20,
        40,
        "ok",
        {"gen_ai.request.id": "engine-id-not-the-ingress-id"},
        resource={
            "tokenflash.model_id": "7",
            "tokenflash.engine_instance_id": "15",
            "tokenflash.engine_role": "prefill",
        },
    )
    decode = replace(
        prefill,
        id="0000000000000004",
        parent_id="eeeeeeeeeeeeeeee",
        service="vllm.decode",
        start=50,
        resource={
            **prefill.resource,
            "tokenflash.engine_instance_id": "16",
            "tokenflash.engine_role": "decode",
        },
    )
    return ingress, worker, prefill, decode


def _platform_branch(spans):
    return next(
        branch
        for entry, _, branch in _requests(spans, 7)
        if entry.request_id == "request-a"
    )


def test_detached_dynamo_children_join_only_the_marked_exchange():
    ingress, worker, prefill, decode = _scope()
    entries = _requests([ingress, worker, prefill, decode], 7)
    assert len(entries) == 1
    assert entries[0][2] == [ingress, worker, prefill, decode]
    assert entries[0][2][2].parent_id == "ffffffffffffffff"


@pytest.mark.parametrize("marker", [None, False, "true"])
def test_detached_engines_are_not_joined_without_the_platform_boolean(marker):
    ingress, worker, prefill, decode = _scope()
    worker = replace(worker, attrs={**worker.attrs, DYNAMO_V1_TRACE_BRIDGE: marker})
    assert _platform_branch([ingress, worker, prefill, decode]) == [ingress, worker]


def test_two_platform_request_ids_do_not_share_engine_branches():
    ingress, worker, prefill, decode = _scope()
    other = replace(
        ingress,
        id="0000000000000005",
        attrs={**ingress.attrs, "tokenflash.request_id": "request-b"},
    )
    assert _platform_branch([ingress, worker, prefill, decode, other]) == [
        ingress,
        worker,
    ]


def test_engine_identity_parent_and_worker_time_boundaries():
    ingress, worker, prefill, decode = _scope()
    invalid = (
        replace(decode, resource={**decode.resource, "tokenflash.model_id": "8"}),
        replace(decode, start=worker.start + worker.duration + 1),
        replace(decode, parent_id=None),
        replace(decode, parent_id=decode.id),
        replace(decode, parent_id=prefill.id),
        replace(
            decode, resource={**decode.resource, "tokenflash.engine_role": "prefill"}
        ),
        replace(decode, service="unverified.decode"),
    )
    for wrong in invalid:
        assert _platform_branch([ingress, worker, prefill, wrong]) == [
            ingress,
            worker,
            prefill,
        ]


def test_sglang_detached_subtree_stays_intact_without_a_fabricated_parent():
    ingress, worker, prefill, _ = _scope()
    scope = replace(
        prefill, name="Prefill Scheduler", attrs={}, service="sglang.prefill"
    )
    engine = replace(
        scope,
        id="0000000000000005",
        parent_id=scope.id,
        name="prefill Req example",
        start=25,
        attrs={"rid": "sglang-internal-id", "module": "sglang::request"},
    )
    assert _platform_branch([ingress, worker, scope, engine]) == [
        ingress,
        worker,
        scope,
        engine,
    ]
