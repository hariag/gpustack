"""Cluster registration must not emit conflicting TCP listeners."""

from types import SimpleNamespace

import pytest

from tokenflash.api.exceptions import InvalidException
from tokenflash.routes.clusters import check_worker_ports, create_update_check
from tokenflash.schemas.clusters import (
    ClusterCreate,
    ClusterProvider,
    ClusterUpdate,
    K8sOptions,
)
from tokenflash.schemas.config import PredefinedConfigNoDefaults


@pytest.fixture(autouse=True)
def server_url(monkeypatch):
    monkeypatch.setattr(
        "tokenflash.routes.clusters.get_global_config",
        lambda: SimpleNamespace(server_external_url=None),
    )


@pytest.mark.parametrize(
    "provider", [ClusterProvider.Docker, ClusterProvider.Kubernetes]
)
@pytest.mark.parametrize("model", [ClusterCreate, ClusterUpdate])
@pytest.mark.parametrize(
    "overrides",
    [
        {"worker_metrics_port": 10150},
        {"worker_port": 10151},
        {"worker_port": 10002, "worker_metrics_port": 10002},
        {"worker_port": 0},
        {"worker_metrics_port": 65536},
    ],
)
def test_create_update_check_uses_effective_ports(provider, model, overrides):
    request = model(name="demo", worker_config=overrides)
    with pytest.raises(InvalidException) as exc:
        create_update_check(provider, request)
    assert "Worker service and metrics ports" in exc.value.message


def test_valid_custom_and_default_ports():
    for provider in (ClusterProvider.Kubernetes, ClusterProvider.Docker):
        for config in (None, {}, {"worker_port": 1, "worker_metrics_port": 65535}):
            create_update_check(
                provider, ClusterCreate(name="tf", worker_config=config)
            )


def test_kubernetes_still_exposes_two_service_ports_when_monitoring_is_off():
    request = ClusterCreate(
        name="demo",
        worker_config={"disable_worker_metrics": True, "worker_metrics_port": 10150},
    )
    check_worker_ports(ClusterProvider.Docker, request)
    with pytest.raises(InvalidException) as exc:
        check_worker_ports(ClusterProvider.Kubernetes, request)
    assert "must be different" in exc.value.message


def test_partial_updates_use_current_worker_config_and_helm_values():
    existing = SimpleNamespace(
        worker_config=PredefinedConfigNoDefaults(worker_port=9910),
        k8s_options=K8sOptions(helmValues={"worker": {"metricsPort": 9911}}),
    )
    overlay = ClusterUpdate(
        name="tf", k8s_options={"helmValues": {"worker": {"metricsPort": 9910}}}
    )
    worker = ClusterUpdate(name="tf", worker_config={"worker_port": 9911})
    for change in (worker, overlay):
        with pytest.raises(InvalidException) as exc:
            check_worker_ports(ClusterProvider.Kubernetes, change, existing)
        assert "must be different" in exc.value.message
    check_worker_ports(
        ClusterProvider.Kubernetes,
        ClusterUpdate(
            name="tf",
            worker_config={"worker_port": 9911},
            k8s_options={"helmValues": None},
        ),
        existing,
    )
    assert existing.worker_config.worker_port == 9910
    assert existing.k8s_options.helm_values["worker"]["metricsPort"] == 9911


def test_unrelated_update_does_not_rewrite_legacy_ports():
    existing = SimpleNamespace(
        worker_config=PredefinedConfigNoDefaults(worker_port=10151), k8s_options=None
    )
    update = ClusterUpdate(name="tf", description="change description")
    check_worker_ports(ClusterProvider.Kubernetes, update, existing)
    assert "worker_config" not in update.model_fields_set
