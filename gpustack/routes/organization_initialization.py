"""Explicit pilot for atomic organization initialization; no legacy fallback."""

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import exists, or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from gpustack.api.exceptions import (
    ConflictException,
    ForbiddenException,
    InternalServerErrorException,
    InvalidException,
    NotFoundException,
)
from gpustack.schemas.organizations import (
    OrganizationCreate,
    OrganizationPublic,
    validate_org_input,
)
from gpustack.schemas.principals import (
    AuthProviderEnum,
    OrgRole,
    Principal,
    PrincipalMembership,
    PrincipalType,
)
from gpustack.schemas.user_passwords import UserPassword
from gpustack.server.deps import PlatformAdminDep, SessionDep
from gpustack.server.organization_owner_lifecycle import lock_identity_topology
from gpustack.server.services import delete_accessible_model_cache

router = APIRouter(include_in_schema=False)
_OWNER_POLICY = "active-local-human-password-ready-v1"


class OwnerCandidate(BaseModel):
    id: int
    label: str


class OwnerCandidatePage(BaseModel):
    items: list[OwnerCandidate]
    after: int | None = None
    policy: str = _OWNER_POLICY


class AtomicOrganizationCreate(OrganizationCreate):
    model_config = ConfigDict(extra="forbid")
    initial_owner_id: Annotated[int, Field(strict=True, gt=0)]


class InitializedOrganization(BaseModel):
    organization: OrganizationPublic
    initial_owner: OwnerCandidate
    role: OrgRole = OrgRole.OWNER


def _owner_candidate(user):
    return OwnerCandidate(id=user.id, label=user.display_name or user.name)


def _eligible_user():
    return (
        Principal.kind == PrincipalType.USER,
        Principal.is_active.is_(True),
        Principal.deleted_at.is_(None),
        Principal.source == AuthProviderEnum.Local.value,
        exists(
            select(UserPassword.id).where(
                UserPassword.owner_principal_id == Principal.id,
                UserPassword.require_password_change.is_(False),
            )
        ),
    )


async def _require_fresh_admin(session, ctx):
    user = ctx.user
    if user is None or user.id is None or user.kind != PrincipalType.USER:
        raise ForbiddenException(message="Platform administrator permission required")
    stmt = select(Principal).where(
        Principal.id == user.id,
        Principal.kind == PrincipalType.USER,
        Principal.is_active.is_(True),
        Principal.deleted_at.is_(None),
        Principal.is_admin.is_(True),
    )
    if (await session.exec(stmt)).first() is None:
        raise ForbiddenException(message="Platform administrator permission required")


def _require_postgresql(session):
    if session.get_bind().dialect.name != "postgresql":
        raise NotFoundException(message="Organization initialization is not available")


@router.get("/candidates", response_model=OwnerCandidatePage)
async def list_initial_owners(
    session: SessionDep,
    ctx: PlatformAdminDep,
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    q: Annotated[str, Query(max_length=96)] = "",
):
    _require_postgresql(session)
    await _require_fresh_admin(session, ctx)
    stmt = select(Principal).where(Principal.id > after, *_eligible_user())
    if q := q.strip():
        stmt = stmt.where(
            or_(
                Principal.display_name.icontains(q, autoescape=True),
                Principal.name.icontains(q, autoescape=True),
            )
        )
    rows = (await session.exec(stmt.order_by(Principal.id).limit(limit + 1))).all()
    return OwnerCandidatePage(
        items=[_owner_candidate(user) for user in rows[:limit]],
        after=rows[limit - 1].id if len(rows) > limit else None,
    )


@router.post("", response_model=InitializedOrganization, status_code=201)
async def initialize_organization(
    session: SessionDep, ctx: PlatformAdminDep, body: AtomicOrganizationCreate
):
    _require_postgresql(session)
    try:
        validate_org_input(name=body.name, display_name=body.display_name)
    except ValueError as exc:
        raise InvalidException(message=str(exc)) from exc
    await lock_identity_topology(session)
    # This writer has no existing Org to lock: topology, then sorted user
    # rows. Route auth above is intentionally not the final authority.
    candidate_id = body.initial_owner_id
    stmt = (
        select(Principal.id)
        .where(Principal.id.in_({ctx.user.id, candidate_id}))
        .order_by(Principal.id)
        .with_for_update()
    )
    await session.exec(stmt)
    await _require_fresh_admin(session, ctx)
    candidate = (
        await session.exec(
            select(Principal).where(Principal.id == candidate_id, *_eligible_user())
        )
    ).first()
    if candidate is None:
        raise ConflictException(
            message="The selected initial Owner is no longer eligible"
        )
    principal = Principal(
        kind=PrincipalType.ORG,
        name=body.name,
        display_name=body.display_name,
        description=body.description,
    )
    try:
        org = await Principal.create(session, principal, auto_commit=False)
        await session.flush()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(
            PrincipalMembership(
                parent_principal_id=org.id,
                member_principal_id=candidate.id,
                role=OrgRole.OWNER,
                created_at=now,
                updated_at=now,
            )
        )
        await session.flush()
        result = InitializedOrganization(
            organization=OrganizationPublic.from_principal(org),
            initial_owner=_owner_candidate(candidate),
        )
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        cause = getattr(exc.orig, "__cause__", None)
        if getattr(cause, "constraint_name", None) == "uix_principals_org_name":
            raise ConflictException(
                message="Organization name is already in use"
            ) from exc
        raise InternalServerErrorException(
            message="Failed to create the organization and initial Owner"
        ) from None
    await delete_accessible_model_cache(candidate_id)
    return result
