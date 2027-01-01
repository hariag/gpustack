"""Organization management — platform admin only.

"Organizations" in the API surface are ORG-kind ``Principal`` rows.
This file is the CRUD adapter that maps the legacy Organization shape
on/off the unified principals table.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func
from sqlmodel import select

from tokenflash.server.db import async_session

from tokenflash.api.access_audit import bind_change
from tokenflash.api.exceptions import (
    AlreadyExistsException,
    ConflictException,
    ForbiddenException,
    InternalServerErrorException,
    InvalidException,
    NotFoundException,
)
from tokenflash.schemas.organizations import (
    OrganizationCreate,
    OrganizationListParams,
    OrganizationPublic,
    OrganizationSummary,
    OrganizationUpdate,
    OrganizationsPublic,
    validate_org_input,
)
from tokenflash.schemas.principals import (
    OrgRole,
    Principal,
    PrincipalType,
    platform_principal_id,
)
from tokenflash.server.deps import SessionDep, TenantContextDep

router = APIRouter()
directory_router = APIRouter()


def _to_public(p: Principal) -> OrganizationPublic:
    return OrganizationPublic.from_principal(p)


@router.get("", response_model=OrganizationsPublic)
async def get_organizations(
    params: OrganizationListParams = Depends(),
    search: Optional[str] = None,
    with_summary: bool = False,
):
    fuzzy_fields = {}
    if search:
        fuzzy_fields = {"name": search, "display_name": search}

    fields = {"deleted_at": None, "kind": PrincipalType.ORG}

    if params.watch:
        return StreamingResponse(
            Principal.streaming(fields=fields, fuzzy_fields=fuzzy_fields),
            media_type="text/event-stream",
        )

    async with async_session() as session:
        page = await Principal.paginated_by_query(
            session=session,
            fields=fields,
            fuzzy_fields=fuzzy_fields,
            page=params.page,
            per_page=params.perPage,
            order_by=params.order_by,
        )
        items = [_to_public(p) for p in page.items]
        if with_summary and items:
            summaries = await _load_organization_summaries(
                session, [item.id for item in items]
            )
            for item in items:
                item.summary = summaries.get(item.id, OrganizationSummary())
        page.items = items
    return page


@router.get("/{id}", response_model=OrganizationPublic)
async def get_organization(session: SessionDep, id: int):
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")
    return _to_public(org)


@router.post("", response_model=OrganizationPublic)
async def create_organization(
    session: SessionDep, org_in: OrganizationCreate, request: Request = None
):
    # Block reserved display-names ("Personal" / "Global") and name
    # patterns ("user-N") on the input side. Validation lives in the
    # route, not the schema, so the same model can serialize
    # already-existing auto-created USER-principals without rejecting
    # them.
    try:
        validate_org_input(display_name=org_in.display_name, name=org_in.name)
    except ValueError as e:
        raise InvalidException(message=str(e))

    # ORG has its own name namespace (see partitioning rationale on
    # ``Principal.name``); a same-named USER / SYSTEM / GROUP lives in a
    # separate partition and does not block Org creation.
    existing = (
        await session.exec(
            select(Principal).where(
                Principal.name == org_in.name,
                Principal.kind == PrincipalType.ORG,
                Principal.deleted_at.is_(None),
            )
        )
    ).first()
    if existing:
        raise AlreadyExistsException(
            message=f"Organization with name '{org_in.name}' already exists."
        )

    try:
        to_create = Principal(
            kind=PrincipalType.ORG,
            name=org_in.name,
            display_name=org_in.display_name,
            description=org_in.description,
        )
        created = await Principal.create(session, to_create)
        bind_change(
            request,
            created.id,
            created.name,
            owner_id=created.id,
            tenant_name=created.name,
        )
        return _to_public(created)
    except Exception as e:
        raise InternalServerErrorException(
            message=f"Failed to create organization: {e}"
        )


@router.put("/{id}", response_model=OrganizationPublic)
async def update_organization(
    session: SessionDep, id: int, org_in: OrganizationUpdate, request: Request = None
):
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")

    try:
        validate_org_input(display_name=org_in.display_name)
    except ValueError as e:
        raise InvalidException(message=str(e))

    try:
        await org.update(session, org_in.model_dump(exclude_unset=True))
    except Exception as e:
        raise InternalServerErrorException(
            message=f"Failed to update organization: {e}"
        )
    bind_change(request, id, org.name, owner_id=id, tenant_name=org.name)
    return _to_public(org)


@router.delete("/{id}")
async def delete_organization(session: SessionDep, id: int, request: Request = None):
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")
    if org.id == platform_principal_id():
        raise ConflictException(
            message="The built-in platform organization cannot be deleted"
        )

    # Block delete when any tenant-owned resource still references this org.
    # FK CASCADE would silently destroy users' resources; surfacing the
    # conflict lets the operator decide.
    blockers = await _has_resources(session, id)
    if blockers:
        raise ConflictException(
            message=(
                "Organization still owns resources: "
                f"{', '.join(blockers)}. Remove them before deleting."
            )
        )

    try:
        bind_change(request, id, org.name, owner_id=id, tenant_name=org.name)
        await org.delete(session)
    except Exception as e:
        raise InternalServerErrorException(
            message=f"Failed to delete organization: {e}"
        )


def _tenant_resource_models() -> tuple[tuple[Any, str], ...]:
    from tokenflash.schemas.api_keys import ApiKey
    from tokenflash.schemas.benchmark import Benchmark
    from tokenflash.schemas.cache_services import CacheService
    from tokenflash.schemas.clusters import Cluster, CloudCredential, WorkerPool
    from tokenflash.schemas.custom_recipes import CustomRecipe
    from tokenflash.schemas.gpu_instance_persistent_volume_types import (
        GPUInstancePersistentVolumeType,
    )
    from tokenflash.schemas.gpu_instance_persistent_volumes import (
        GPUInstancePersistentVolume,
    )
    from tokenflash.schemas.gpu_instance_ssh_public_keys import (
        GPUInstanceSSHPublicKey,
    )
    from tokenflash.schemas.gpu_instance_templates import GPUInstanceTemplate
    from tokenflash.schemas.gpu_instances import GPUInstance
    from tokenflash.schemas.inference_backend import InferenceBackend
    from tokenflash.schemas.model_files import ModelFile
    from tokenflash.schemas.model_provider import ModelProvider
    from tokenflash.schemas.model_routes import ModelRoute
    from tokenflash.schemas.models import Model, ModelInstance
    from tokenflash.schemas.workers import Worker

    return (
        (ApiKey, "api_keys"),
        (Model, "models"),
        (ModelInstance, "model_instances"),
        (ModelRoute, "model_routes"),
        (ModelFile, "model_files"),
        (ModelProvider, "model_providers"),
        (Cluster, "clusters"),
        (WorkerPool, "worker_pools"),
        (Worker, "workers"),
        (CloudCredential, "cloud_credentials"),
        (CacheService, "cache_services"),
        (CustomRecipe, "custom_recipes"),
        (Benchmark, "benchmarks"),
        (InferenceBackend, "inference_backends"),
        (GPUInstance, "gpu_instances"),
        (GPUInstancePersistentVolume, "gpu_instance_persistent_volumes"),
        (GPUInstancePersistentVolumeType, "gpu_instance_persistent_volume_types"),
        (GPUInstanceSSHPublicKey, "gpu_instance_ssh_public_keys"),
        (GPUInstanceTemplate, "gpu_instance_templates"),
    )


async def _resource_blocker_counts(
    session, owner_principal_id: int
) -> List[Dict[str, Any]]:
    """Return resource type labels and active row counts owned by the principal."""
    blockers: List[Dict[str, Any]] = []
    for resource_cls, label in _tenant_resource_models():
        conditions = [resource_cls.owner_principal_id == owner_principal_id]
        if hasattr(resource_cls, "deleted_at"):
            conditions.append(resource_cls.deleted_at.is_(None))
        stmt = select(func.count(resource_cls.id)).where(*conditions)
        count = int((await session.exec(stmt)).one() or 0)
        if count > 0:
            blockers.append({"resource": label, "count": count})

    from tokenflash.schemas.principals import PrincipalMembership

    group_member_stmt = (
        select(func.count(PrincipalMembership.id))
        .join(Principal, Principal.id == PrincipalMembership.member_principal_id)
        .where(
            PrincipalMembership.parent_principal_id == owner_principal_id,
            PrincipalMembership.deleted_at.is_(None),
            Principal.kind == PrincipalType.GROUP,
            Principal.deleted_at.is_(None),
        )
    )
    group_count = int((await session.exec(group_member_stmt)).one() or 0)
    if group_count > 0:
        blockers.append({"resource": "user_groups", "count": group_count})

    return blockers


async def _has_resources(session, owner_principal_id: int) -> list[str]:
    """Return resource types that still belong to this principal."""
    return [
        entry["resource"]
        for entry in await _resource_blocker_counts(session, owner_principal_id)
    ]


async def _load_organization_summaries(
    session, org_ids: List[int]
) -> Dict[int, OrganizationSummary]:
    """Load member, group, cluster, model, and API key counts in batched queries."""
    if not org_ids:
        return {}
    from tokenflash.schemas.api_keys import ApiKey
    from tokenflash.schemas.clusters import Cluster
    from tokenflash.schemas.models import Model
    from tokenflash.schemas.principals import PrincipalMembership

    summaries = {org_id: OrganizationSummary() for org_id in org_ids}

    member_stmt = (
        select(
            PrincipalMembership.parent_principal_id,
            Principal.kind,
            func.count(PrincipalMembership.id),
        )
        .join(Principal, Principal.id == PrincipalMembership.member_principal_id)
        .where(
            PrincipalMembership.parent_principal_id.in_(org_ids),
            PrincipalMembership.deleted_at.is_(None),
            Principal.deleted_at.is_(None),
            Principal.kind.in_((PrincipalType.USER, PrincipalType.GROUP)),
        )
        .group_by(PrincipalMembership.parent_principal_id, Principal.kind)
    )
    for org_id, kind, count in (await session.exec(member_stmt)).all():
        target = summaries.get(org_id)
        if target is None:
            continue
        if kind == PrincipalType.GROUP:
            target.group_count = int(count)
        else:
            target.member_count = int(count)

    for model_cls, field in (
        (Cluster, "cluster_count"),
        (Model, "model_count"),
        (ApiKey, "api_key_count"),
    ):
        stmt = (
            select(model_cls.owner_principal_id, func.count(model_cls.id))
            .where(
                model_cls.owner_principal_id.in_(org_ids),
                model_cls.deleted_at.is_(None),
            )
            .group_by(model_cls.owner_principal_id)
        )
        for org_id, count in (await session.exec(stmt)).all():
            target = summaries.get(org_id)
            if target is not None:
                setattr(target, field, int(count))

    return summaries


# ---- Org directory (slim, non-admin-readable) -------------------------------
#
# The full ``/organizations`` CRUD surface is admin-only. But picker UIs
# need to enumerate Orgs even when the caller is an Org owner — e.g.
# the cluster-detail "Grant access" form, where the cluster's owner Org
# owner picks a target Org to delegate cluster access to.
#
# Mirror the ``/user-directory`` pattern: a slim, paginated, search-
# friendly endpoint that returns the same ``OrganizationsPublic`` shape
# but is gated to platform admin OR the caller-in-owner-role-of-an-Org.
@directory_router.get("/organization-directory", response_model=OrganizationsPublic)
async def list_organization_directory(
    session: SessionDep,
    ctx: TenantContextDep,
    page: int = 1,
    perPage: int = 30,
    search: Optional[str] = None,
):
    if not ctx.is_platform_admin and ctx.org_role != OrgRole.OWNER:
        raise ForbiddenException(message="Insufficient permission")
    fuzzy_fields = {}
    if search:
        fuzzy_fields = {"name": search, "display_name": search}
    fields = {"deleted_at": None, "kind": PrincipalType.ORG}
    page_data = await Principal.paginated_by_query(
        session=session,
        fields=fields,
        fuzzy_fields=fuzzy_fields,
        page=page,
        per_page=perPage,
    )
    page_data.items = [_to_public(p) for p in page_data.items]
    return page_data


@directory_router.get("/organizations/{id}/summary", response_model=OrganizationSummary)
async def get_organization_summary(
    session: SessionDep, ctx: TenantContextDep, id: int
) -> OrganizationSummary:
    """Return aggregate resource and member counts for an organization."""
    if not ctx.is_platform_admin and (
        ctx.current_principal_id != id or ctx.org_role != OrgRole.OWNER
    ):
        raise ForbiddenException(message="Insufficient permission")
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")
    summaries = await _load_organization_summaries(session, [id])
    return summaries.get(id, OrganizationSummary())
