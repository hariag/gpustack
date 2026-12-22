import json
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI

from gpustack.schemas.config import GatewayModeEnum
from gpustack.server import managed_prefill_decode
from gpustack.server.prefill_cache_admission import CacheRetrieveUnconfirmed


@pytest.mark.asyncio
async def test_verified_native_nixl_handle_uses_the_normal_worker_proxy(monkeypatch):
    selected = Obj(id=35)
    fetch = AsyncMock(return_value=(selected, "registered.static"))
    ship = AsyncMock(return_value=(Obj(status=200), b"normal engine result"))
    monkeypatch.setattr(managed_prefill_decode, "current_decode", fetch)
    monkeypatch.setattr(managed_prefill_decode, "request_to_worker", ship)
    caller = managed_prefill_decode.ManagedNixlDecode(
        proxy_client=None, no_proxy_client=None
    )
    scope = Obj(model_name="Qwen3")
    request = Obj(deployment=scope, token_ids=(1, 2, 3), max_tokens=7)
    stage = Obj(
        retrieve=Obj(native_id="worker-native"),
        transport_handle={
            "remote_request_id": "worker-native",
            "do_remote_prefill": True,
            "remote_block_ids": [31],
        },
    )
    assert (await caller(request, stage))[1] == b"normal engine result"
    fetch.assert_awaited_once_with(scope)
    arguments = ship.await_args.kwargs
    assert arguments["worker"] is selected
    assert arguments["path"] == "v1/completions"
    assert (
        arguments["headers"][managed_prefill_decode.router_header_key]
        == "registered.static"
    )
    assert arguments["allow_redirects"] is False
    body = json.loads(arguments["data"])
    assert body["prompt"] == [1, 2, 3] and body["max_tokens"] == 7
    assert body["kv_transfer_params"]["remote_request_id"] == "worker-native"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "current, native", [(None, "expected"), ("potentially-foreign", "different")]
)
async def test_mismatched_transport_or_lost_placement_cannot_dispatch(
    monkeypatch, current, native
):
    worker = AsyncMock()
    monkeypatch.setattr(
        managed_prefill_decode, "current_decode", AsyncMock(return_value=current)
    )
    monkeypatch.setattr(managed_prefill_decode, "request_to_worker", worker)
    caller = managed_prefill_decode.ManagedNixlDecode(
        proxy_client=None, no_proxy_client=None
    )
    request = Obj(deployment=object())
    stage = Obj(
        retrieve=Obj(native_id="expected"),
        transport_handle={
            "remote_request_id": native,
            "do_remote_prefill": True,
            "remote_block_ids": [99],
        },
    )
    with pytest.raises(CacheRetrieveUnconfirmed):
        await caller(request, stage)
    worker.assert_not_awaited()


def test_server_install_is_explicit_and_native_only():
    app = FastAPI()
    app.state.http_client = None
    app.state.http_client_no_proxy = None
    app.state.server_config = Obj(gateway_mode=object())
    assert getattr(app.state, "prefill_admission", None) is None
    with pytest.raises(RuntimeError):
        managed_prefill_decode.install_native_owner_admission(app)
    app.state.server_config.gateway_mode = GatewayModeEnum.disabled
    assert managed_prefill_decode.install_native_owner_admission(app).enabled is True
    with pytest.raises(RuntimeError):
        managed_prefill_decode.install_native_owner_admission(app)
