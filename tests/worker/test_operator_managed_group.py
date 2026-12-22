"""Worker-managed operator cohort contract tests with no Docker daemon or GPU."""

from types import SimpleNamespace

from dataclasses import replace

import pytest

from gpustack.native_prefill import operator_managed_group as impl
from gpustack.native_prefill.operator_worker_authority import OperatorLaunch
from gpustack.native_prefill.private_network import OwnedPrivateNetwork
from gpustack.native_prefill.protected_docker import Component
from gpustack.native_prefill.protected_profile import ProtectedProfile
from gpustack.schemas.models import ModelInstanceLaunchIdentity
from gpustack.server.pd.operator_engine_facts import AuthorizedScope, EngineFacts

GPU = "GPU-97a3b21a-3cef-4f06-82a6-948b88ed55d2"
DECODE_GPU = "GPU-97a3b21b-3cef-4f06-82a6-948b88ed55d2"
CONFIG = "sha256:" + "a" * 64
LABELS = {"gpustack.ai/runtime-model": "owned"}


def _launch(role, instance_id, restart=1, revision=5):
    facts = EngineFacts(
        AuthorizedScope(3, 4), role, "registry.example.invalid/engine",
        "sha256:" + "b" * 64, CONFIG, "linux/amd64", "0.33.0",
        (("vllm", "0.33.0"), ("nixl", "1.5.0")),
        "sha256:" + "c" * 64, 90, "13.0",
    )
    actor = ModelInstanceLaunchIdentity(
        instance_id=instance_id, worker_id=6, pid=600 + instance_id, restart_count=restart,
    )
    return OperatorLaunch(actor, facts.scope, role, 7, "committed", "spec",
                          revision, 2, "catalog", GPU if role == "prefill" else DECODE_GPU, facts)


def _member(role, instance_id):
    launch = _launch(role, instance_id)
    name = f"managed-{role}-{instance_id}"
    item = SimpleNamespace(name=name)
    component = Component(name, "run", ProtectedProfile(CONFIG, 65534, 65534, (), launch.uuid),
                          {"labels": LABELS})
    return launch, item, (component,)


class _NotFound(Exception):
    status_code = 404


def test_live_cohort_identity_and_exact_retirement(monkeypatch):
    calls = SimpleNamespace(open=[], close=[], revalidate=[], live={}, members=[])
    p, d = _member("prefill", 11), _member("decode", 12)

    def create(collection, components, *, before_start, after_init, network_gate):
        assert len(components) == 1
        component, = components
        before_start()
        ident = str(len(calls.live)+1) * 64
        obj = SimpleNamespace(id=ident, attrs={"Id": ident}, reload=lambda: None)
        calls.live[ident] = obj
        calls.members.append((component, network_gate._prior_verified_ids))
        return (obj,)

    def open_network(collection, scope):
        calls.open.append(scope)
        assert scope.group != "committed"
        return impl.OperatorNetworkGate.__init__.__globals__["OwnedPrivateNetwork"](
            "4"*64, "unique-approved-network", scope,
        )

    def get_container(ident):
        try:
            return calls.live[ident]
        except KeyError:
            raise _NotFound from None

    def check(*, container_id, **_):
        assert container_id in calls.live

    monkeypatch.setattr(impl, "open_network", open_network)
    monkeypatch.setattr(impl, "close_network", lambda coll, net: calls.close.append(net.id))
    monkeypatch.setattr(impl, "create_verified", create)
    monkeypatch.setattr(
        impl.OperatorNetworkGate.__init__.__globals__["OwnedPrivateNetwork"], "verify_attachment",
        lambda net, attrs, **kwargs: check(**kwargs)
    )

    def get_image(ref):
        assert ref == p[0].facts.immutable_image
        return SimpleNamespace(id=CONFIG, attrs={
            "Id": CONFIG, "Os": "linux", "Architecture": "amd64",
            "RepoDigests": [p[0].facts.immutable_image],
        })

    group = impl.ManagedOperatorGroup(
        impl.GroupIdentity.from_launch(p[0]), object(),
        SimpleNamespace(get=get_container), SimpleNamespace(get=get_image),
    )
    authority = SimpleNamespace(require_workload=lambda launch, item: calls.revalidate.append((launch, item)))

    def publish(member):
        launch, item, components = member
        return group.publish(
            launch=launch, local_item=item, components=components, authority=authority,
            runtime_labels=LABELS, after_init=lambda _: None,
        )

    with pytest.raises(ValueError, match="fresh member"):
        publish((_launch("prefill", 10, revision=8), p[1], p[2]))
    po, = publish(p)
    with pytest.raises(ValueError, match="fresh member"):
        publish((replace(d[0], uuid=p[0].uuid), d[1], d[2]))
    de, = publish(d)
    assert len(calls.open) == 1
    assert calls.members[1][1] == {po.id}
    assert calls.members[0][0].policy.network_mode == calls.members[1][0].policy.network_mode
    assert len(calls.revalidate) == 4
    with pytest.raises(ValueError, match="fresh member"):
        publish(p)
    with pytest.raises(ValueError, match="does not match"):
        group.confirm_member_retired(name=p[1].name, instance_id=11, restart_count=2)
    with pytest.raises(ValueError, match="still exists"):
        group.confirm_member_retired(name=p[1].name, instance_id=11, restart_count=1)
    del calls.live[po.id]
    group.confirm_member_retired(name=p[1].name, instance_id=11, restart_count=1)
    assert not calls.close
    del calls.live[de.id]
    group.confirm_member_retired(name=d[1].name, instance_id=12, restart_count=1)
    assert calls.close == ["4"*64]
    with pytest.raises(ValueError, match="fresh member"):
        publish(p)


def test_normal_runtime_retirement_taps_owned_dispatcher_after_absence(monkeypatch):
    from gpustack.worker import serve_manager as sm

    calls = []
    found = [True, True, False, False]
    manager = SimpleNamespace(
        _managed_launches={}, _clear_rank_health=lambda _: None, _is_provisioning=lambda _: False,
        _wait_for_managed_engine_logs=lambda *_: None,
        _managed_runtime_workloads=lambda *_args, **_kwargs: {"exact-workload": found.pop(0)},
        _protected_registered_publisher=SimpleNamespace(confirm_retired=lambda mi: calls.append(mi.id)),
    )
    monkeypatch.setattr(sm, "delete_workload", lambda _: None)
    row = SimpleNamespace(id=11, restart_count=6)
    assert not sm.ServeManager._delete_managed_workloads(manager, row)
    assert not calls
    assert sm.ServeManager._delete_managed_workloads(manager, row)
    assert calls == [11]


def test_runtime_adapter_uses_verified_registered_labels():
    from importlib.metadata import version
    from gpustack_runtime.deployer.docker import _LABEL_WORKLOAD

    assert version("gpustack-runtime") == "0.2.13.post2"
    launch, item, parts = _member("prefill", 11)
    item.worker_id = launch.actor.worker_id
    manager = SimpleNamespace(_registered_workload_labels=lambda *_args: LABELS)
    plan = SimpleNamespace(name=item.name, labels=LABELS.copy())
    owner, vetted, finish = impl.OperatorDockerRuntime().bind_registered_plan(
        manager, object(), item, plan, launch=launch, components=parts,
    )
    assert owner == LABELS
    assert vetted[0].create_options["labels"][_LABEL_WORKLOAD] == plan.name
    finish(SimpleNamespace(wait=lambda **_: {"StatusCode": 0}))
    with pytest.raises(ValueError, match="did not succeed"):
        finish(SimpleNamespace(wait=lambda **_: {"StatusCode": 1}))
    plan.labels[_LABEL_WORKLOAD] = "pretend-owned-workload"
    with pytest.raises(ValueError, match="do not match"):
        impl.OperatorDockerRuntime().bind_registered_plan(
            manager, object(), item, plan, launch=launch, components=parts,
        )


def test_private_http_address_is_owned_endpoint_and_not_host_route():
    launch, item, components = _member("prefill", 11)
    ipconfig = {"Subnet":"172.30.11.0/24", "Gateway":"172.30.11.1"}
    cid = "5"*64
    endpoint = {"NetworkID":"4"*64,"EndpointID":"ep-private","IPAddress":"172.30.11.9"}
    group = impl.ManagedOperatorGroup(
        impl.GroupIdentity.from_launch(launch), None, None, None,
    )
    scope = impl.NetworkScope(3, 7, "test-nonce", launch.revision_id, launch.actor.worker_id)
    group._network = OwnedPrivateNetwork("4"*64,"group-owned",scope)
    labels = {"gpustack.ai/protected-network-owner":scope.label(),
              "gpustack.ai/protected-network-owner-role":launch.role}
    network = SimpleNamespace(reload=lambda:None, attrs={
        "Id":"4"*64,"Name":"group-owned","Driver":"bridge","Scope":"local","Internal":True,
        "Ingress":False,"EnableIPv6":False,"Attachable":False,"Labels":labels,
        "Containers":{cid:{"EndpointID":"ep-private","IPv4Address":"172.30.11.9/24"}},
        "IPAM":{"Config":[ipconfig]},
    })
    container = SimpleNamespace(reload=lambda:None, attrs={
        "Id":cid,"State":{"Running":True},"Image":CONFIG,"Config":{"Labels":labels},
        "HostConfig":{"NetworkMode":"group-owned","Runtime":"runc","Privileged":False},
        "NetworkSettings":{"Networks":{"group-owned":endpoint}},
    })
    group._networks=SimpleNamespace(get=lambda _:network)
    group._containers=SimpleNamespace(get=lambda _:container)
    group._members[item.name] = ((11,1),launch.role,(cid,),(cid,),launch.uuid)
    assert group.private_host(launch,item.name)=="172.30.11.9"
    for address in ("", "127.0.0.1", "172.30.11.1", "172.30.11.10", "172.18.0.2"):
        endpoint["IPAddress"]=address
        with pytest.raises(ValueError):
            group.private_host(launch,item.name)
    endpoint["IPAddress"]="172.30.11.9"
    container.attrs["State"]["Running"]=False
    with pytest.raises(ValueError, match="not the running"):
        group.private_host(launch,item.name)
