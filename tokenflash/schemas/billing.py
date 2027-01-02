"""SQLModel schemas and DTOs for metering-backed billing and chargeback."""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, ClassVar, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field as PydanticField, model_validator
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    false as sa_false,
    true as sa_true,
)
from sqlmodel import Field, SQLModel

from tokenflash.mixins import BaseModelMixin
from tokenflash.schemas.common import JSON, PaginatedList, UTCDateTime
from tokenflash.schemas.billing_fx import BillingValuation
from tokenflash.schemas.tariff import Amount, Currency, PeakWindow, Scale, Target

CURRENCY_PRECISION = 20
CURRENCY_SCALE = 8


class MeterTypeEnum(str, Enum):
    MACHINE_UPTIME = "machine_uptime"
    MODEL_REQUEST = "model_request"
    TOKEN_PROMPT = "token_prompt"
    TOKEN_COMPLETION = "token_completion"
    TOKEN_CACHED_PROMPT = "token_cached_prompt"
    MEDIA_IMAGE = "media_image"
    MEDIA_VIDEO_SECOND = "media_video_second"
    MEDIA_AUDIO_SECOND = "media_audio_second"
    MEDIA_TTS_CHAR = "media_tts_char"
    GPU_INSTANCE_SKU = "gpu_instance_sku"
    STORAGE_SKU = "storage_sku"


def meter_scale(meter: MeterTypeEnum) -> Decimal:
    """Default unit for new prices. Persisted prices keep their original scale."""
    if meter in (MeterTypeEnum.MACHINE_UPTIME, MeterTypeEnum.GPU_INSTANCE_SKU):
        return Decimal(3600)
    if meter.value.startswith("token_"):
        return Decimal(1000000)
    if meter == MeterTypeEnum.STORAGE_SKU:
        return Decimal(1024 * 3600)
    return Decimal(1)


class InvoiceStatusEnum(str, Enum):
    DRAFT = "draft"
    ISSUED = "issued"


class PricingScopeEnum(str, Enum):
    PLATFORM = "platform"
    ORGANIZATION = "organization"


class CostCenter(SQLModel, BaseModelMixin, table=True):
    """Logical cost-center label for chargeback grouping within an organization."""

    __tablename__: ClassVar[str] = "cost_centers"
    __table_args__ = (
        UniqueConstraint("owner_principal_id", "code", name="uq_cost_centers_org_code"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    code: str = Field(sa_column=Column(String(64), nullable=False))
    name: str = Field(sa_column=Column(String(128), nullable=False))
    description: Optional[str] = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )

    model_config = ConfigDict(protected_namespaces=())


class CostCenterAssignmentScopeEnum(str, Enum):
    ORGANIZATION = "organization"
    USER = "user"
    API_KEY = "api_key"
    MODEL = "model"


class CostCenterAssignment(SQLModel, BaseModelMixin, table=True):
    """Map an organization, user, API key, or model to a billing cost center."""

    __tablename__: ClassVar[str] = "cost_center_assignments"
    __table_args__ = (
        UniqueConstraint(
            "owner_principal_id",
            "scope_type",
            "target_ref",
            name="uq_cost_center_assignments_scope",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    cost_center_id: int = Field(sa_column=Column(Integer, nullable=False, index=True))
    scope_type: str = Field(sa_column=Column(String(32), nullable=False))
    target_ref: str = Field(sa_column=Column(String(191), nullable=False))

    model_config = ConfigDict(protected_namespaces=())


class PricingRate(SQLModel, BaseModelMixin, table=True):
    """Versioned unit price rule for token, media, GPU instance, or storage meters."""

    __tablename__: ClassVar[str] = "pricing_rates"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    scope_type: str = Field(
        default=PricingScopeEnum.PLATFORM.value,
        sa_column=Column(
            String(24),
            nullable=False,
            server_default=PricingScopeEnum.PLATFORM.value,
        ),
    )
    # 0 for platform default, organization principal id for org overrides.
    scope_id: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    meter_type: str = Field(sa_column=Column(String(40), nullable=False, index=True))
    # "*" matches any model/SKU; otherwise exact model name or SKU / definition_snapshot.
    target_key: str = Field(
        default="*", sa_column=Column(String(191), nullable=False, server_default="*")
    )
    # Divisor applied to raw quantity before multiplying by unit_price
    # (e.g. 1_000_000 for per-1M tokens, 3600 for per-GPU-hour, 1 for per-image).
    unit_scale: Decimal = Field(
        default=Decimal("1"),
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False),
    )
    unit_price: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    currency: str = Field(
        default="CNY",
        sa_column=Column(String(8), nullable=False, server_default="CNY"),
    )
    effective_from: datetime = Field(sa_column=Column(UTCDateTime(), nullable=False))
    effective_to: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )
    peak: Optional[dict] = Field(default=None, sa_column=Column(JSON(), nullable=True))
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )
    created_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class BillingPlan(SQLModel, BaseModelMixin, table=True):
    """An organization's monthly fee and included units, snapshotted at enrolment."""

    __tablename__: ClassVar[str] = "billing_plans"
    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: int = Field(
        sa_column=Column(Integer, nullable=False, index=True)
    )
    name: str = Field(sa_column=Column(String(128), nullable=False))
    currency: str = Field(sa_column=Column(String(8), nullable=False))
    monthly_fee: Decimal = Field(sa_column=Column(Numeric(20, 8), nullable=False))
    first_month: str = Field(sa_column=Column(String(7), nullable=False))
    last_month: Optional[str] = Field(
        default=None, sa_column=Column(String(7), nullable=True)
    )
    items: List[dict] = Field(sa_column=Column(JSON(), nullable=False))
    enabled: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=sa_false()),
    )
    created_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )


class BillingLineItem(SQLModel, BaseModelMixin, table=True):
    """Idempotent rated charge derived from metered_usage or model_usages."""

    __tablename__: ClassVar[str] = "billing_line_items"
    __table_args__ = (
        UniqueConstraint(
            "source_table",
            "source_key",
            "meter_type",
            name="uq_billing_line_items_source",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    source_table: str = Field(sa_column=Column(String(32), nullable=False))
    source_key: str = Field(sa_column=Column(String(128), nullable=False))
    meter_type: str = Field(sa_column=Column(String(40), nullable=False, index=True))
    billing_date: date = Field(sa_column=Column(Date(), nullable=False, index=True))
    # Consumer organization / principal billed for the consumption.
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    user_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    api_key_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    cost_center_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    target_key: str = Field(sa_column=Column(String(191), nullable=False))
    resource_name: Optional[str] = Field(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    raw_quantity: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    unit_scale: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    unit_price: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    amount: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    currency: str = Field(
        default="CNY",
        sa_column=Column(String(8), nullable=False, server_default="CNY"),
    )
    rate_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    measured_at: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )
    plan_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    plan_item: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    time_band: str = Field(
        default="standard",
        sa_column=Column(String(16), nullable=False, server_default="standard"),
    )
    included_quantity: Decimal = Field(
        default=Decimal(0),
        sa_column=Column(Numeric(20, 8), nullable=False, server_default="0"),
    )
    invoice_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    fx_version: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    fx_snapshot: Optional[dict] = Field(
        default=None, sa_column=Column(JSON(), nullable=True)
    )
    frozen: bool = Field(
        default=False,
        sa_column=Column(Boolean, nullable=False, server_default=sa_false()),
    )

    model_config = ConfigDict(protected_namespaces=())


class BillingInvoice(SQLModel, BaseModelMixin, table=True):
    """Monthly billing statement snapshot for one organization."""

    __tablename__: ClassVar[str] = "billing_invoices"
    __table_args__ = (
        UniqueConstraint(
            "owner_principal_id",
            "billing_period",
            "currency",
            name="uq_billing_invoices_org_period_currency",
        ),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: int = Field(
        sa_column=Column(Integer, nullable=False, index=True)
    )
    billing_period: str = Field(sa_column=Column(String(7), nullable=False, index=True))
    status: str = Field(
        default=InvoiceStatusEnum.DRAFT.value,
        sa_column=Column(
            String(16), nullable=False, server_default=InvoiceStatusEnum.DRAFT.value
        ),
    )
    currency: str = Field(
        default="CNY",
        sa_column=Column(String(8), nullable=False, server_default="CNY"),
    )
    total_amount: Decimal = Field(
        default=Decimal("0"),
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False),
    )
    line_item_count: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    fx_snapshot: Optional[dict] = Field(
        default=None, sa_column=Column(JSON(), nullable=True)
    )
    breakdown: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON(), nullable=False)
    )
    issued_at: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class BillingBudget(SQLModel, BaseModelMixin, table=True):
    """Monthly spending budget and alert thresholds for an org or cost center."""

    __tablename__: ClassVar[str] = "billing_budgets"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: int = Field(
        sa_column=Column(Integer, nullable=False, index=True)
    )
    cost_center_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    name: str = Field(sa_column=Column(String(128), nullable=False))
    monthly_limit: Decimal = Field(
        sa_column=Column(Numeric(CURRENCY_PRECISION, CURRENCY_SCALE), nullable=False)
    )
    currency: str = Field(
        default="CNY",
        sa_column=Column(String(8), nullable=False, server_default="CNY"),
    )
    warn_threshold_pct: int = Field(
        default=80, sa_column=Column(Integer, nullable=False, server_default="80")
    )
    critical_threshold_pct: int = Field(
        default=95, sa_column=Column(Integer, nullable=False, server_default="95")
    )
    last_alert_pct: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )
    last_alert_period: Optional[str] = Field(
        default=None, sa_column=Column(String(7), nullable=True)
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )

    model_config = ConfigDict(protected_namespaces=())


class CostCenterCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    owner_principal_id: Optional[int] = None
    code: str = PydanticField(min_length=1, max_length=64)
    name: str = PydanticField(min_length=1, max_length=128)
    description: Optional[str] = PydanticField(default=None, max_length=255)
    enabled: bool = True


class CostCenterUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = PydanticField(default=None, min_length=1, max_length=128)
    description: Optional[str] = PydanticField(default=None, max_length=255)
    enabled: Optional[bool] = None


class CostCenterPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    code: str
    name: str
    description: Optional[str] = None
    enabled: bool


class PricingRateCreate(BaseModel):
    scope_type: PricingScopeEnum = PricingScopeEnum.PLATFORM
    scope_id: int = PydanticField(default=0, ge=0)
    meter_type: MeterTypeEnum
    target_key: Target = "*"
    unit_scale: Scale = Decimal("1")
    unit_price: Amount
    peak: Optional[PeakWindow] = None
    currency: Currency = "CNY"
    effective_from: datetime
    effective_to: Optional[datetime] = None
    enabled: bool = True

    @model_validator(mode="after")
    def _validate_effective_window(self):
        if "unit_scale" not in self.model_fields_set:
            self.unit_scale = meter_scale(self.meter_type)
        if self.scope_type == PricingScopeEnum.ORGANIZATION and not self.scope_id:
            raise ValueError("An organization is required for an organization price")
        if self.scope_type == PricingScopeEnum.PLATFORM and self.scope_id:
            raise ValueError("A platform price cannot specify an organization")
        self.target_key = self.target_key.strip()
        if not self.target_key:
            raise ValueError("Specify a model or instance SKU, or *")
        if self.effective_to and bool(self.effective_to.tzinfo) != bool(
            self.effective_from.tzinfo
        ):
            raise ValueError("Dates must have the same timezone convention")
        if self.effective_to is not None and self.effective_to <= self.effective_from:
            raise ValueError("effective_to must be after effective_from")
        return self


class PricingRateUpdate(BaseModel):
    unit_scale: Optional[Scale] = None
    unit_price: Optional[Amount] = None
    peak: Optional[PeakWindow] = None
    effective_to: Optional[datetime] = None
    enabled: Optional[bool] = None


class PricingRatePublic(BaseModel):
    peak: Optional[PeakWindow] = None
    id: int
    owner_principal_id: Optional[int] = None
    scope_type: str
    scope_id: int
    meter_type: str
    target_key: str
    unit_scale: Decimal
    unit_price: Decimal
    currency: str
    effective_from: datetime
    effective_to: Optional[datetime] = None
    enabled: bool


class BillingBudgetCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    owner_principal_id: Optional[int] = None
    cost_center_id: Optional[int] = None
    name: str = PydanticField(min_length=1, max_length=128)
    monthly_limit: Scale
    currency: Currency = "CNY"
    warn_threshold_pct: int = PydanticField(default=80, ge=1, le=100)
    critical_threshold_pct: int = PydanticField(default=95, ge=1, le=100)
    enabled: bool = True

    @model_validator(mode="after")
    def _validate_thresholds(self):
        if self.warn_threshold_pct > self.critical_threshold_pct:
            raise ValueError("warn_threshold_pct must be <= critical_threshold_pct")
        return self


class BillingBudgetUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: Optional[str] = PydanticField(default=None, min_length=1, max_length=128)
    monthly_limit: Optional[Scale] = None
    warn_threshold_pct: Optional[int] = PydanticField(default=None, ge=1, le=100)
    critical_threshold_pct: Optional[int] = PydanticField(default=None, ge=1, le=100)
    enabled: Optional[bool] = None

    @model_validator(mode="after")
    def _validate_thresholds(self):
        if (
            self.warn_threshold_pct is not None
            and self.critical_threshold_pct is not None
            and self.warn_threshold_pct > self.critical_threshold_pct
        ):
            raise ValueError("warn_threshold_pct must be <= critical_threshold_pct")
        return self


class BillingBudgetPublic(BaseModel):
    fx_snapshot: Optional[BillingValuation] = None
    id: int
    owner_principal_id: int
    cost_center_id: Optional[int] = None
    name: str
    monthly_limit: Decimal
    currency: str
    warn_threshold_pct: int
    critical_threshold_pct: int
    current_spend: Decimal = Decimal("0")
    utilization_pct: float = 0.0
    enabled: bool


class BillingLineItemPublic(BaseModel):
    fx_snapshot: Optional[BillingValuation] = None
    settled_at: Optional[datetime] = None
    id: int
    source_table: str
    source_key: str
    meter_type: str
    billing_date: date
    owner_principal_id: Optional[int] = None
    user_id: Optional[int] = None
    api_key_id: Optional[int] = None
    cost_center_id: Optional[int] = None
    target_key: str
    resource_name: Optional[str] = None
    raw_quantity: Decimal
    unit_scale: Decimal
    unit_price: Decimal
    amount: Decimal
    currency: str
    rate_id: Optional[int] = None
    plan_id: Optional[int] = None
    time_band: str = "standard"
    measured_at: Optional[datetime] = None
    included_quantity: Decimal = Decimal(0)
    invoice_id: Optional[int] = None
    frozen: bool


class BillingLineItemsPublic(PaginatedList[BillingLineItemPublic]):
    items: List[BillingLineItemPublic]


class BillingInvoicePublic(BaseModel):
    fx_snapshot: Optional[BillingValuation] = None
    id: int
    owner_principal_id: int
    billing_period: str
    status: str
    currency: str
    total_amount: Decimal
    line_item_count: int
    breakdown: Dict[str, Any]
    issued_at: Optional[datetime] = None


class BillingInvoicesPublic(PaginatedList[BillingInvoicePublic]):
    items: List[BillingInvoicePublic]


class CostCenterAssignmentCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    scope_type: CostCenterAssignmentScopeEnum
    target_ref: str = PydanticField(min_length=1, max_length=191)


class CostCenterAssignmentPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    cost_center_id: int
    scope_type: str
    target_ref: str


class BillingReportRow(BaseModel):
    fx_snapshot: Optional[BillingValuation] = None
    dimension_key: str
    currency: str
    amount: Decimal
    line_item_count: int


class BillingReportPublic(BaseModel):
    dimension: str
    start_date: date
    end_date: date
    items: List[BillingReportRow]


class BillingSummaryPublic(BaseModel):
    fx_snapshot: Optional[BillingValuation] = None
    fx_by_meter: dict[str, BillingValuation] = PydanticField(default_factory=dict)
    fx_by_currency: dict[str, BillingValuation] = PydanticField(default_factory=dict)
    start_date: date
    end_date: date
    currency: str
    total_amount: Decimal
    by_meter_type: Dict[str, str]
    by_currency: Dict[str, str] = PydanticField(default_factory=dict)
    line_item_count: int
