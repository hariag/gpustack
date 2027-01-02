"""Only the assigned Worker can read staged-specific launch credentials."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import Response

from gpustack.api.exceptions import ConflictException, ForbiddenException
from gpustack.client.model_instance_client import ModelInstanceClient
from gpustack.routes import model_instances as routes
from gpustack.schemas.deeplink_staged_host import (
    BW150StagedBoundRole,
    BW150StagedRolePair,
    BW150StagedRolePreparationV1,
    BW150StagedRolePorts,
    BW150StagedRoleStartV1,
    BW150StagedRuntimeArtifact,
    BW150StagedScheduledPair,
)
from gpustack.schemas.principals import PrincipalType
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_reservation_seal import (
    ADAPTER_NAMESPACE,
    STAGED_ADAPTER_NAMESPACE,
)
from hack.deeplink.test_bw150_role_start import data
from hack.deeplink.test_bw150_staged_review_contract import staged_fixture
from tests.routes import test_model_instance_pd_config as pd_config

launch_config = pd_config.launch_config


def fixture(launch_config, monkeypatch, tmp_path):
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_STAGED_ISOLATED_ENABLE", "1")
    _, _, _, native = data("prefill")
    _, profile, doc, _, _ = staged_fixture(tmp_path)
    artifact = BW150StagedRuntimeArtifact.model_validate(doc["artifact"])
    pair = BW150StagedRolePair(
        **{
            role: BW150StagedBoundRole.model_validate(
                getattr(native, role).model_dump()
                | {
                    "artifact": artifact.model_dump(),
                    "minimum_vram_bytes": 512,
                    "worker_id": launch_config.instance.worker_id,
                }
            )
            for role in ("prefill", "decode")
        }
    )
    proof = BW150StagedScheduledPair(
        model_id=8,
        revision_id=12,
        execution_id="execution1",
        prefill_instance_id=2,
        decode_instance_id=3,
        pair=pair,
    )
    launch_config.instance.adapter_state = {
        STAGED_ADAPTER_NAMESPACE: proof.model_dump(mode="json")
    }
    launch_config.revision.spec = {
        "disaggregation": {"deeplink_staged_profile": profile.model_dump()}
    }
    prep = BW150StagedRolePreparationV1(
        model_id=8,
        revision_id=12,
        model_instance_id=2,
        execution_id="execution1",
        restart_count=4,
        role="prefill",
        transport="dlslime-staged-host",
    )
    start = BW150StagedRoleStartV1(
        model_id=8,
        revision_id=12,
        model_instance_id=2,
        execution_id="execution1",
        restart_count=4,
        role_binding=pair.prefill,
        ports=BW150StagedRolePorts(api=30000),
        resolved_model_path="/models/checked",
        accelerator="BW150",
        runtime="dcu",
        transport="dlslime-staged-host",
    )
    readers = [AsyncMock(return_value=x) for x in (prep, start, proof)]
    for name, reader in zip(
        (
            "read_staged_bw150_role_preparation",
            "read_staged_bw150_role_start_v1",
            "read_staged_bw150_active_proof",
        ),
        readers,
    ):
        monkeypatch.setattr(routes, name, reader)
    return (prep, start, proof), readers


@pytest.mark.asyncio
async def test_staged_worker_routes_and_no_store(launch_config, monkeypatch, tmp_path):
    results, readers = fixture(launch_config, monkeypatch, tmp_path)
    functions = (
        routes.prepare_staged_bw150_v1,
        routes.read_staged_bw150_start_v1,
        routes.get_staged_bw150_active_proof_v1,
    )
    for i, f in enumerate(functions):
        response = Response()
        extra = {"api_port": 30000} if i == 2 else {}
        result = await f(
            launch_config.session, launch_config.ctx, 2, response, 4, **extra
        )
        assert result == results[i]
        assert response.headers["Cache-Control"] == "no-store"
        more = {"expected_api_port": 30000} if i == 2 else {}
        readers[i].assert_awaited_once_with(
            launch_config.session,
            worker_id=9,
            worker_system_principal_id=77,
            instance_id=2,
            peer_id=3,
            expected_restart_count=4,
            **more,
        )
    with pytest.raises(ConflictException):
        await routes.prepare_native_bw150_v1(
            launch_config.session, launch_config.ctx, 2, Response(), 4
        )
    with pytest.raises(ConflictException) as error:
        await routes.get_pd_execution_config(
            launch_config.session, launch_config.ctx, 2
        )
    assert error.value.message == "Staged DeepLink requires a reviewed native launcher"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure",
    [
        "user",
        "worker",
        "principal",
        "cluster",
        "deleted-worker",
        "no-seal",
        "wrong-role",
        "native-seal",
        "reader-reject",
    ],
)
async def test_staged_worker_route_denies_scope(
    launch_config, monkeypatch, tmp_path, failure
):
    _, readers = fixture(launch_config, monkeypatch, tmp_path)
    user, instance = launch_config.ctx.user, launch_config.instance
    if failure == "user":
        user.kind = PrincipalType.USER
    elif failure == "worker":
        user.worker.id = 99
    elif failure == "principal":
        user.worker.system_principal_id = 99
    elif failure == "cluster":
        user.worker.cluster_id = 99
    elif failure == "deleted-worker":
        user.worker.deleted_at = object()
    elif failure == "no-seal":
        instance.adapter_state = {}
    elif failure == "wrong-role":
        instance.role = "decode"
    elif failure == "native-seal":
        instance.adapter_state[ADAPTER_NAMESPACE] = {}
    elif failure == "reader-reject":
        readers[0].side_effect = DeepLinkArtifactMismatch("stale")
    with pytest.raises((ForbiddenException, ConflictException)):
        await routes.prepare_staged_bw150_v1(
            launch_config.session, launch_config.ctx, 2, Response(), 4
        )
    if failure == "reader-reject":
        readers[0].assert_awaited_once()
    else:
        readers[0].assert_not_awaited()


def test_client_uses_separate_paths_without_cache_fallback(
    launch_config, monkeypatch, tmp_path
):
    results, _ = fixture(launch_config, monkeypatch, tmp_path)
    get = Mock(
        side_effect=[
            httpx.Response(200, json=x.model_dump(mode="json")) for x in results
        ]
    )
    transport = NS(get_httpx_client=Mock(return_value=NS(get=get)))
    client = ModelInstanceClient(transport)
    assert client.prepare_staged_bw150_v1(2, 4) == results[0]
    assert client.read_staged_bw150_start_v1(2, 4) == results[1]
    assert client.get_staged_bw150_active_proof_v1(2, 4, 30000) == results[2]
    assert [call.args[0] for call in get.call_args_list] == [
        "/model-instances/2/staged-bw150/v1/prepare",
        "/model-instances/2/staged-bw150/v1/start",
        "/model-instances/2/staged-bw150/v1/active-proof",
    ]
    assert get.call_args.kwargs["params"] == {"restart_count": 4, "api_port": 30000}
