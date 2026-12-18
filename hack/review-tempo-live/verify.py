"""Exercise an existing isolated real GPUStack+Tempo stack, never production."""
import argparse
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from opentelemetry.proto.trace.v1.trace_pb2 import Span

HTTP = build_opener(ProxyHandler({}))
CHAT = "/v1/chat/completions"


def verify_loopback(url):
    peer = urlsplit(url)
    if (
        peer.scheme != "http"
        or peer.hostname not in ("127.0.0.1", "::1")
        or not peer.port
        or peer.path not in ("", "/")
        or peer.username or peer.password or peer.query or peer.fragment
    ):
        raise ValueError("a disposable loopback HTTP origin with explicit port is required")
    return url.rstrip("/")


def attrs(pairs, values):
    for k, value in values.items():
        pair = pairs.add(key=k)
        if isinstance(value, int):
            pair.value.int_value = value
        elif isinstance(value, str):
            pair.value.string_value = value
        else:
            raise TypeError(type(value))


def fixtures(model, instance):
    batch = ExportTraceServiceRequest()
    observed = {}
    fixture_ts = time.time_ns() - 2_000_000_000
    for i, (label, scope, code) in enumerate(
        [
            ("platform_ok", "platform", 200),
            ("platform_error", "platform", 503),
            ("router_ok", "router", 201),
            ("router_error", "router", 429),
        ]
    ):
        trace, entry = uuid4().hex, uuid4().hex[:16]
        req = f"ui-scope-{label}-{trace[:12]}"
        group = batch.resource_spans.add()
        block = group.scope_spans.add()
        block.scope.name = "gpustack-isolated-review"
        if scope == "platform":
            resource = {"service.name": "gpustack.higress"}
            keys = {
                "http.method": "POST",
                "upstream_cluster": f"outbound|80||model-{model}-{instance}.static",
                "http.status_code": str(code),
                "gpustack.request_id": req,
                "http.route": CHAT,
            }
        else:
            resource = {
                "service.name": "vllm-router",
                "gpustack.model_id": model,
                "gpustack.engine_instance_id": instance,
                "gpustack.engine_role": "router",
            }
            keys = {
                "http.request.method": "POST",
                "http.route": CHAT,
                "http.response.status_code": code,
                "request_id": req,
                "gen_ai.request.id": req,
            }
        attrs(group.resource.attributes, resource)
        start = fixture_ts - i * 10_000_000
        s = block.spans.add(
            trace_id=bytes.fromhex(trace), span_id=bytes.fromhex(entry),
            name="POST " + CHAT,
            kind=Span.SPAN_KIND_CLIENT if scope == "platform" else Span.SPAN_KIND_SERVER,
            start_time_unix_nano=start, end_time_unix_nano=start + 1_000_000,
        )
        attrs(s.attributes, keys)
        observed[label] = dict(trace_id=trace, entry_span_id=entry, request_id=req,
                               observation_source=scope, status_code=code)
    return batch, observed


def fetch(url, headers=None, *, params=None, body=None, expected=200, parser=json.loads):
    url = url + ("?" + urlencode(params) if params else "")
    with HTTP.open(Request(url, headers=headers or {}, data=body), timeout=10) as r:
        assert r.status == expected, (r.status, expected)
        return parser(r.read())


def check_case(api, headers, fixtures_by_name):
    identity = {x["trace_id"]: x for x in fixtures_by_name.values()}
    keys = ("trace_id", "entry_span_id", "request_id", "observation_source", "status_code")

    def read(names, *, legacy=False, **params):
        queries = {"window": "24h", "page_size": 10, **params}
        data = fetch(api, headers, params=queries)
        found = {
            x["trace_id"]: x for x in data["items"] if x["trace_id"] in identity
        }
        expect = {fixtures_by_name[n]["trace_id"] for n in names}
        if legacy:
            assert expect <= set(found), ("legacy", expect, found)
        else:
            assert set(found) == expect, (params, expect, found)
        for trace_id, row in found.items():
            expected = identity[trace_id]
            assert all(row[k] == expected[k] for k in keys), (params, expected, row)

    read(["platform_ok", "platform_error"], scope="platform")
    read(["router_ok", "router_error"], scope="router")
    read(["platform_ok"], scope="platform", http_status="2xx")
    read(["platform_error"], scope="platform", http_status="5xx")
    read([], scope="platform", http_status="4xx")
    read(["router_ok"], scope="router", http_status="2xx")
    read(["router_error"], scope="router", http_status="4xx")
    read([], scope="router", http_status="5xx")
    read(["platform_ok", "platform_error"], legacy=True)

    for item in identity.values():
        path = f"{api}/{item['trace_id']}"
        scope = item["observation_source"]
        params = {"entry_span_id": item["entry_span_id"], "scope": scope}
        row = fetch(path, headers, params=params)["request"]
        assert all(row[k] == item[k] for k in keys), (item, row)
        try:
            fetch(path, headers, params={**params, "scope": "router" if scope == "platform" else "platform"})
        except HTTPError as e:
            assert e.code == 404, e.code
        else:
            raise AssertionError("cross-scope detail was unexpectedly visible")

    sample = fixtures_by_name["platform_ok"]
    older = fetch(f"{api}/{sample['trace_id']}", headers,
                  params={"entry_span_id": sample["entry_span_id"]})["request"]
    assert all(older[k] == sample[k] for k in keys), (sample, older)


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--isolated-fixture-only", action="store_true", required=True)
    args.add_argument("--api", required=True)
    args.add_argument("--tempo", required=True)
    args.add_argument("--otlp", required=True)
    args.add_argument("--model", type=int, required=True)
    args.add_argument("--instance", type=int, default=12)
    args.add_argument("--deadline", type=int, default=75)
    p = args.parse_args()
    assert p.model > 0 and p.instance > 0
    api, tempo, otlp = [verify_loopback(x) for x in (p.api, p.tempo, p.otlp)]
    auth = {}
    if os.getenv("FIXTURE_API_TOKEN"):
        auth["Authorization"] = "Bearer " + os.environ["FIXTURE_API_TOKEN"]
    if os.getenv("FIXTURE_API_COOKIE"):
        auth["Cookie"] = os.environ["FIXTURE_API_COOKIE"]
    if os.getenv("FIXTURE_ORG_ID"):
        auth["X-Organization-Id"] = os.environ["FIXTURE_ORG_ID"]
    path = f"{api}/v2/models/{p.model}/request-traces"
    cap = fetch(path + "/capabilities", auth)
    assert cap["tracing_enabled"] and cap["trace_query_configured"], cap
    batch, rows = fixtures(p.model, p.instance)
    print("EXACT_OTLP_FIXTURES", json.dumps(rows, sort_keys=True), flush=True)
    ack = fetch(f"{otlp}/v1/traces", {"Content-Type": "application/x-protobuf"},
                body=batch.SerializeToString(), parser=ExportTraceServiceResponse.FromString)
    assert ack.partial_success.rejected_spans == 0
    end = time.monotonic() + p.deadline
    while True:
        try:
            for expected in rows.values():
                # Transport/readiness proof, separate from the product's scoped search.
                payload = fetch(f"{tempo}/api/traces/{expected['trace_id']}")
                assert payload
            check_case(path, auth, rows)
            break
        except HTTPError as e:
            if e.code not in (404, 503) or time.monotonic() >= end:
                raise
        except (AssertionError, URLError):
            if time.monotonic() >= end:
                raise
        time.sleep(1)
    print("REAL_TEMPO_SCOPE_STATUS_LEGACY_OK", sorted(rows), flush=True)


if __name__ == "__main__":
    main()
