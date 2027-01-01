"""SQLModel schemas and DTOs for alert channels, rules, and events."""

from datetime import datetime
from enum import Enum
from typing import Any, ClassVar, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field as PydanticField
from sqlalchemy import Boolean, Column, Integer, String, Text, true as sa_true
from sqlmodel import Field, SQLModel

from tokenflash.mixins import BaseModelMixin
from tokenflash.schemas.common import JSON, PaginatedList, UTCDateTime


class AlertChannelTypeEnum(str, Enum):
    WEBHOOK = "webhook"
    SMTP = "smtp"
    SLACK = "slack"
    DINGTALK = "dingtalk"
    FEISHU = "feishu"
    WECOM = "wecom"


class AlertSeverityEnum(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class AlertEventStatusEnum(str, Enum):
    FIRING = "firing"
    RESOLVED = "resolved"
    ACKNOWLEDGED = "acknowledged"


class AlertRuleTypeEnum(str, Enum):
    QUOTA_THRESHOLD = "quota_threshold"
    BUDGET_THRESHOLD = "budget_threshold"
    RATE_LIMIT_SPIKE = "rate_limit_spike"
    WORKER_OFFLINE = "worker_offline"
    GPU_UNHEALTHY = "gpu_unhealthy"
    INSTANCE_CRASH_LOOP = "instance_crash_loop"
    HOST_THRESHOLD = "host_threshold"


class AlertChannel(SQLModel, BaseModelMixin, table=True):
    """Notification delivery target with encrypted secret material."""

    __tablename__: ClassVar[str] = "alert_channels"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    name: str = Field(sa_column=Column(String(128), nullable=False))
    channel_type: str = Field(sa_column=Column(String(32), nullable=False))
    config: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON(), nullable=False)
    )
    encrypted_secrets: Optional[str] = Field(
        default=None, sa_column=Column(Text(), nullable=True)
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )
    created_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class AlertRule(SQLModel, BaseModelMixin, table=True):
    """Alert trigger definition linked to one or more notification channels."""

    __tablename__: ClassVar[str] = "alert_rules"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    name: str = Field(sa_column=Column(String(128), nullable=False))
    rule_type: str = Field(sa_column=Column(String(48), nullable=False, index=True))
    severity: str = Field(
        default=AlertSeverityEnum.WARNING.value,
        sa_column=Column(
            String(16), nullable=False, server_default=AlertSeverityEnum.WARNING.value
        ),
    )
    condition: Dict[str, Any] = Field(
        default_factory=dict, sa_column=Column(JSON(), nullable=False)
    )
    channel_ids: List[int] = Field(
        default_factory=list, sa_column=Column(JSON(), nullable=False)
    )
    cooldown_minutes: int = Field(
        default=15, sa_column=Column(Integer, nullable=False, server_default="15")
    )
    enabled: bool = Field(
        default=True,
        sa_column=Column(Boolean, nullable=False, server_default=sa_true()),
    )
    created_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )

    model_config = ConfigDict(protected_namespaces=())


class AlertEvent(SQLModel, BaseModelMixin, table=True):
    """Fired alert instance supporting cooldown dedup, ack, and resolution."""

    __tablename__: ClassVar[str] = "alert_events"

    id: Optional[int] = Field(default=None, primary_key=True)
    owner_principal_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    rule_id: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    dedup_key: str = Field(sa_column=Column(String(255), nullable=False, index=True))
    rule_type: str = Field(sa_column=Column(String(48), nullable=False))
    severity: str = Field(sa_column=Column(String(16), nullable=False))
    title: str = Field(sa_column=Column(String(255), nullable=False))
    message: str = Field(sa_column=Column(Text(), nullable=False))
    payload: Optional[Dict[str, Any]] = Field(
        default=None, sa_column=Column(JSON(), nullable=True)
    )
    status: str = Field(
        default=AlertEventStatusEnum.FIRING.value,
        sa_column=Column(
            String(24),
            nullable=False,
            server_default=AlertEventStatusEnum.FIRING.value,
            index=True,
        ),
    )
    fired_at: datetime = Field(sa_column=Column(UTCDateTime(), nullable=False))
    resolved_at: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )
    acknowledged_at: Optional[datetime] = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )
    acknowledged_by: Optional[int] = Field(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    delivery_status: Optional[str] = Field(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    delivery_attempts: int = Field(
        default=0, sa_column=Column(Integer, nullable=False, server_default="0")
    )

    model_config = ConfigDict(protected_namespaces=())


class AlertChannelCreate(BaseModel):
    name: str = PydanticField(min_length=1, max_length=128)
    channel_type: AlertChannelTypeEnum
    owner_principal_id: Optional[int] = None
    config: Dict[str, Any] = PydanticField(default_factory=dict)
    secrets: Optional[Dict[str, str]] = None
    enabled: bool = True


class AlertChannelUpdate(BaseModel):
    name: Optional[str] = PydanticField(default=None, min_length=1, max_length=128)
    config: Optional[Dict[str, Any]] = None
    secrets: Optional[Dict[str, str]] = None
    enabled: Optional[bool] = None


class AlertChannelPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    name: str
    channel_type: str
    config: Dict[str, Any]
    has_secrets: bool = False
    enabled: bool
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AlertChannelsPublic(PaginatedList[AlertChannelPublic]):
    items: List[AlertChannelPublic]


class AlertRuleCreate(BaseModel):
    name: str = PydanticField(min_length=1, max_length=128)
    rule_type: AlertRuleTypeEnum
    owner_principal_id: Optional[int] = None
    severity: AlertSeverityEnum = AlertSeverityEnum.WARNING
    condition: Dict[str, Any] = PydanticField(default_factory=dict)
    channel_ids: List[int] = PydanticField(default_factory=list)
    cooldown_minutes: int = PydanticField(default=15, ge=0, le=10080)
    enabled: bool = True


class AlertRuleUpdate(BaseModel):
    name: Optional[str] = PydanticField(default=None, min_length=1, max_length=128)
    severity: Optional[AlertSeverityEnum] = None
    condition: Optional[Dict[str, Any]] = None
    channel_ids: Optional[List[int]] = None
    cooldown_minutes: Optional[int] = PydanticField(default=None, ge=0, le=10080)
    enabled: Optional[bool] = None


class AlertRulePublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    name: str
    rule_type: str
    severity: str
    condition: Dict[str, Any]
    channel_ids: List[int]
    cooldown_minutes: int
    enabled: bool
    created_by: Optional[int] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class AlertRulesPublic(PaginatedList[AlertRulePublic]):
    items: List[AlertRulePublic]


class AlertEventPublic(BaseModel):
    id: int
    owner_principal_id: Optional[int] = None
    rule_id: Optional[int] = None
    dedup_key: str
    rule_type: str
    severity: str
    title: str
    message: str
    payload: Optional[Dict[str, Any]] = None
    status: str
    fired_at: datetime
    resolved_at: Optional[datetime] = None
    acknowledged_at: Optional[datetime] = None
    acknowledged_by: Optional[int] = None
    delivery_status: Optional[str] = None
    delivery_attempts: int = 0


class AlertEventsPublic(PaginatedList[AlertEventPublic]):
    items: List[AlertEventPublic]
