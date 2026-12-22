"""Review-only Worker route; staged deployments never enter generic launch config."""

import json
from unittest.mock import AsyncMock

import pytest

from gpustack.api.exceptions import ConflictException, ForbiddenException
from gpustack.routes import model_instances as routes
from gpustack.schemas.models import ModelInstance
from gpustack.schemas.principals import PrincipalType
from gpustack.server.pd.deeplink_artifacts import (
    DeepLinkArtifactMismatch,
    profile_digest,
)
from gpustack.server.pd.deeplink_review_policy import load_bw150_review_policy
from hack.deeplink.test_bw150_local_pd import fixtures
from hack.deeplink.test_bw150_native_launch import setup
from tests.routes import test_model_instance_pd_config as pd_tests

launch_config = pd_tests.launch_config


def policy_file(tmp_path):
    p, *_ = fixtures()
    a = setup(p)
    f = tmp_path / "policy.json"
    f.write_text(
        json.dumps(
            [
                dict(
                    artifact=a.model_dump(),
                    prefill_minimum_vram_bytes=1024,
                    decode_minimum_vram_bytes=2048,
                )
            ]
        )
    )
    f.chmod(0o600)
    return p, a, f


@pytest.mark.parametrize(
    "invalid",
    ["off", "duplicate", "bool", "unsafe_mode", "symlink", "wrong_digest", "oversize"],
)
def test_invalid_server_policy_is_rejected(tmp_path, invalid):
    p, _, f = policy_file(tmp_path)
    digest = profile_digest(p)
    if invalid == "off":
        f = None
    elif invalid == "duplicate":
        f.write_text(json.dumps(json.loads(f.read_text()) * 2))
    elif invalid == "bool":
        policy = json.loads(f.read_text())
        policy[0]["prefill_minimum_vram_bytes"] = True
        f.write_text(json.dumps(policy))
    elif invalid == "unsafe_mode":
        f.chmod(0o666)
    elif invalid == "symlink":
        link = tmp_path / "link"
        link.symlink_to(f)
        f = link
    elif invalid == "wrong_digest":
        digest = "sha256:" + "f" * 64
    elif invalid == "oversize":
        f.write_bytes(b" " * ((1 << 20) + 1))
    with pytest.raises(DeepLinkArtifactMismatch):
        load_bw150_review_policy(str(f) if f else None, digest)


def setup_route(launch_config, monkeypatch, tmp_path):
    p, a, f = policy_file(tmp_path)
    launch_config.revision.spec = {
        "disaggregation": {"deeplink_staged_profile": p.model_dump()}
    }
    row = launch_config.instance
    decode = row.model_copy(update=dict(id=3, role="decode"))
    monkeypatch.setattr(
        ModelInstance, "all_by_field", AsyncMock(return_value=[row, decode])
    )
    monkeypatch.setenv("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE", str(f))
    resolver = AsyncMock(return_value=object())
    monkeypatch.setattr(routes, "resolve_native_bw150_scheduled_pair", resolver)
    return p, a, resolver


@pytest.mark.asyncio
async def test_assigned_worker_uses_server_minima_not_client_input(
    launch_config, monkeypatch, tmp_path
):
    _, a, resolver = setup_route(launch_config, monkeypatch, tmp_path)
    result = await routes.get_native_bw150_proof(
        launch_config.session, launch_config.ctx, 2
    )
    assert result is resolver.return_value
    resolver.assert_awaited_once_with(
        launch_config.session,
        model_id=8,
        worker_id=9,
        prefill_instance_id=2,
        decode_instance_id=3,
        reviewed_artifacts=(a,),
        minimum_vram_bytes=(1024, 2048),
        expected_worker_system_principal_id=77,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        "ordinary_user",
        "other_worker",
        "stale_principal",
        "wrong_cluster",
        "off",
        "duplicate",
        "resolver_reject",
    ],
)
async def test_proof_route_denies_bad_scope_or_reservation(
    launch_config, monkeypatch, tmp_path, invalid
):
    _, _, resolver = setup_route(launch_config, monkeypatch, tmp_path)
    worker = launch_config.ctx.user.worker
    if invalid == "ordinary_user":
        launch_config.ctx.user.kind = PrincipalType.USER
    elif invalid == "other_worker":
        worker.id = 99
    elif invalid == "stale_principal":
        worker.system_principal_id = 99
    elif invalid == "wrong_cluster":
        worker.cluster_id = 99
    elif invalid == "off":
        monkeypatch.delenv("GPUSTACK_DEEPLINK_BW150_REVIEW_POLICY_FILE")
    elif invalid == "duplicate":
        monkeypatch.setattr(
            ModelInstance,
            "all_by_field",
            AsyncMock(return_value=[launch_config.instance] * 3),
        )
    elif invalid == "resolver_reject":
        resolver.side_effect = DeepLinkArtifactMismatch("stale")
    with pytest.raises((ForbiddenException, ConflictException)):
        await routes.get_native_bw150_proof(launch_config.session, launch_config.ctx, 2)
    if invalid != "resolver_reject":
        resolver.assert_not_called()


@pytest.mark.asyncio
async def test_generic_execution_config_cannot_bypass_native_review(
    launch_config, monkeypatch, tmp_path
):
    setup_route(launch_config, monkeypatch, tmp_path)
    with pytest.raises(ConflictException) as caught:
        await routes.get_pd_execution_config(
            launch_config.session, launch_config.ctx, 2
        )

    assert caught.value.message == "Staged DeepLink requires a reviewed native launcher"
