from pathlib import Path
from types import SimpleNamespace

import pytest

from tokenflash.utils.source_revision import (
    REVISION,
    file_revision,
    model_revision,
    revision_index,
    verify_pinned_path,
)

SHA = "ab" * 20


@pytest.mark.parametrize("mirrored", [False, True])
def test_pinned_mount_exposes_just_the_verified_snapshot(monkeypatch, mirrored):
    from tokenflash.worker.backends import base

    monkeypatch.setattr(
        base.runtime_envs, "TOKENFLASH_RUNTIME_DEPLOY_MIRRORED_DEPLOYMENT", mirrored
    )
    monkeypatch.setattr(base, "_chat_templates_mount", lambda *args: None)
    server = SimpleNamespace(
        _model=SimpleNamespace(source="model_scope", env={REVISION: SHA}),
        _model_path="/worker/cache/revisions/identifier/commit/snapshot",
        _pd_injection=lambda: None,
    )
    mounts = base.InferenceServer._get_configured_mounts(server)
    assert [m.path for m in mounts] == [server._model_path]
    assert mounts[0].mode == base.ContainerMountModeEnum.ROX
    assert mounts[0].volume.host_path == server._model_path


def _file(hf=True):
    from tokenflash.schemas.model_files import ModelFile
    from tokenflash.schemas.models import SourceEnum

    obj = ModelFile(
        id=8,
        worker_id=12,
        source=SourceEnum.HUGGING_FACE if hf else SourceEnum.MODEL_SCOPE,
        huggingface_repo_id="org/model" if hf else None,
        model_scope_model_id=None if hf else "org/model",
    )
    obj.source_index = revision_index(obj, 12, SHA)
    return obj


@pytest.mark.parametrize("hf", [False, True])
def test_snapshot_locks_source_worker_and_commit(tmp_path, monkeypatch, hf):
    from tokenflash.worker import downloaders

    obj = _file(hf)
    calls = []

    def snapshot(**kwargs):
        calls.append(kwargs)
        assert kwargs["revision"] == SHA
        folder = Path(kwargs["local_dir"])
        (folder / "config.json").write_text("{}")
        (folder / "model.safetensors").write_bytes(b"weights")
        return str(folder)

    monkeypatch.setattr(downloaders, "modelscope_snapshot_download", snapshot)
    monkeypatch.setattr(downloaders, "hf_snapshot_download", snapshot)
    paths = downloaders.download_model(obj, cache_dir=str(tmp_path))
    assert len(calls) == 1
    assert calls[0]["repo_id" if hf else "model_id"] == "org/model"
    assert SHA in paths[0]
    assert Path(paths[0]).stat().st_mode & 0o005 == 0o005
    assert Path(paths[0]).parent.stat().st_mode & 0o077 == 0
    for name in ("config.json", "model.safetensors"):
        assert (Path(paths[0]) / name).is_file()
    assert file_revision(obj) == SHA
    verify_pinned_path(obj, 12, SHA, paths[0], tmp_path)
    with pytest.raises(ValueError):
        verify_pinned_path(obj, 12, SHA, str(tmp_path), tmp_path)
    obj.worker_id = 13
    with pytest.raises(ValueError):
        file_revision(obj)


@pytest.mark.parametrize(
    "changes",
    [
        {"source": "local_path"},
        {"huggingface_filename": "a.gguf"},
        {"roles": ["prefill"]},
        {"env": {}, "roles": [SimpleNamespace(env={REVISION: SHA})]},
        {"lora_list": ["adapter"]},
        {"distributed_inference_across_workers": True},
        {"env": {REVISION: "main"}},
        {"env": {REVISION: "a" * 39}},
        {"env": {REVISION: ""}},
    ],
)
def test_revision_rejects_unsupported_source_or_topology(changes):
    args = dict(source="huggingface", env={REVISION: SHA})
    assert model_revision(SimpleNamespace(**args)) == SHA
    with pytest.raises(ValueError):
        model_revision(SimpleNamespace(**{**args, **changes}))


def test_failed_snapshot_is_not_published(tmp_path, monkeypatch):
    from tokenflash.worker import downloaders

    obj = _file()

    def partial(**kwargs):
        (Path(kwargs["local_dir"]) / "config.json").write_text("{}")
        raise RuntimeError("download interrupted")

    monkeypatch.setattr(downloaders, "hf_snapshot_download", partial)
    with pytest.raises(RuntimeError):
        downloaders.download_model(obj, cache_dir=str(tmp_path))
    assert not list(tmp_path.rglob("config.json"))


@pytest.mark.asyncio
async def test_delayed_file_cleanup_cannot_delete_reacquired_snapshot(
    tmp_path, monkeypatch
):
    from tokenflash.worker import downloaders
    from tokenflash.worker.model_file_manager import ModelFileManager

    def snapshot(**kwargs):
        (Path(kwargs["local_dir"]) / "config.json").write_text("{}")

    monkeypatch.setattr(downloaders, "hf_snapshot_download", snapshot)
    old, new = _file(), _file()
    new.id = old.id + 1
    for obj in (old, new):
        obj.resolved_paths = downloaders.download_model(obj, cache_dir=str(tmp_path))
    cached = Path(new.resolved_paths[0])
    manager = object.__new__(ModelFileManager)
    manager._config = SimpleNamespace(cache_dir=str(tmp_path), log_dir=str(tmp_path))
    await manager._delete_model_file(old)
    assert (cached / "config.json").is_file()
    await manager._delete_model_file(new)
    assert not cached.exists()


def test_different_revisions_or_workers_do_not_reuse_an_index():
    obj = SimpleNamespace(source="huggingface", model_source_index="base")
    indexes = {
        obj.model_source_index,
        revision_index(obj, 12, SHA),
        revision_index(obj, 12, "a" * 40),
        revision_index(obj, 13, SHA),
    }
    assert len(indexes) == 4


def test_controller_rejects_legacy_worker_and_drops_stale_links():
    from tokenflash.server.controllers import _prepare_managed_artifacts

    current = _file()
    current.cluster_id = 7
    stale = _file()
    stale.id = 20
    stale.source_index = stale.model_source_index
    instance = SimpleNamespace(
        model_files=[stale, current],
        worker_id=12,
        cluster_id=7,
        role=None,
        draft_model_source=None,
        distributed_servers=None,
        resolved_path="/stale",
        source=current.source,
        model_source_index=current.model_source_index,
    )
    model = SimpleNamespace(
        source=current.source,
        model_source_index=current.model_source_index,
        env={REVISION: SHA},
    )
    with pytest.raises(ValueError, match="Upgrade"):
        _prepare_managed_artifacts(instance, model, None)
    status = SimpleNamespace(model_artifact_features=["source_revision_v1"])
    worker = SimpleNamespace(status=status)
    assert _prepare_managed_artifacts(instance, model, worker) == SHA
    assert instance.model_files == [current]
    assert instance.resolved_path is None
    model.env = {}
    _prepare_managed_artifacts(instance, model, worker)
    assert instance.model_files == []
