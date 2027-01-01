"""Three-tier inbound IP access control rule schemas and CIDR validators."""

from enum import Enum
import ipaddress
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Boolean, Column, Integer, String
from sqlmodel import Field as SQLField, SQLModel

from tokenflash.mixins import BaseModelMixin


class IPRuleScopeEnum(str, Enum):
    PLATFORM = "platform"
    ORGANIZATION = "organization"
    MODEL_ROUTE = "model_route"
    API_KEY = "api_key"


class IPRuleTypeEnum(str, Enum):
    ALLOW = "allow"
    DENY = "deny"


def normalize_cidr(raw: str) -> str:
    """Parse and canonicalize an IPv4/IPv6 address or CIDR network string."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("CIDR must be a non-empty string")
    network = ipaddress.ip_network(raw.strip(), strict=False)
    return str(network)


class IPAccessRule(SQLModel, BaseModelMixin, table=True):
    """Inbound allow/deny CIDR rule scoped to platform, org, key, or model route."""

    __tablename__ = "ip_access_rules"

    id: Optional[int] = SQLField(default=None, primary_key=True)
    scope_type: str = SQLField(sa_column=Column(String(32), nullable=False, index=True))
    scope_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    owner_principal_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    rule_type: str = SQLField(sa_column=Column(String(16), nullable=False))
    cidr: str = SQLField(sa_column=Column(String(64), nullable=False))
    priority: int = SQLField(
        default=100, sa_column=Column(Integer, nullable=False, server_default="100")
    )
    description: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    enabled: bool = SQLField(
        default=True, sa_column=Column(Boolean, nullable=False, server_default="true")
    )
    created_by: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )


class IPAccessRuleCreate(BaseModel):
    scope_type: IPRuleScopeEnum
    scope_id: Optional[int] = None
    rule_type: IPRuleTypeEnum
    cidr: str = Field(min_length=1, max_length=64)
    priority: int = Field(default=100, ge=0, le=10000)
    description: Optional[str] = Field(default=None, max_length=255)
    enabled: bool = True

    @field_validator("cidr")
    @classmethod
    def check_cidr(cls, value: str) -> str:
        return normalize_cidr(value)


class IPAccessRuleUpdate(BaseModel):
    rule_type: Optional[IPRuleTypeEnum] = None
    cidr: Optional[str] = Field(default=None, max_length=64)
    priority: Optional[int] = Field(default=None, ge=0, le=10000)
    description: Optional[str] = Field(default=None, max_length=255)
    enabled: Optional[bool] = None

    @field_validator("cidr")
    @classmethod
    def check_cidr(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return normalize_cidr(value)


class IPAccessRulePublic(BaseModel):
    id: int
    scope_type: IPRuleScopeEnum
    scope_id: Optional[int] = None
    owner_principal_id: Optional[int] = None
    rule_type: IPRuleTypeEnum
    cidr: str
    priority: int
    description: Optional[str] = None
    enabled: bool
    created_by: Optional[int] = None


class IPAccessRulesList(BaseModel):
    items: List[IPAccessRulePublic] = Field(default_factory=list)


class IPAccessTestRequest(BaseModel):
    ip: str = Field(min_length=1, max_length=64)
    org_id: Optional[int] = None
    api_key_id: Optional[int] = None
    route_id: Optional[int] = None


class IPAccessTestResult(BaseModel):
    allowed: bool
    matched_rule_id: Optional[int] = None
    matched_scope: Optional[str] = None
    reason: str
