"""Organization management — platform admin only.

"Organizations" in the API surface are ORG-kind ``Principal`` rows.
This file is the CRUD adapter that maps the legacy Organization shape
on/off the unified principals table.
"""

from math import ceil
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.server.db import async_session

from gpustack.api.auth import get_admin_user
from gpustack.api.exceptions import (
    AlreadyExistsException,
    ConflictException,
    ForbiddenException,
    InternalServerErrorException,
    InvalidException,
    NotFoundException,
)
from gpustack.schemas.common import Pagination
from gpustack.schemas.organizations import (
    InitialOrganizationOwnerPublic,
    InitialOrganizationOwnersPublic,
    OrganizationCreate,
    OrganizationListParams,
    OrganizationPublic,
    OrganizationUpdate,
    OrganizationsPublic,
    validate_org_input,
)
from gpustack.schemas.principals import (
    AuthProviderEnum,
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
    platform_principal_id,
)
from gpustack.schemas.user_passwords import UserPassword
from gpustack.server.deps import SessionDep, TenantContextDep
from gpustack.server.organization_owner_gate import (
    OWNER_LIFECYCLE_REVIEW_KEY,
    prepare_platform_identity_write,
)

router = APIRouter()
directory_router = APIRouter()
AdminActorForOwnerReview = Annotated[Principal | None, Depends(get_admin_user)]


def _to_public(p: Principal) -> OrganizationPublic:
    return OrganizationPublic.from_principal(p)


@router.get("", response_model=OrganizationsPublic)
async def get_organizations(
    params: Annotated[OrganizationListParams, Depends()],
    search: Optional[str] = None,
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
        page.items = [_to_public(p) for p in page.items]
    return page


def _eligible_initial_owners():
    """Keep admin picker eligibility and the guarded write predicate identical."""
    credential_exists = (
        select(UserPassword.owner_principal_id)
        .where(
            UserPassword.owner_principal_id == Principal.id,
            UserPassword.deleted_at.is_(None),
        )
        .exists()
    )
    return (
        Principal.kind == PrincipalType.USER,
        Principal.is_active.is_(True),
        Principal.deleted_at.is_(None),
        Principal.source == AuthProviderEnum.Local.value,
        func.trim(Principal.name) != "",
        credential_exists,
    )


@router.get("/initial-owner-directory", response_model=InitialOrganizationOwnersPublic)
async def list_initial_organization_owners(
    session: SessionDep,
    admin: AdminActorForOwnerReview,
    page: Annotated[int, Query(ge=1)] = 1,
    perPage: Annotated[int, Query(ge=1, le=100)] = 30,
    search: Annotated[Optional[str], Query(max_length=150)] = None,
):
    if session.info.get(OWNER_LIFECYCLE_REVIEW_KEY) is not True:
        raise NotFoundException(message="Initial Owner selection is not enabled")
    if (
        admin is None
        or admin.kind != PrincipalType.USER
        or not admin.is_admin
        or admin.id is None
    ):
        raise ForbiddenException(message="Platform admin permission required")

    filters = _eligible_initial_owners()
    if search and (needle := search.strip()):
        filters += (
            or_(
                Principal.name.icontains(needle, autoescape=True),
                Principal.display_name.icontains(needle, autoescape=True),
            ),
        )

    total = (await session.exec(select(func.count(Principal.id)).where(*filters))).one()
    rows = (
        await session.exec(
            select(Principal.id, Principal.name, Principal.display_name)
            .where(*filters)
            .order_by(func.lower(Principal.name), Principal.id)
            .offset((page - 1) * perPage)
            .limit(perPage)
        )
    ).all()
    return InitialOrganizationOwnersPublic(
        items=[
            InitialOrganizationOwnerPublic(id=id_, username=name, full_name=display)
            for id_, name, display in rows
        ],
        pagination=Pagination(
            page=page, perPage=perPage, total=total, totalPage=ceil(total / perPage)
        ),
    )


@router.get("/{id}", response_model=OrganizationPublic)
async def get_organization(session: SessionDep, id: int):
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")
    return _to_public(org)


@router.post("", response_model=OrganizationPublic)
async def create_organization(
    session: SessionDep,
    org_in: OrganizationCreate,
    admin: AdminActorForOwnerReview = None,
):
    guarded = await prepare_platform_identity_write(session, admin)
    if not guarded and org_in.initial_owner_user_id is not None:
        raise InvalidException(message="Initial Owner is not available")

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

    to_create = Principal(
        kind=PrincipalType.ORG,
        name=org_in.name,
        display_name=org_in.display_name,
        description=org_in.description,
    )
    if guarded:
        return await _create_owned_organization(
            session, to_create, org_in.initial_owner_user_id
        )
    try:
        created = await Principal.create(session, to_create)
        return _to_public(created)
    except Exception as e:
        raise InternalServerErrorException(
            message=f"Failed to create organization: {e}"
        )


async def _create_owned_organization(
    session: AsyncSession,
    organization: Principal,
    owner_id: int | None,
) -> OrganizationPublic:
    if owner_id is None:
        raise InvalidException(message="Select an initial active local Owner")

    # Project the recovery credential's presence, never its hash. A provisioned
    # SSO row alone does not prove the provider will let its owner sign in.
    owner = (
        await session.exec(
            select(Principal.id).where(
                Principal.id == owner_id, *_eligible_initial_owners()
            )
        )
    ).first()
    if owner is None:
        raise InvalidException(message="Select an initial active local Owner")

    try:
        created = await Principal.create(session, organization, auto_commit=False)
        session.add(
            PrincipalMembership(
                parent_principal_id=created.id,
                member_principal_id=owner,
                role=OrgRole.OWNER,
            )
        )
        await session.flush()
        response = _to_public(created)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise AlreadyExistsException(
                message="Organization or initial membership already exists"
            ) from exc
        raise InternalServerErrorException(
            message="Could not create organization and initial Owner"
        ) from exc
    except SQLAlchemyError as exc:
        await session.rollback()
        raise InternalServerErrorException(
            message="Could not create organization and initial Owner"
        ) from exc
    return response


@router.put("/{id}", response_model=OrganizationPublic)
async def update_organization(
    session: SessionDep,
    id: int,
    org_in: OrganizationUpdate,
    admin: AdminActorForOwnerReview = None,
):
    await prepare_platform_identity_write(session, admin)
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
    return _to_public(org)


@router.delete("/{id}")
async def delete_organization(
    session: SessionDep, id: int, admin: AdminActorForOwnerReview = None
):
    guarded = await prepare_platform_identity_write(session, admin)
    org = await Principal.one_by_id(session, id)
    if not org or org.deleted_at is not None or org.kind != PrincipalType.ORG:
        raise NotFoundException(message="Organization not found")
    if org.id == platform_principal_id():
        raise ConflictException(
            message="The built-in platform organization cannot be deleted"
        )

    if guarded:
        # Tenant resource writers do not all share the identity writer gate.
        raise ConflictException(message="Organization deletion is not enabled")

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
        await org.delete(session)
    except Exception as e:
        raise InternalServerErrorException(
            message=f"Failed to delete organization: {e}"
        )


async def _has_resources(session, owner_principal_id: int) -> list[str]:
    """Return resource types that still belong to this principal.

    Cover every tenant-scoped resource (anything carrying an
    ``owner_principal_id``) so an admin who deletes an Org can't
    silently orphan or destroy clusters, worker pools, cloud
    credentials, user groups, benchmarks, or backend overrides. The
    check matches the spirit of FK CASCADE — but surfaces the
    conflict so the operator can decide what to do.
    """
    from gpustack.schemas.api_keys import ApiKey
    from gpustack.schemas.benchmark import Benchmark
    from gpustack.schemas.clusters import Cluster, CloudCredential, WorkerPool
    from gpustack.schemas.inference_backend import InferenceBackend
    from gpustack.schemas.model_routes import ModelRoute
    from gpustack.schemas.models import Model, ModelInstance

    blockers: list[str] = []
    for resource_cls, label in (
        (ApiKey, "api_keys"),
        (Model, "models"),
        (ModelInstance, "model_instances"),
        (ModelRoute, "model_routes"),
        (Cluster, "clusters"),
        (WorkerPool, "worker_pools"),
        (CloudCredential, "cloud_credentials"),
        (Benchmark, "benchmarks"),
        (InferenceBackend, "inference_backends"),
    ):
        stmt = (
            select(resource_cls.id)
            .where(
                resource_cls.owner_principal_id == owner_principal_id,
                resource_cls.deleted_at.is_(None),
            )
            .limit(1)
        )
        if (await session.exec(stmt)).first() is not None:
            blockers.append(label)

    # Group memberships into this Org — Group-principals are peer-level
    # now, but if any are still joined to this Org via an active
    # ``principal_memberships`` row, surface that to the operator before
    # the Org is deleted. The grant rows themselves CASCADE on Org
    # delete, but the Groups don't, so block to make the operator
    # explicit.
    from gpustack.schemas.principals import PrincipalMembership

    group_member_stmt = (
        select(PrincipalMembership.id)
        .join(Principal, Principal.id == PrincipalMembership.member_principal_id)
        .where(
            PrincipalMembership.parent_principal_id == owner_principal_id,
            PrincipalMembership.deleted_at.is_(None),
            Principal.kind == PrincipalType.GROUP,
            Principal.deleted_at.is_(None),
        )
        .limit(1)
    )
    if (await session.exec(group_member_stmt)).first() is not None:
        blockers.append("user_groups")

    return blockers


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
