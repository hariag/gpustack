"""Contract terms shared by the price editor, non-writing quotes and settlement."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Stored amounts have 12 integer and 8 fractional places.
Amount = Annotated[Decimal, Field(ge=0, max_digits=20, decimal_places=8)]
Scale = Annotated[Decimal, Field(gt=0, max_digits=20, decimal_places=8)]
Month = Annotated[str, Field(pattern=r"^20\d{2}-(0[1-9]|1[0-2])$")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3,8}$")]
Target = Annotated[str, Field(min_length=1, max_length=191)]


class PeakWindow(BaseModel):
    """Hourly boundaries match the granularity of instance-uptime buckets.

    Monday = 1. For a cross-midnight window the weekday belongs to its start.
    The regular unit price applies outside the window.
    """

    model_config = ConfigDict(extra="forbid")
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=0, le=24)
    weekdays: list[Annotated[int, Field(ge=1, le=7)]] = Field(
        min_length=1, max_length=7
    )
    unit_price: Amount

    @model_validator(mode="after")
    def check_hours(self):
        if self.start_hour == self.end_hour:
            raise ValueError("Peak and off-peak hours must be distinct")
        if len(set(self.weekdays)) != len(self.weekdays):
            raise ValueError("Weekdays must not repeat")
        return self
