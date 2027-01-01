"""Report persistence without mirroring the Worker's private data bind."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tokenflash.worker.benchmark import runner as module


@pytest.fixture
def mirrored(tmp_path, monkeypatch):
    data = tmp_path / 'worker'
    reports = data / 'benchmarks'
    reports.mkdir(parents=True)
    runner = object.__new__(module.BenchmarkRunner)
    runner._config = SimpleNamespace(data_dir=str(data))
    runner._model_path = '/cache/models/small'
    runner._benchmark_dir = str(reports)
    mounts = [
        {'Destination': str(data), 'Type': 'bind', 'Source': '/srv/node', 'RW': True}
    ]
    docker = Mock()
    docker.is_supported.return_value = True
    docker._find_self_container.return_value = SimpleNamespace(attrs={'Mounts': mounts})
    monkeypatch.setattr(module, 'DockerDeployer', lambda: docker)
    monkeypatch.setattr(
        module.runtime_envs, 'TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT', True
    )
    ignored = {str(data)}
    monkeypatch.setattr(
        module.runtime_envs,
        'TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT_IGNORE_VOLUMES',
        ignored,
    )
    return runner, mounts, ignored, docker, reports


def test_excluded_data_bind_shares_only_results(mirrored):
    runner, _, _, _, reports = mirrored
    (mount,) = runner._get_configured_mounts()
    assert mount.path == str(reports)
    assert mount.host_path == '/srv/node/benchmarks'
    assert mount.mode == module.ContainerMountModeEnum.RWX


def test_normal_mirroring_and_custom_paths_do_not_add_mounts(mirrored):
    runner, _, ignored, docker, _ = mirrored
    ignored.clear()
    assert runner._get_configured_mounts() == []
    ignored.add('/unrelated')
    assert runner._get_configured_mounts() == []
    ignored.add(runner._config.data_dir)
    runner._benchmark_dir = '/mnt/independent'
    assert runner._get_configured_mounts() == []
    docker._find_self_container.assert_not_called()


def test_explicit_nested_mount_takes_precedence(mirrored):
    runner, mounts, ignored, _, reports = mirrored
    mounts.append({'Destination': str(reports), 'Type': 'volume'})
    assert runner._get_configured_mounts() == []
    ignored.add(str(reports))
    with pytest.raises(ValueError, match='explicitly excluded'):
        runner._get_configured_mounts()


def test_non_docker_workers_keep_runtime_mounts(mirrored):
    runner, _, _, docker, _ = mirrored
    docker.is_supported.return_value = False
    assert runner._get_configured_mounts() == []
    docker._find_self_container.assert_not_called()


def test_missing_container_does_not_guess(mirrored):
    runner, _, _, docker, _ = mirrored
    docker._find_self_container.return_value = None
    with pytest.raises(ValueError, match='Cannot identify'):
        runner._get_configured_mounts()


@pytest.mark.parametrize(
    'change',
    [
        {'Source': ''},
        {'Source': 'relative'},
        {'Source': '/'},
        {'RW': False},
        {'Type': 'volume'},
    ],
)
def test_unsupported_worker_storage_does_not_expose_data(mirrored, change):
    runner, mounts, _, _, _ = mirrored
    mounts[0].update(change)
    with pytest.raises(ValueError, match='dedicated writable mount'):
        runner._get_configured_mounts()


def test_link_to_private_data_is_rejected(mirrored):
    runner, _, _, _, reports = mirrored
    reports.rmdir()
    reports.symlink_to(reports.parent)
    with pytest.raises(ValueError, match='dedicated writable mount'):
        runner._get_configured_mounts()


def test_non_mirrored_model_and_report_mounts_unchanged(mirrored, monkeypatch):
    runner, _, _, docker, reports = mirrored
    monkeypatch.setattr(
        module.runtime_envs, 'TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT', False
    )
    assert [m.path for m in runner._get_configured_mounts()] == [
        '/cache/models',
        str(reports),
    ]
    docker._find_self_container.assert_not_called()
