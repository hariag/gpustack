"""SQLModel schemas and DTOs for inference rate limiting policies."""

from datetime import datetime
from typing import ClassVar, List, Optional

from pydantic import BaseModel, ConfigDict, Field as PydanticField
from sqlalchemy import (
    Boolean,
    Column,
    Integer,
    String,
    UniqueConstraint,
    true as sa_true,
)
from sqlmodel import Field, SQLModel

from tokenflash.mixins import BaseModelMixin
from tokenflash.schemas.common import PaginatedList
from tokenflash.schemas.quotas import QuotaScopeEnum


class RateLimitPolicy(SQLModel, BaseModelMixin, table=True):
    """Per-scope RPM, TPM, and concurrency limits for inference traffic."""

    __tablename__: ClassVar[str] = "rate_limit_policies"
    __table_args__ = (
        UniqueConstraint(
            "scope_type",
            "scope_id",
            "model_route_id",
            name="uq_rate_limit_policies_target",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    scope_type: str = Field(sa_column=Column(String(32), nullable=False))
    scope_id: int = Field(sa_column=Column(Integer, nullable=False))
    # 0 means applies across all model routes.
    model_route_id: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    rpm: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    tpm: Optional[int] = Field(default=None, sa_column=Column(Integer, nullable=True))
    max_concurrent_requests: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    window_seconds: int = Field(
        default=60, sa_column=Column(Integer, nullable=False, server_default="60")
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )
    description: Optional[str] = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    created_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class RateLimitPolicyCreate(BaseModel):
    scope_type: QuotaScopeEnum
    scope_id: int = PydanticField(ge=0)
    model_route_id: Optional[int] = PydanticField(default=None, ge=0)
    owner_principal_id: Optional[int] = None
    rpm: Optional[int] = PydanticField(default=None, ge=1)
    tpm: Optional[int] = PydanticField(default=None, ge=1)
    max_concurrent_requests: Optional[int] = PydanticField(default=None, ge=1)
    window_seconds: int = PydanticField(default=60, ge=1, le=86400)
    enabled: bool = True
    description: Optional[str] = PydanticField(default=None, max_length=255)


class RateLimitPolicyUpdate(BaseModel):
    rpm: Optional[int] = PydanticField(default=None, ge=1)
    tpm: Optional[int] = PydanticField(default=None, ge=1)
    max_concurrent_requests: Optional[int] = PydanticField(default=None, ge=1)
    window_seconds: Optional[int] = PydanticField(default=None, ge=1, le=86400)
    enabled: Optional[bool] = None
    description: Optional[str] = PydanticField(default=None, max_length=255)


class RateLimitPolicyPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    scope_type: str
    scope_id: int
    model_route_id: int = 0
    rpm: Optional[int] = None
    tpm: Optional[int] = None
    max_concurrent_requests: Optional[int] = None
    window_seconds: int = 60
    enabled: bool
    description: Optional[str] = None
    created_by: Optional[int] = None
    distributed: bool = False
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class RateLimitPoliciesPublic(PaginatedList[RateLimitPolicyPublic]):
    items: List[RateLimitPolicyPublic]
