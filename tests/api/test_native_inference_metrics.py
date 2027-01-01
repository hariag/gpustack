from types import SimpleNamespace

import pytest

from tokenflash.api import middlewares
from tokenflash.exporter.native_inference import has_output_token, NATIVE_E2E
from tokenflash.monitoring.ingress import collect_ingress_metric
from tokenflash.monitoring.catalog import model_metric_definitions


@pytest.mark.parametrize(
    "body,expected",
    [
        (b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n', False),
        (b'data: {"usage":{"completion_tokens":2},"choices":[]}\n\n', False),
        (b'data: {"choices":[{"delta":{"content":"OK"}}]}\n\n', True),
        (b'data: {"choices":[{"delta":{"reasoning_content":"hmm"}}]}\n\n', True),
        (b': ping\n\ndata: [DONE]\n\n', False),
    ],
)
def test_first_output_is_not_role_or_usage(body, expected):
    assert has_output_token(body) is expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,stream,complete,want_count,want_ttft",
    [
        (200, False, True, 1, False),
        (200, True, True, 1, True),
        (200, True, False, 0, False),
        (503, False, True, 0, False),
    ],
)
async def test_native_http_metrics_are_recorded_once_after_terminal_delivery(
    monkeypatch, status, stream, complete, want_count, want_ttft
):
    path = "/v1/chat/completions"
    measurement = []
    sent = []
    monkeypatch.setattr(middlewares, "observe", lambda *args: measurement.append(args))
    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "headers": [],
        "app": SimpleNamespace(state=SimpleNamespace()),
        "state": {"model": SimpleNamespace(id=42)},
    }

    async def app(scope, receive, send):
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (
                        b"content-type",
                        b"text/event-stream" if stream else b"application/json",
                    )
                ],
            }
        )
        if stream:
            for frame in [
                b'data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n',
                b'data: {"choices":[{"delta":{"content":"token"}}]}\n\n',
            ]:
                await send(
                    {"type": "http.response.body", "body": frame, "more_body": True}
                )
            scope["state"]["stream_done"] = complete
        await send({"type": "http.response.body", "body": b"", "more_body": False})

    async def send(message):
        assert not measurement
        sent.append(message)

    await middlewares.InferenceAccessMiddleware(
        app,
        {path},
        collect_metrics=True,
        emit_request_id=False,
    )(scope, None, send)
    assert len(measurement) == want_count
    assert b"x-tokenflash-request-id" not in dict(sent[0]["headers"])
    if measurement:
        model_id, elapsed, first_output = measurement[0]
        assert model_id == 42
        assert elapsed >= 0
        assert (first_output is not None) is want_ttft
        if first_output is not None:
            assert 0 <= first_output <= elapsed


@pytest.mark.asyncio
async def test_native_ingress_queries_bound_model_id_and_use_seconds():
    definition = next(
        d for d in model_metric_definitions("dynamo") if d.key == "ingress_e2e"
    )
    queries = []

    async def query(expression, ranged=False):
        queries.append(expression)
        return [
            {
                "metric": {"model_id": "42"},
                "value": [10, "6" if "_sum" in expression else "3"],
            }
        ]

    observed = await collect_ingress_metric(
        definition,
        model_id=42,
        instance_ids=(5,),
        read=query,
        window_seconds=300,
        rate_window_seconds=30,
        statistics=(),
        native=True,
    )
    assert observed.summaries[0].value == 2.0
    assert observed.summaries[0].sample_count == 3
    assert len(queries) == 2
    assert all(NATIVE_E2E in q and '{model_id="42"}' in q for q in queries)
