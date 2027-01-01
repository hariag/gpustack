from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from gpustack.schemas.deeplink_local_launch import (
    BW150BoundRole,
    BW150LocalRolePair,
    BW150ScheduledPair,
)
from gpustack.schemas.models import ModelInstanceStateEnum as State, PortBand
from gpustack.server.pd.deeplink_artifacts import DeepLinkArtifactMismatch
from gpustack.server.pd.deeplink_reservation_seal import ADAPTER_NAMESPACE
from gpustack.server.pd.deeplink_role_start import resolve_native_bw150_role_start
from hack.deeplink.test_bw150_local_pd import fixtures
from hack.deeplink.test_bw150_native_inventory import sample
from hack.deeplink.test_bw150_native_launch import setup


def set_ports(row, first):
    row.port = first
    row.ports = list(range(first, first + 4))
    row.named_ports = {
        "kv_side_channel": PortBand(base=first + 1),
        "deeplink_lmcache": PortBand(base=first + 2),
        "deeplink_lmcache_http": PortBand(base=first + 3),
    }


def data(role):
    profile, *_ = fixtures()
    common = dict(
        worker_id=73,
        worker_uuid="test-worker",
        server_generation=uuid4(),
        server_sequence=3,
        received_at=datetime.now(timezone.utc),
        artifact=setup(profile),
    )
    row_base = dict(
        worker_id=73,
        model_id=4,
        cluster_id=8,
        owner_principal_id=6,
        pd_revision_id=7,
        group_id="4-exec-1",
        deleted_at=None,
        draining_since=None,
        spans_workers=False,
        distributed_servers=None,
        port=None,
        ports=[],
        named_ports=None,
    )
    roles = ("prefill", "decode")
    devices = sample().devices
    pair = BW150LocalRolePair(
        **{
            name: BW150BoundRole(role=name, device=device, **common)
            for name, device in zip(roles, devices)
        }
    )
    seal = BW150ScheduledPair(
        model_id=4,
        revision_id=7,
        execution_id="exec-1",
        prefill_instance_id=25,
        decode_instance_id=26,
        pair=pair,
    ).model_dump(mode="json")
    rows = {
        name: NS(
            id=identifier,
            role=name,
            state=State.STARTING if name == role else State.SCHEDULED,
            gpu_indexes=[device.gpu_index],
            computed_resource_claim=NS(vram={device.gpu_index: 1024}),
            adapter_state={ADAPTER_NAMESPACE: deepcopy(seal)},
            **row_base,
        )
        for name, identifier, device in zip(roles, (25, 26), devices)
    }
    member = rows[role]
    peer = rows["decode" if role == "prefill" else "prefill"]
    set_ports(member, 30000)
    model = NS(
        id=4,
        cluster_id=8,
        owner_principal_id=6,
        deleted_at=None,
        replicas=1,
        disaggregation=NS(deeplink_staged_profile=profile),
        pd_revision_state=NS(
            execution_id="exec-1", target_revision_id=7, running_revision_id=None
        ),
    )
    return model, member, peer, pair


def refreshed(pair, **update):
    return BW150LocalRolePair(
        **{r: getattr(pair, r).model_copy(update=update) for r in ("prefill", "decode")}
    )


@pytest.mark.parametrize("role", ["prefill", "decode"])
@pytest.mark.parametrize("peer_state", [State.SCHEDULED, State.STARTING, State.RUNNING])
def test_normal_lifecycle_with_heartbeat(role, peer_state):
    model, member, peer, pair = data(role)
    peer.state = peer_state
    if peer_state != State.SCHEDULED:
        set_ports(peer, 31000)
    current = refreshed(
        pair,
        server_sequence=4,
        received_at=pair.prefill.received_at + timedelta(seconds=1),
    )
    result = resolve_native_bw150_role_start(model, member, peer, current, role=role)
    assert result.model_instance_id == member.id
    assert result.ports.api == member.port and result.ports.lmcache_http == 30003
    assert result.role_binding == getattr(current, role)
    assert result.revision_id == 7


@pytest.mark.parametrize(
    "case",
    [
        'wrong-stage',
        'wrong-role',
        'retired-peer',
        'revision',
        'execution',
        'owner',
        'cluster',
        'gpu',
    ],
)
def test_rejects_invalid_lifecycle(case):
    model, member, peer, pair = data("prefill")
    role = "prefill"
    if case == "wrong-stage":
        member.state = State.RUNNING
    elif case == "wrong-role":
        role = "decode"
    elif case == "retired-peer":
        peer.state = State.ERROR
    elif case == "revision":
        model.pd_revision_state.target_revision_id = 8
    elif case == "execution":
        model.pd_revision_state.execution_id = "exec-2"
    elif case == "owner":
        member.owner_principal_id += 1
    elif case == "cluster":
        peer.cluster_id += 1
    elif case == "gpu":
        member.gpu_indexes = [peer.gpu_indexes[0]]
    with pytest.raises(DeepLinkArtifactMismatch):
        resolve_native_bw150_role_start(model, member, peer, pair, role=role)


@pytest.mark.parametrize(
    "case",
    [
        'claim',
        'draining',
        'disabled',
        'seal-missing',
        'seal-extra',
        'seal-disagrees',
        'port-missing',
        'port-overlap',
    ],
)
def test_rejects_invalid_placement(case):
    model, member, peer, pair = data("prefill")
    role = "prefill"
    if case == "claim":
        member.computed_resource_claim.vram[member.gpu_indexes[0]] = 0
    elif case == "draining":
        peer.draining_since = datetime.now(timezone.utc)
    elif case == "disabled":
        model.disaggregation.deeplink_staged_profile = None
    elif case == "seal-missing":
        peer.adapter_state = {}
    elif case == "seal-extra":
        for row in (member, peer):
            row.adapter_state[ADAPTER_NAMESPACE]["invalid"] = True
    elif case == "seal-disagrees":
        peer.adapter_state[ADAPTER_NAMESPACE]["execution_id"] = "exec-2"
    elif case == "port-missing":
        member.ports.pop()
    elif case == "port-overlap":
        set_ports(peer, member.port + 3)
    with pytest.raises(DeepLinkArtifactMismatch):
        resolve_native_bw150_role_start(model, member, peer, pair, role=role)


@pytest.mark.parametrize(
    "case",
    [
        'peer-starting-no-ports',
        'generation',
        'sequence',
        'timestamp',
        'device-remap',
        'artifact',
    ],
)
def test_rejects_invalid_inventory(case):
    model, member, peer, pair = data("prefill")
    role = "prefill"
    if case == "peer-starting-no-ports":
        peer.state = State.STARTING
    elif case == "generation":
        pair = refreshed(pair, server_generation=uuid4())
    elif case == "sequence":
        pair = refreshed(pair, server_sequence=2)
    elif case == "timestamp":
        pair = refreshed(
            pair, received_at=pair.prefill.received_at - timedelta(seconds=1)
        )
    elif case == "device-remap":
        fresh_device = pair.prefill.device.model_copy(
            update={"pci_bdf": "0000:ba:00.0"}
        )
        pair = pair.model_copy(
            update={"prefill": pair.prefill.model_copy(update={"device": fresh_device})}
        )
    elif case == "artifact":
        pair = refreshed(
            pair,
            artifact=pair.prefill.artifact.model_copy(
                update={"profile_digest": "sha256:" + "0" * 64}
            ),
        )
    with pytest.raises(DeepLinkArtifactMismatch):
        resolve_native_bw150_role_start(model, member, peer, pair, role=role)
