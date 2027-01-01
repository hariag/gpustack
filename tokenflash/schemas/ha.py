"""Control-plane HA lease, server replica heartbeat, and status response schemas."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field
from sqlalchemy import Boolean, Column, Integer, String
from sqlmodel import Field as SQLField, SQLModel

from tokenflash.schemas.common import UTCDateTime


class HALease(SQLModel, table=True):
    """Durable record of the active control-plane leader lease."""

    __tablename__ = "ha_leases"

    name: str = SQLField(sa_column=Column(String(64), primary_key=True))
    leader_id: str = SQLField(sa_column=Column(String(128), nullable=False))
    hostname: str = SQLField(sa_column=Column(String(255), nullable=False))
    advertise_url: Optional[str] = SQLField(
        default=None, sa_column=Column(String(512), nullable=True)
    )
    term: int = SQLField(default=1, sa_column=Column(Integer, nullable=False))
    acquired_at: datetime = SQLField(sa_type=UTCDateTime)
    expires_at: datetime = SQLField(sa_type=UTCDateTime)


class ServerReplica(SQLModel, table=True):
    """Heartbeat row for each TokenFlash server replica sharing the datastore."""

    __tablename__ = "server_replicas"

    instance_id: str = SQLField(sa_column=Column(String(128), primary_key=True))
    hostname: str = SQLField(sa_column=Column(String(255), nullable=False))
    role: str = SQLField(sa_column=Column(String(32), nullable=False))
    advertise_address: Optional[str] = SQLField(
        default=None, sa_column=Column(String(512), nullable=True)
    )
    version: str = SQLField(sa_column=Column(String(64), nullable=False))
    coordinator: str = SQLField(sa_column=Column(String(32), nullable=False))
    db_ready: bool = SQLField(default=True, sa_column=Column(Boolean, nullable=False))
    started_at: datetime = SQLField(sa_type=UTCDateTime)
    last_heartbeat_at: datetime = SQLField(sa_type=UTCDateTime)


class HALeasePublic(BaseModel):
    name: str
    leader_id: str
    hostname: str
    advertise_url: Optional[str] = None
    term: int
    acquired_at: datetime
    expires_at: datetime


class ServerReplicaPublic(BaseModel):
    instance_id: str
    hostname: str
    role: str
    advertise_address: Optional[str] = None
    version: str
    coordinator: str
    db_ready: bool
    started_at: datetime
    last_heartbeat_at: datetime
    status: str = "online"


class HAStatusPublic(BaseModel):
    mode: str
    coordinator: str
    is_distributed: bool
    instance_id: str
    role: str
    leader: Optional[HALeasePublic] = None
    replicas: List[ServerReplicaPublic] = Field(default_factory=list)
