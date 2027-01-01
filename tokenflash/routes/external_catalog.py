"""Read-only provider catalogs and bounded import into an unpublished draft."""

import asyncio
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from tokenflash.api.exceptions import BadRequestException, ServiceUnavailableException
from tokenflash.routes.proxy import replace_hf_endpoint
from tokenflash.server.deps import TenantContextDep
from tokenflash.server.external_catalog import (
    CatalogError,
    browse,
    details,
    import_yaml,
)
from tokenflash.utils.source_revision import PUBLIC_HF_ENDPOINT
from tokenflash.utils.url_security import make_ssrf_request_hook

router = APIRouter()
Provider = Literal["huggingface", "model_scope", "nvcr"]


class RecipeImport(BaseModel):
    url: str = Field(min_length=10, max_length=2048)


def _catalog_api(source: str, endpoint: str) -> str:
    if not endpoint:
        return replace_hf_endpoint("https://huggingface.co/api/models")
    if source != "huggingface" or endpoint != PUBLIC_HF_ENDPOINT:
        raise BadRequestException(message="Unsupported public Hugging Face endpoint.")
    return endpoint + "/api/models"


async def _anonymous(request: httpx.Request) -> None:
    for key in ("cookie", "authorization", "proxy-authorization", "x-api-key"):
        request.headers.pop(key, None)


async def _request(operation, *args, **kwargs):
    hook = make_ssrf_request_hook(
        allowed_schemes=("https",),
        block_private=True,
        block_loopback=True,
        block_reserved=True,
    )
    try:
        async with (
            asyncio.timeout(25),
            httpx.AsyncClient(
                event_hooks={"request": [_anonymous, hook]},
                timeout=15,
                follow_redirects=True,
                max_redirects=3,
                trust_env=False,
            ) as client,
        ):
            return await operation(client, *args, **kwargs)
    except CatalogError as exc:
        raise ServiceUnavailableException(message=str(exc)) from exc
    except ValueError as exc:
        raise BadRequestException(
            message="Invalid catalog input, URL or content."
        ) from exc
    except (OSError, KeyError, TypeError, AttributeError, OverflowError) as exc:
        raise ServiceUnavailableException(
            message="Unable to read the catalog source."
        ) from exc


@router.get("")
async def search_models(
    ctx: TenantContextDep,
    source: Provider,
    search: Annotated[str, Query(max_length=160)] = "",
    categories: Annotated[str, Query(max_length=180)] = "",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    perPage: Annotated[int, Query(ge=1, le=60)] = 24,
    hf_endpoint: Annotated[str, Query(max_length=255)] = "",
) -> dict:
    return await _request(
        browse,
        source,
        search.strip(),
        categories,
        page,
        perPage,
        hf_url=_catalog_api(source, hf_endpoint),
    )


@router.get("/detail")
async def model_detail(
    ctx: TenantContextDep,
    source: Provider,
    id: Annotated[str, Query(min_length=1, max_length=320)],
    hf_endpoint: Annotated[str, Query(max_length=255)] = "",
) -> dict:
    return await _request(
        details,
        source,
        id,
        hf_url=_catalog_api(source, hf_endpoint),
    )


@router.post("/recipe-import")
async def load_recipe(ctx: TenantContextDep, draft: RecipeImport) -> dict:
    return await _request(import_yaml, draft.url)
