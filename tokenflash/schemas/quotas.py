"""SQLModel schemas and DTOs for hierarchical resource quotas."""

from datetime import datetime
from enum import Enum
from typing import ClassVar, List, Optional

from pydantic import BaseModel, ConfigDict, Field as PydanticField, model_validator
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Integer,
    String,
    UniqueConstraint,
    true as sa_true,
)
from sqlmodel import Field, SQLModel

from tokenflash.mixins import BaseModelMixin
from tokenflash.schemas.common import PaginatedList, UTCDateTime


class QuotaScopeEnum(str, Enum):
    ORGANIZATION = "organization"
    USER = "user"
    API_KEY = "api_key"
    MODEL_ROUTE = "model_route"


def policy_applies_to_owner(
    owner_id: Optional[int], org_id: Optional[int], scope_type: str
) -> bool:
    """A key identifies one unique owner even on legacy key-only request paths.

    User IDs can span organizations. A scoped user policy must never apply to
    personal traffic or to another workspace. Explicit scope always wins.
    """
    return (
        owner_id is None
        or owner_id == org_id
        or (org_id is None and scope_type == QuotaScopeEnum.API_KEY.value)
    )


class QuotaResourceEnum(str, Enum):
    TOKENS = "tokens"
    GPU_COUNT = "gpu_count"
    GPU_MEMORY_MIB = "gpu_memory_mib"
    GPU_INSTANCES = "gpu_instances"


class QuotaPeriodEnum(str, Enum):
    DAILY = "daily"
    MONTHLY = "monthly"
    TOTAL = "total"
    CONCURRENT = "concurrent"


class QuotaActionEnum(str, Enum):
    BLOCK = "block"
    ALERT_ONLY = "alert_only"


class QuotaReservationStatusEnum(str, Enum):
    RESERVED = "reserved"
    SETTLED = "settled"
    RELEASED = "released"
    EXPIRED = "expired"


class QuotaPolicy(SQLModel, BaseModelMixin, table=True):
    """Configured resource quota cap bound to one tenant/user/key/route scope."""

    __tablename__: ClassVar[str] = "quota_policies"
    __table_args__ = (
        UniqueConstraint(
            "scope_type",
            "scope_id",
            "resource_type",
            "period",
            "model_route_id",
            name="uq_quota_policies_target",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    # Owning organization principal ID (NULL for platform-wide defaults).
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    scope_type: str = Field(sa_column=Column(String(32), nullable=False))
    scope_id: int = Field(sa_column=Column(Integer, nullable=False))
    resource_type: str = Field(sa_column=Column(String(32), nullable=False))
    period: str = Field(sa_column=Column(String(16), nullable=False))
    # Optional per-route qualifier (0 means all routes; avoids NULL uniqueness issues).
    model_route_id: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    limit_value: int = Field(sa_column=Column(BigInteger, nullable=False))
    action: str = Field(
        default=QuotaActionEnum.BLOCK.value,
        sa_column=Column(
            String(16), nullable=False, server_default=QuotaActionEnum.BLOCK.value
        ),
    )
    warn_threshold_pct: int = Field(
        default=80, sa_column=Column(Integer, nullable=False, server_default="80")
    )
    critical_threshold_pct: int = Field(
        default=95, sa_column=Column(Integer, nullable=False, server_default="95")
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


class QuotaUsageCounter(SQLModel, BaseModelMixin, table=True):
    """Per-policy usage accumulator for one period key."""

    __tablename__: ClassVar[str] = "quota_usage_counters"
    __table_args__ = (
        UniqueConstraint(
            "policy_id",
            "period_key",
            name="uq_quota_usage_counters_policy_period",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    policy_id: int = Field(sa_column=Column(Integer, nullable=False, index=True))
    period_key: str = Field(sa_column=Column(String(32), nullable=False))
    used_value: int = Field(
        default=0, sa_column=Column(BigInteger, nullable=False, server_default="0")
    )
    reserved_value: int = Field(
        default=0, sa_column=Column(BigInteger, nullable=False, server_default="0")
    )
    last_alert_pct: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )

    model_config = ConfigDict(protected_namespaces=())


class QuotaReservation(SQLModel, BaseModelMixin, table=True):
    """In-flight quota hold reconciled by settle/release or leader expiry."""

    __tablename__: ClassVar[str] = "quota_reservations"
    __table_args__ = (
        UniqueConstraint(
            "policy_id",
            "attempt_id",
            name="uq_quota_reservations_policy_attempt",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    policy_id: int = Field(sa_column=Column(Integer, nullable=False, index=True))
    period_key: str = Field(sa_column=Column(String(32), nullable=False))
    attempt_id: str = Field(sa_column=Column(String(128), nullable=False))
    reserved_value: int = Field(sa_column=Column(BigInteger, nullable=False))
    actual_value: Optional[int] = Field(
        default=None, sa_column=Column(BigInteger, nullable=True)
    )
    status: str = Field(
        default=QuotaReservationStatusEnum.RESERVED.value,
        sa_column=Column(
            String(16),
            nullable=False,
            server_default=QuotaReservationStatusEnum.RESERVED.value,
        ),
    )
    expires_at: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True, index=True)
    )
    resource_ref: Optional[str] = Field(
        default=None, sa_column=Column(String(128), nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class QuotaPolicyCreate(BaseModel):
    scope_type: QuotaScopeEnum
    scope_id: int = PydanticField(ge=0)
    resource_type: QuotaResourceEnum
    period: QuotaPeriodEnum
    model_route_id: Optional[int] = PydanticField(default=None, ge=0)
    owner_principal_id: Optional[int] = None
    limit_value: int = PydanticField(ge=0)
    action: QuotaActionEnum = QuotaActionEnum.BLOCK
    warn_threshold_pct: int = PydanticField(default=80, ge=1, le=100)
    critical_threshold_pct: int = PydanticField(default=95, ge=1, le=100)
    enabled: bool = True
    description: Optional[str] = PydanticField(default=None, max_length=255)

    @model_validator(mode="after")
    def _validate_thresholds(self):
        if self.warn_threshold_pct > self.critical_threshold_pct:
            raise ValueError("warn_threshold_pct must be <= critical_threshold_pct")
        return self


class QuotaPolicyUpdate(BaseModel):
    limit_value: Optional[int] = PydanticField(default=None, ge=0)
    action: Optional[QuotaActionEnum] = None
    warn_threshold_pct: Optional[int] = PydanticField(default=None, ge=1, le=100)
    critical_threshold_pct: Optional[int] = PydanticField(default=None, ge=1, le=100)
    enabled: Optional[bool] = None
    description: Optional[str] = PydanticField(default=None, max_length=255)

    @model_validator(mode="after")
    def _validate_thresholds(self):
        if (
            self.warn_threshold_pct is not None
            and self.critical_threshold_pct is not None
            and self.warn_threshold_pct > self.critical_threshold_pct
        ):
            raise ValueError("warn_threshold_pct must be <= critical_threshold_pct")
        return self


class QuotaPolicyPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    scope_type: str
    scope_id: int
    resource_type: str
    period: str
    model_route_id: int = 0
    limit_value: int
    action: str
    warn_threshold_pct: int
    critical_threshold_pct: int
    enabled: bool
    description: Optional[str] = None
    created_by: Optional[int] = None
    used_value: int = 0
    reserved_value: int = 0
    remaining_value: int = 0
    utilization_pct: float = 0.0
    period_key: str = ""
    enforcement_mode: str = "exact"
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class QuotaPoliciesPublic(PaginatedList[QuotaPolicyPublic]):
    items: List[QuotaPolicyPublic]


class QuotaStatusItem(BaseModel):
    policy_id: int
    warn_threshold_pct: int = 80
    critical_threshold_pct: int = 95
    scope_type: str
    scope_id: int
    resource_type: str
    period: str
    model_route_id: int = 0
    period_key: str
    limit_value: int
    used_value: int
    reserved_value: int
    remaining_value: int
    utilization_pct: float
    action: str
    enforcement_mode: str
    max_overshoot_note: Optional[str] = None


class QuotaStatusResponse(BaseModel):
    items: List[QuotaStatusItem]
