import hashlib
import json
import httpx
import pytest

from tokenflash.server.external_catalog import (
    browse,
    details,
    import_yaml,
    normalize,
    CatalogError,
)


def test_ngc_uses_only_nim_namespace_and_fixed_base_tags():
    item = {
        "resourceId": "nim/nvidia/vllm-model-free-nim",
        "attributes": [{"key": "latestTag", "value": "latest"}],
    }
    row = normalize("nvcr", item)
    assert row["image_name"].startswith("nvcr.io/nim/nvidia/vllm-model-free-nim:2.")
    assert row["backend"] == "Custom"
    assert row["categories"] == ["llm"]
    assert normalize("nvcr", dict(item, resourceId="nvidia/skills/other")) is None
    assert normalize("nvcr", dict(item, resourceId="nim/bad/../../path")) is None


@pytest.mark.parametrize(
    "provider,raw,repo,category",
    [
        (
            "model_scope",
            {
                "Path": "BAAI",
                "Name": "bge-m3",
                "Tasks": [{"Name": "sentence-embedding"}],
            },
            "BAAI/bge-m3",
            "embedding",
        ),
        (
            "huggingface",
            {"id": "a/b-GGUF", "pipeline_tag": "text-generation", "sha": "1" * 40},
            "a/b-GGUF",
            "llm",
        ),
        (
            "model_scope",
            {
                "Path": "iic",
                "Name": "small",
                "Tasks": [{"Name": "auto-speech-recognition"}],
            },
            "iic/small",
            "speech_to_text",
        ),
        (
            "huggingface",
            {"id": "a/re", "pipeline_tag": "text-ranking"},
            "a/re",
            "reranker",
        ),
    ],
)
def test_public_metadata(provider, raw, repo, category):
    d = normalize(provider, raw)
    assert d["id"] == d["repo_id"] == repo
    assert d["categories"] == [category]
    assert d["is_gguf"] == repo.endswith("GGUF")


@pytest.mark.asyncio
async def test_ms_search_and_revision():
    def upstream(req):
        assert "Authorization" not in req.headers
        if req.method == "PUT":
            assert json.loads(req.content)["Name"] == "q"
            data = {
                "Model": {"Models": [{"Path": "Q", "Name": "qq"}], "TotalCount": 55}
            }
        elif req.url.path.endswith("/revisions"):
            data = {
                "RevisionMap": {"Branches": [{"Revision": "master", "Sha": "b" * 40}]}
            }
        else:
            data = {"Path": "Q", "Name": "qq", "Revision": "master"}
        return httpx.Response(200, json={"Code": 200, "Data": data})

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        r = await browse(client, "model_scope", "q", "", 2, 20)
        assert r["pagination"] == dict(page=2, perPage=20, total=55, totalPage=3)
        assert (await details(client, "model_scope", "Q/qq"))["revision"] == "b" * 40


@pytest.mark.asyncio
async def test_hf_cursor_and_error():
    def upstream(req):
        assert req.url.host == "huggingface.co"
        if req.url.params.get("search") == "error":
            return httpx.Response(503, text="secret")
        return httpx.Response(200, json=[{"id": "Q/a"}, {"id": "Q/b"}, {"id": "Q/c"}])

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        page = await browse(client, "huggingface", "q", "", 2, 1)
        assert page["items"][0]["id"] == "Q/b"
        with pytest.raises(CatalogError) as e:
            await browse(client, "huggingface", "error", "", 1, 2)
        assert "secret" not in str(e.value)
        with pytest.raises(ValueError):
            await details(client, "huggingface", "x/../../foo")


@pytest.mark.asyncio
async def test_recipe_snapshot_has_bounds_and_never_sends_credentials():
    value = b"engine: vllm\n"

    def upstream(req):
        assert "Authorization" not in req.headers
        return httpx.Response(
            200, content=value if req.url.path == "/a.yaml" else b"x" * 300000
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        r = await import_yaml(client, "https://example.com/a.yaml")
        assert r == {
            "content": value.decode(),
            "sha256": hashlib.sha256(value).hexdigest(),
        }
        for url in [
            "http://example.com/x.yaml",
            "https://user:p@example.com/x.yaml",
            "https://example.com/b.yaml",
        ]:
            with pytest.raises(ValueError):
                await import_yaml(client, url)


@pytest.mark.asyncio
async def test_last_partial_hf_page_never_advertises_an_unreachable_page():
    def upstream(req):
        assert int(req.url.params["limit"]) == 1000
        return httpx.Response(200, json=[{"id": f"Q/{i}"} for i in range(1000)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as client:
        page = await browse(client, "huggingface", "", "", 42, 24)
        assert len(page["items"]) == 15
        assert page["pagination"]["totalPage"] == 42
        assert page["pagination"]["capped"] and not page["pagination"]["has_more"]


def test_modelscope_libraries_classify_gguf():
    assert normalize(
        "model_scope", {"Path": "Q", "Name": "x", "Libraries": [{"Name": "GGUF"}]}
    )["is_gguf"]


@pytest.mark.parametrize("engine,version", [("vllm", "3.0.4"), ("sglang", "2.1.9")])
def test_localized_mirror_keeps_the_ngc_id(monkeypatch, engine, version):
    repo = f"nim/nvidia/{engine}-model-free-nim"
    url = f"mirror.example.com/team/{engine}-model-free-nim:{version}"
    monkeypatch.setenv(f"TOKENFLASH_NIM_{engine.upper()}_IMAGE", url)
    row = normalize("nvcr", {"resourceId": repo})
    assert (row["id"], row["image_name"], row["tag"]) == (repo, url, version)
