"""Explicit NIXL acceptance adapter using the existing trusted Worker proxy."""

import json

import aiohttp

from gpustack.gateway.utils import model_instance_prefix, router_header_key
from gpustack.schemas.models import ModelInstance
from gpustack.schemas.workers import Worker
from gpustack.server.db import async_session
from gpustack.server.prefill_cache_admission import (
    CacheRetrieveUnconfirmed,
    member_for,
)
from gpustack.server.worker_request import request_to_worker


async def current_decode(deployment):
    async with async_session() as session:
        for binding in deployment.decode:
            instance = await ModelInstance.one_by_id(
                session, binding.instance_id, refresh=True
            )
            worker = await Worker.one_by_id(session, binding.worker_id, refresh=True)
            if (
                instance is None
                or instance.owner_principal_id != deployment.principal_id
                or instance.model_id != deployment.model_id
                or instance.model_name != deployment.model_name
                or instance.group_id != deployment.group_id
                or instance.spec_digest != deployment.spec_digest
                or binding.role != "decode"
                or member_for(instance, worker) != binding
            ):
                continue
            session.expunge(worker)
            return worker, f"{model_instance_prefix(instance)}.static"
    return None


class ManagedNixlDecode:
    def __init__(self, *, proxy_client, no_proxy_client):
        self.proxy_client = proxy_client
        self.no_proxy_client = no_proxy_client

    async def __call__(self, admission, stage):
        h = stage.transport_handle
        if (
            not isinstance(h, dict)
            or h.get("remote_request_id") != stage.retrieve.native_id
            or h.get("do_remote_prefill") is not True
            or not h.get("remote_block_ids")
        ):
            raise CacheRetrieveUnconfirmed(
                "native transport does not match retained Prefill"
            )
        current = await current_decode(admission.deployment)
        if current is None:
            raise CacheRetrieveUnconfirmed("no current authorized Decode placement")
        worker, route = current
        # The connector provides NIXL metadata; the app request can never supply
        # it. Worker target/address and route are read from managed DB rows.
        body = {
            "model": admission.deployment.model_name,
            "prompt": list(admission.token_ids),
            "temperature": 0,
            "max_tokens": admission.max_tokens,
            "kv_transfer_params": h,
        }
        response, payload = await request_to_worker(
            worker=worker,
            method="POST",
            path="v1/completions",
            proxy_client=self.proxy_client,
            no_proxy_client=self.no_proxy_client,
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json", router_header_key: route},
            timeout=aiohttp.ClientTimeout(total=45),
            allow_redirects=False,
            raise_on_error=False,
        )
        return response, payload


def install_native_owner_admission(app):
    """Only the explicitly operated native API frontend installs this object."""
    from gpustack.schemas.config import GatewayModeEnum
    from gpustack.server.managed_prefill_owner import ManagedPrefillOwner
    from gpustack.server.prefill_cache_admission import PrefillAdmissionAdapter

    state = app.state
    if (
        state.server_config.gateway_mode != GatewayModeEnum.disabled
        or getattr(state, "prefill_admission", None) is not None
    ):
        raise RuntimeError("native owner admission requires an isolated native API")
    kwargs = {
        "proxy_client": state.http_client,
        "no_proxy_client": state.http_client_no_proxy,
    }
    runtime = PrefillAdmissionAdapter(
        ManagedPrefillOwner(None, ManagedNixlDecode(**kwargs), **kwargs),
        enabled=True,
    )
    state.prefill_admission = runtime
    return runtime
