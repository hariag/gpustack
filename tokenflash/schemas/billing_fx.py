"""Versioned, platform-wide display quotes in CNY per one currency unit."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, ClassVar, Optional

from pydantic import BaseModel, ConfigDict, Field as PydanticField, field_validator
from sqlalchemy import Column, Integer, String
from sqlmodel import Field, SQLModel

from tokenflash.schemas.common import JSON, UTCDateTime

CURRENCIES = ("CNY", "USD", "JPY", "KRW", "EUR")
ExchangeQuote = Annotated[
    Decimal,
    PydanticField(
        ge=Decimal("0.000001"),
        le=Decimal("1000000"),
        max_digits=19,
        decimal_places=12,
        allow_inf_nan=False,
    ),
]


class RateSheet(BaseModel):
    """One complete sheet. CNY is fixed at one and is never an editable quote."""

    model_config = ConfigDict(extra="forbid")
    USD: ExchangeQuote
    JPY: ExchangeQuote
    KRW: ExchangeQuote
    EUR: ExchangeQuote

    @field_validator("*", mode="before")
    @classmethod
    def reject_booleans(cls, value):
        if isinstance(value, bool):
            raise ValueError("An exchange rate must be a decimal value")
        return value

    def canonical(self) -> dict[str, str]:
        return {
            "CNY": "1",
            **{
                code: (
                    format(rate, "f").rstrip("0").rstrip(".")
                    if rate % 1
                    else str(int(rate))
                )
                for code, rate in self.model_dump().items()
            },
        }


class PublishExchangeRates(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_version: int = PydanticField(ge=1, strict=True)
    rates: RateSheet
    note: str = PydanticField(min_length=1, max_length=160)


class BillingExchangeRate(SQLModel, table=True):
    """Append-only. The revision number doubles as the publication CAS key."""

    __tablename__: ClassVar[str] = "billing_exchange_rates"

    id: int = Field(sa_column=Column(Integer, primary_key=True, autoincrement=False))
    effective_at: datetime = Field(sa_column=Column(UTCDateTime(), nullable=False))
    rates: dict[str, str] = Field(sa_column=Column(JSON(), nullable=False))
    published_by: Optional[int] = Field(default=None)
    note: str = Field(sa_column=Column(String(160), nullable=False))


class ExchangeRatesPublic(BaseModel):
    id: int
    effective_at: datetime
    rates: dict[str, str]


class ExchangeRateHistory(ExchangeRatesPublic):
    published_by: int | None = None
    note: str


class BillingValuation(BaseModel):
    """Decimal text only. Missing quotes are never silently substituted."""

    amounts: dict[str, str]
    unit_prices: dict[str, str] = PydanticField(default_factory=dict)
    versions: list[int]
    without_fx: int = 0
