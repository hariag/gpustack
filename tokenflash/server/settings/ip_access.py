"""Global inbound IP access control settings group."""

from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from tokenflash.schemas.ip_access_rules import normalize_cidr
from tokenflash.server.settings import SettingSpec

IP_ACCESS_SETTING_KEY = "ip_access_control"


class IPAccessControlConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    default_action: Literal["allow", "deny"] = "allow"
    lockout_bypass_cidrs: List[str] = Field(default_factory=list, max_length=64)

    @field_validator("lockout_bypass_cidrs")
    @classmethod
    def check_cidrs(cls, values: List[str]) -> List[str]:
        return [normalize_cidr(item) for item in values]


def _invalidate_after_change() -> None:
    from tokenflash.security_ip import invalidate_ip_rules_cache

    invalidate_ip_rules_cache()


IP_ACCESS_CONTROL = SettingSpec(
    key=IP_ACCESS_SETTING_KEY,
    schema=IPAccessControlConfig,
    deployment_fields=(),
    from_config=lambda _cfg: IPAccessControlConfig().model_dump(),
    runtime_default=lambda _cfg: IPAccessControlConfig().model_dump(),
)
