"""Persistent, hash-chained management audit log models and API DTOs."""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import JSON, BigInteger, Column, Integer, String, Text
from sqlmodel import Field as SQLField, SQLModel

from tokenflash.schemas.common import PaginatedList, UTCDateTime


def _audit_field_defs():
    """Not used directly; kept for documentation symmetry."""


class ManagementAuditLog(SQLModel, table=True):
    """FK-less audit record preserved independently of deleted users or resources."""

    __tablename__ = "management_audit_logs"

    id: Optional[int] = SQLField(
        default=None,
        sa_column=Column(
            BigInteger().with_variant(Integer(), "sqlite"),
            primary_key=True,
            autoincrement=True,
        ),
    )
    created_at: datetime = SQLField(sa_type=UTCDateTime, index=True)
    action: str = SQLField(sa_column=Column(String(128), nullable=False, index=True))
    category: str = SQLField(sa_column=Column(String(64), nullable=False, index=True))
    actor_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    actor_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    actor_kind: Optional[str] = SQLField(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    actor_ip: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )
    user_agent: Optional[str] = SQLField(
        default=None, sa_column=Column(Text(), nullable=True)
    )
    api_key_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    api_key_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    tenant_principal_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    tenant_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    resource_type: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )
    resource_id: Optional[str] = SQLField(
        default=None, sa_column=Column(String(128), nullable=True)
    )
    resource_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    http_method: str = SQLField(sa_column=Column(String(16), nullable=False))
    request_path: str = SQLField(sa_column=Column(String(512), nullable=False))
    request_id: Optional[str] = SQLField(
        default=None, sa_column=Column(String(128), nullable=True, index=True)
    )
    status_code: int = SQLField(sa_column=Column(Integer, nullable=False))
    result: str = SQLField(sa_column=Column(String(32), nullable=False, index=True))
    before_redacted: Optional[dict] = SQLField(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    after_redacted: Optional[dict] = SQLField(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    seal_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    prev_hash: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    entry_hash: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )


class ManagementAuditLogArchive(SQLModel, table=True):
    """Cold-storage archive table mirroring ``management_audit_logs``."""

    __tablename__ = "management_audit_logs_archive"

    id: int = SQLField(
        sa_column=Column(
            BigInteger().with_variant(Integer(), "sqlite"),
            primary_key=True,
            autoincrement=False,
        )
    )
    created_at: datetime = SQLField(sa_type=UTCDateTime, index=True)
    action: str = SQLField(sa_column=Column(String(128), nullable=False, index=True))
    category: str = SQLField(sa_column=Column(String(64), nullable=False, index=True))
    actor_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    actor_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    actor_kind: Optional[str] = SQLField(
        default=None, sa_column=Column(String(32), nullable=True)
    )
    actor_ip: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )
    user_agent: Optional[str] = SQLField(
        default=None, sa_column=Column(Text(), nullable=True)
    )
    api_key_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    api_key_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    tenant_principal_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True, index=True)
    )
    tenant_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    resource_type: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )
    resource_id: Optional[str] = SQLField(
        default=None, sa_column=Column(String(128), nullable=True)
    )
    resource_name: Optional[str] = SQLField(
        default=None, sa_column=Column(String(255), nullable=True)
    )
    http_method: str = SQLField(sa_column=Column(String(16), nullable=False))
    request_path: str = SQLField(sa_column=Column(String(512), nullable=False))
    request_id: Optional[str] = SQLField(
        default=None, sa_column=Column(String(128), nullable=True, index=True)
    )
    status_code: int = SQLField(sa_column=Column(Integer, nullable=False))
    result: str = SQLField(sa_column=Column(String(32), nullable=False, index=True))
    before_redacted: Optional[dict] = SQLField(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    after_redacted: Optional[dict] = SQLField(
        default=None, sa_column=Column(JSON, nullable=True)
    )
    seal_id: Optional[int] = SQLField(
        default=None, sa_column=Column(Integer, nullable=True)
    )
    prev_hash: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True)
    )
    entry_hash: Optional[str] = SQLField(
        default=None, sa_column=Column(String(64), nullable=True, index=True)
    )


class ManagementAuditLogPublic(BaseModel):
    id: int
    created_at: datetime
    action: str
    category: str
    actor_id: Optional[int] = None
    actor_name: Optional[str] = None
    actor_kind: Optional[str] = None
    actor_ip: Optional[str] = None
    user_agent: Optional[str] = None
    api_key_id: Optional[int] = None
    api_key_name: Optional[str] = None
    tenant_principal_id: Optional[int] = None
    tenant_name: Optional[str] = None
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None
    http_method: str
    request_path: str
    request_id: Optional[str] = None
    status_code: int
    result: str
    before_redacted: Optional[Any] = None
    after_redacted: Optional[Any] = None
    seal_id: Optional[int] = None
    prev_hash: Optional[str] = None
    entry_hash: Optional[str] = None


ManagementAuditLogsPublic = PaginatedList[ManagementAuditLogPublic]


class ManagementAuditMeta(BaseModel):
    categories: List[str] = Field(default_factory=list)
    actions: List[str] = Field(default_factory=list)
    results: List[str] = Field(default_factory=lambda: ["success", "denied", "error"])


class ManagementAuditVerifyResult(BaseModel):
    valid: bool
    checked: int
    unsealed: int
    first_broken_id: Optional[int] = None
