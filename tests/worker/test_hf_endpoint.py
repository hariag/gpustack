from types import SimpleNamespace as NS

import pytest

from tokenflash.utils import source_revision as sr

URL = "https://hf-mirror.com"
SHA = "a" * 40


def sample(endpoint=URL):
    return NS(
        source="huggingface",
        model_source_index="hf:Qwen/Qwen3-0.6B",
        worker_id=7,
        env={sr.REVISION: SHA, "TOKENFLASH_HF_ENDPOINT": endpoint},
    )


def test_per_deployment_mirror_has_a_distinct_worker_identity(tmp_path):
    model = sample()
    assert sr.public_endpoint(model) == URL
    assert sr.model_revision(model) == SHA
    public = sr.revision_index(model, 7, SHA, endpoint=URL)
    file = sample()
    del file.env
    file.source_index = public
    assert sr.file_public_endpoint(file) == URL
    assert sr.file_revision(file) == SHA
    assert sr.snapshot_path(file, 7, SHA, tmp_path) == sr.snapshot_path(
        model, 7, SHA, tmp_path
    )
    model.env.pop("TOKENFLASH_HF_ENDPOINT")
    default = sr.revision_index(model, 7, SHA)
    assert sr.public_endpoint(model) == ""
    assert default != public
    assert sr.snapshot_path(file, 7, SHA, tmp_path) != sr.snapshot_path(
        model, 7, SHA, tmp_path
    )
    file.source_index = public.replace(":hfm:", ":")
    with pytest.raises(ValueError):
        sr.file_revision(file)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://localhost",
        "https://hf-mirror.com.evil",
        "https://u@hf-mirror.com",
        "https://hf-mirror.com/a",
        "https://huggingface.co",
    ],
)
def test_reject_mirror_override_or_incomplete_pin(endpoint):
    with pytest.raises(ValueError):
        sr.model_revision(sample(endpoint))
    obj = sample()
    obj.env.pop(sr.REVISION)
    with pytest.raises(ValueError):
        sr.model_revision(obj)
    obj = sample()
    obj.source = "model_scope"
    with pytest.raises(ValueError):
        sr.model_revision(obj)


@pytest.mark.parametrize(
    "key", ["HF_TOKEN", "HUGGING_FACE_HUB_TOKEN", "HF_ENDPOINT", "HUGGINGFACE_TOKEN"]
)
def test_public_mirror_rejects_credentials_and_sdk_endpoint_overrides(key):
    obj = sample()
    obj.env[key] = "not-a-real-credential"
    with pytest.raises(ValueError, match="credentials"):
        sr.model_revision(obj)


@pytest.mark.asyncio
async def test_catalog_hook_strips_credentials_including_after_redirects():
    import httpx
    from tokenflash.routes.external_catalog import _anonymous

    request = httpx.Request(
        "GET", URL, headers={"Cookie": "session=example", "Authorization": "example"}
    )
    await _anonymous(request)
    assert "authorization" not in request.headers
    assert "cookie" not in request.headers


@pytest.mark.asyncio
async def test_public_catalog_mirror_is_opt_in_and_only_for_hf(monkeypatch):
    from tokenflash.routes import external_catalog as routes

    seen = []

    async def request(*args, **kwargs):
        seen.append(kwargs["hf_url"])
        return {}

    monkeypatch.setattr(routes, "_request", request)
    await routes.search_models(None, "huggingface", hf_endpoint=URL)
    await routes.model_detail(None, "huggingface", "org/model", hf_endpoint=URL)
    assert seen == [URL + "/api/models"] * 2
    for name, url in (("model_scope", URL), ("huggingface", "http://127.0.0.1")):
        with pytest.raises(routes.BadRequestException):
            await routes.search_models(None, name, hf_endpoint=url)
    assert len(seen) == 2
