"""Native ports use the real shared budget/local allocator, never hard-coded ports."""

import socket
from types import SimpleNamespace as NS

import pytest

from gpustack.schemas.models import BackendEnum, DisaggregationSpec, Model, PortBand
from gpustack.utils.model_ports import model_port_requests
from gpustack.worker.deeplink_native_ports import native_bw150_reserved_ports
from gpustack.worker.serve_manager import ServeManager
from hack.deeplink.test_bw150_local_pd import local_spec


def model():
    spec = local_spec()
    return Model(
        **{
            **spec,
            "disaggregation": DisaggregationSpec.model_validate(spec["disaggregation"]),
        }
    )


def member(identifier):
    return NS(
        id=identifier,
        role="prefill",
        gpu_indexes=[0],
        distributed_servers=None,
        worker_ip="127.0.0.1",
        port=None,
        ports=[],
        named_ports=None,
    )


def test_native_port_budget_and_actual_allocator_are_consistent():
    m = model()
    manager = object.__new__(ServeManager)
    first, second = member(1), member(2)
    second.role = "decode"
    expected = {"_api", "kv_side_channel", "deeplink_lmcache", "deeplink_lmcache_http"}
    for item in (first, second):
        requests = model_port_requests(
            m, item.role, [1], managed=False, backend_family=BackendEnum.VLLM
        )
        assert {x[0] for x in requests} == expected and all(x[1] == 1 for x in requests)
    # Real bound loopback sockets in the isolated test namespace, plus ledger occupancy.
    with socket.socket() as s1, socket.socket() as s2:
        s1.bind(("127.0.0.1", 30000))
        s1.listen()
        s2.bind(("127.0.0.1", 30002))
        s2.listen()
        manager._select_ports(first, m, BackendEnum.VLLM, {30001}, "30000-30020")
        a = native_bw150_reserved_ports(first)
        manager._select_ports(
            second, m, BackendEnum.VLLM, set(first.ports) | {30001}, "30000-30020"
        )
        b = native_bw150_reserved_ports(second)
    assert len(set(first.ports)) == len(set(second.ports)) == 4
    assert not set(first.ports) & set(second.ports)
    assert not (set(first.ports) | set(second.ports)) & {30000, 30001, 30002}
    assert a.api == first.port and b.api == second.port


@pytest.mark.parametrize(
    "bad", ["missing", "extra", "wide", "aliased", "unpublished", "wrong_api_order"]
)
def test_native_port_reservations_fail_closed(bad):
    x = member(1)
    x.port = 30001
    x.ports = [30001, 30002, 30003, 30004]
    x.named_ports = {
        "kv_side_channel": PortBand(base=30002),
        "deeplink_lmcache": PortBand(base=30003),
        "deeplink_lmcache_http": PortBand(base=30004),
    }
    if bad == "missing":
        x.named_ports.pop("deeplink_lmcache")
    elif bad == "extra":
        x.named_ports["other"] = PortBand(base=30005)
    elif bad == "wide":
        x.named_ports["deeplink_lmcache"] = PortBand(base=30003, count=2)
    elif bad == "aliased":
        x.named_ports["deeplink_lmcache"] = PortBand(base=30002)
    elif bad == "unpublished":
        x.ports.pop()
    elif bad == "wrong_api_order":
        x.ports.reverse()
    with pytest.raises(ValueError):
        native_bw150_reserved_ports(x)
