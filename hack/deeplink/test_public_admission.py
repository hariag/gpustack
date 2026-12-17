"""Public boundaries for the unregistered DeepLink staging profile."""

import pytest
from pydantic import ValidationError

from gpustack.policies.worker_filters.backend_framework_filter import (
    BackendFrameworkFilter,
)
from gpustack.routes.pd_modes import list_pd_modes, list_pd_recipes
from gpustack.schemas.common import ListParams
from gpustack.schemas.models import DisaggregationSpec, Model


@pytest.mark.asyncio
async def test_staged_router_never_appears_in_public_pd_catalogs():
    params = ListParams(page=0, perPage=0, watch=False, sort_by=None)
    modes = await list_pd_modes(params=params)
    names = [
        f"{item.name} {item.display_name or ''}".casefold() for item in modes.items
    ]
    assert any("dynamo" in name for name in names)
    assert not any("deeplink" in name for name in names)
    assert not (await list_pd_modes(params=params, search="deeplink")).items
    assert not (await list_pd_recipes(q="deeplink")).items


@pytest.mark.parametrize(
    "mode",
    [
        "deeplink-staged",
        "deeplink-nixl",
        "deeplink-nixl-lmcache",
        "deeplink-sglang-nixl",
    ],
)
def test_public_deployment_request_rejects_unverified_deeplink_modes(mode):
    with pytest.raises(ValidationError) as error:
        DisaggregationSpec.model_validate({"mode": mode, "topology": "pd"})
    assert any(item["loc"] == ("mode",) for item in error.value.errors())


@pytest.mark.asyncio
@pytest.mark.parametrize("framework", ["cpu", "cuda", "maca"])
async def test_staged_backend_has_no_bundled_runner(framework):
    model = Model(
        name="staged-deeplink",
        source="huggingface",
        huggingface_repo_id="Qwen/Qwen3-0.6B",
        backend="DeepLink",
    )
    filter_ = BackendFrameworkFilter(model)
    assert filter_.backend_name == "DeepLink"
    # No user-supplied custom image or administrator-defined runner is involved.
    # Native discovery must not fall back to the vLLM catalog just because it
    # is the intended first engine for a future verified DeepLink recipe.
    assert not await filter_._has_supported_runners([], [], framework, None, None)
