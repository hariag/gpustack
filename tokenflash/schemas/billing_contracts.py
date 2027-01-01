"""Request and response contracts for time-of-use charges and subscriptions."""

from datetime import datetime
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tokenflash.schemas.billing import MeterTypeEnum, meter_scale
from tokenflash.schemas.tariff import Amount, Currency, Month, PeakWindow, Scale, Target

MACHINE = MeterTypeEnum.MACHINE_UPTIME.value
CARD = MeterTypeEnum.GPU_INSTANCE_SKU.value
REQUEST = MeterTypeEnum.MODEL_REQUEST.value
STORAGE = MeterTypeEnum.STORAGE_SKU.value
FIXED_FEE = "monthly_fee"


def family(meter: str) -> str:
    if meter in {MACHINE, CARD, REQUEST, STORAGE}:
        return meter
    return "volume"


def market(meter: str) -> str:
    if meter in {MACHINE, CARD}:
        return "compute"
    if meter == STORAGE:
        return "storage"
    return "model"


class ContractItem(BaseModel):
    """Included amounts use the same pricing unit as the overage rate."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    meter_type: MeterTypeEnum
    target_key: Target = "*"
    unit_scale: Scale = Decimal("1")
    unit_price: Amount
    included_units: Amount = Decimal("0")
    peak: Optional[PeakWindow] = None

    @model_validator(mode="after")
    def validate_allowance(self):
        if "unit_scale" not in self.model_fields_set:
            self.unit_scale = meter_scale(self.meter_type)
        raw = self.included_units * self.unit_scale
        if raw >= 10**12 or raw != raw.quantize(Decimal("0.00000001")):
            raise ValueError("Allowance exceeds the supported metering precision")
        return self


def check_schedule(items: list[ContractItem]):
    seen = set()
    families = {}
    for item in items:
        meter = item.meter_type.value
        key = (meter, item.target_key)
        if key in seen:
            raise ValueError("A price for this target and meter already exists")
        seen.add(key)
        group = (market(meter), item.target_key)
        if families.setdefault(group, family(meter)) != family(meter):
            raise ValueError("Only one charging mode is allowed per target")


class PlanCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    owner_principal_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=128)
    currency: Currency = "CNY"
    first_month: Month
    last_month: Optional[Month] = None
    monthly_fee: Amount
    items: list[ContractItem] = Field(min_length=1, max_length=64)
    enabled: bool = False

    @model_validator(mode="after")
    def validate_period(self):
        if self.last_month and self.last_month < self.first_month:
            raise ValueError("The last month precedes the first")
        if not any(it.included_units for it in self.items):
            raise ValueError("A subscription needs at least one included allowance")
        check_schedule(self.items)
        return self


class PlanPublic(PlanCreate):
    id: int
    current_month: Optional[str] = None
    used_units: list[Decimal] = Field(default_factory=list)


class PlanEnd(BaseModel):
    last_month: Month


class TrialEvent(BaseModel):
    """Synthetic inputs. This object cannot reference a real ledger or account."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["compute", "model", "storage"]
    target_key: Target = "*"
    at: datetime
    seconds: int = Field(default=0, ge=0, le=31 * 86400)
    cards: Amount = Decimal(0)
    mib: int = Field(default=0, ge=0, le=100_000_000)
    successful: bool = True
    requests: int = Field(default=1, ge=1, le=10**9)
    input_tokens: int = Field(default=0, ge=0, le=10**11)
    cached_tokens: int = Field(default=0, ge=0, le=10**11)
    output_tokens: int = Field(default=0, ge=0, le=10**11)
    images: int = Field(default=0, ge=0, le=10**8)
    video_seconds: Amount = Decimal(0)
    audio_seconds: Amount = Decimal(0)
    tts_characters: int = Field(default=0, ge=0, le=10**10)

    @model_validator(mode="after")
    def validate_facts(self):
        if self.at.tzinfo is None or not 2000 <= self.at.year <= 2099:
            raise ValueError("A timezone is required for a trial")
        if self.cached_tokens > self.input_tokens:
            raise ValueError("Cache hits cannot exceed the input")
        if self.kind != "model" and not self.seconds:
            raise ValueError("An instance or storage duration is required")
        if self.cards > 100000:
            raise ValueError("Invalid number of accelerators")
        return self


class TrialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    currency: Currency = "CNY"
    monthly_fee: Optional[Amount] = None
    items: list[ContractItem] = Field(min_length=1, max_length=64)
    events: list[TrialEvent] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def check_items(self):
        check_schedule(self.items)
        if self.monthly_fee is None and any(i.included_units for i in self.items):
            raise ValueError("Specify a monthly fee to apply included quotas")
        if sum(event.seconds for event in self.events) > 93 * 86400:
            raise ValueError("Split scenarios spanning more than 93 days")
        return self


class TrialLine(BaseModel):
    at: datetime
    target_key: str
    meter_type: str
    time_band: str
    unit_price: Decimal
    unit_scale: Decimal
    raw_quantity: Decimal
    included_quantity: Decimal
    billable_quantity: Decimal
    amount: Decimal


class TrialResult(BaseModel):
    currency: str
    lines: list[TrialLine]
    total_amount: Decimal
    unmatched: int
    excluded: int
