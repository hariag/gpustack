"""Org-scoped NIM documents and a separate, assignment-bound Worker endpoint."""

from typing import List

from fastapi import APIRouter
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from tokenflash.api.exceptions import (
    ConflictException,
    ForbiddenException,
    NotFoundException,
)
from tokenflash.api.tenant import (
    TenantContext,
    assert_resource_visible,
    validate_owner_principal,
)
from tokenflash.schemas.models import Model, ModelInstance
from tokenflash.schemas.nim_recipes import (
    DIGEST,
    MODE,
    RECIPE_ID,
    NimRecipeInput,
    NimRecipePublic,
    NimRecipeState,
    NimRecipeSummary,
    NimRecipesPublic,
)
from tokenflash.schemas.principals import PrincipalType, platform_principal_id
from tokenflash.schemas.system_settings import SystemSetting
from tokenflash.server.deps import SessionDep, TenantContextDep
from tokenflash.server.nim_recipes import (
    make_version,
    namespace,
    public_version,
    read_version,
)

router = APIRouter()
worker_router = APIRouter()


def _scope(ctx: TenantContext) -> int:
    owner = ctx.current_principal_id or platform_principal_id()
    validate_owner_principal(owner, ctx, resource_label="NIM recipe")
    return owner


@router.post("/validate", response_model=NimRecipePublic)
async def validate_nim_recipe(
    ctx: TenantContextDep, body: NimRecipeInput
) -> NimRecipePublic:
    return make_version(body, _scope(ctx), ctx.user.id)


@router.post("", response_model=NimRecipePublic)
async def create_nim_recipe(
    session: SessionDep, ctx: TenantContextDep, body: NimRecipeInput
) -> NimRecipePublic:
    owner = _scope(ctx)
    spec = make_version(body, owner, ctx.user.id)
    key = namespace(owner) + spec.id
    conflict = "A NIM recipe with this name and version already exists"
    if await session.get(SystemSetting, key) is not None:
        raise ConflictException(message=conflict)
    row = SystemSetting(
        key=key,
        format_version=1,
        revision=1,
        suspended=False,
        value={
            "metadata": spec.model_dump(mode="json", exclude={"content", "disabled"}),
            "content": spec.content,
        },
        updated_at=spec.created_at,
        updated_by=ctx.user.id,
    )
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise ConflictException(message=conflict) from None
    return spec


@router.get("", response_model=NimRecipesPublic)
async def list_nim_recipes(
    session: SessionDep, ctx: TenantContextDep
) -> NimRecipesPublic:
    owner = _scope(ctx)
    query = (
        select(
            SystemSetting.value["metadata"],
            SystemSetting.suspended,
            SystemSetting.updated_by,
        )
        .where(SystemSetting.key.startswith(namespace(owner)))
        .order_by(SystemSetting.updated_at.desc(), SystemSetting.key)
    )
    items: List[NimRecipeSummary] = []
    for metadata, disabled, author in (await session.execute(query)).all():
        if metadata["owner_principal_id"] != owner:
            continue
        if metadata["temporary"] and author != ctx.user.id:
            continue
        items.append(NimRecipeSummary(**metadata, disabled=disabled))
    return NimRecipesPublic(owner_principal_id=owner, items=items)


@router.get("/{id}", response_model=NimRecipePublic)
async def get_nim_recipe(
    session: SessionDep, ctx: TenantContextDep, id: str
) -> NimRecipePublic:
    row = await read_version(session, _scope(ctx), id, ctx.user.id)
    return public_version(row)


@router.put("/{id}", response_model=NimRecipePublic)
async def set_nim_recipe_state(
    session: SessionDep, ctx: TenantContextDep, id: str, body: NimRecipeState
) -> NimRecipePublic:
    # Retirement blocks new references. Running deployments retain their
    # exact revision so replacing a failed Worker does not change its recipe.
    row = await read_version(session, _scope(ctx), id, ctx.user.id, lock=True)
    if row.suspended != body.disabled:
        row.suspended = body.disabled
        row.revision += 1
    public = public_version(row)
    await session.commit()
    return public


@worker_router.get("/{id}/nim-recipe", response_model=NimRecipePublic)
async def get_instance_nim_recipe(
    session: SessionDep, ctx: TenantContextDep, id: int, restart_count: int
) -> NimRecipePublic:
    """Deliver only the document of this authenticated Worker's current assignment."""
    instance = await ModelInstance.one_by_id(session, id, refresh=True)
    assert_resource_visible(ctx, instance, not_found_message="Model instance not found")
    worker = getattr(ctx.user, "worker", None)
    if (
        ctx.user.kind != PrincipalType.SYSTEM
        or worker is None
        or worker.deleted_at is not None
        or worker.system_principal_id != ctx.user.id
        or worker.id != instance.worker_id
        or worker.cluster_id != instance.cluster_id
    ):
        raise ForbiddenException(message="An assigned Worker is required")
    if (
        instance.deleted_at is not None
        or instance.draining_since is not None
        or (instance.restart_count or 0) != restart_count
    ):
        raise ConflictException(message="NIM instance assignment is no longer current")
    model = await Model.one_by_id(session, instance.model_id, refresh=True)
    if (
        model is None
        or model.deleted_at is not None
        or model.owner_principal_id != instance.owner_principal_id
        or model.cluster_id != instance.cluster_id
        or RECIPE_ID not in (model.env or {})
    ):
        raise NotFoundException(message="NIM recipe not found")
    row = await read_version(
        session,
        model.owner_principal_id,
        model.env[RECIPE_ID],
        assigned=True,
    )
    public = public_version(row)
    if public.digest != model.env.get(DIGEST) or public.engine != model.env.get(MODE):
        raise ConflictException(message="NIM recipe no longer matches the deployment")
    return public
