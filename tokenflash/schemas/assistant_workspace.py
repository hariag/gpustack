"""Typed, opt-in assistant preferences. No messages or free-form instructions."""

from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import JSON, Column, String
from sqlmodel import Field as SQLField, SQLModel

from tokenflash.schemas.assistant import InspectionKind
from tokenflash.schemas.common import UTCDateTime


class AssistantMemory(SQLModel, table=True):
    """Private user settings, including when an administrator is acting in an org."""

    __tablename__ = "assistant_memories"

    user_id: int = SQLField(
        primary_key=True, foreign_key="principals.id", ondelete="CASCADE"
    )
    space_id: int = SQLField(
        primary_key=True, foreign_key="principals.id", ondelete="CASCADE"
    )
    role: str = SQLField(sa_column=Column(String(32), primary_key=True))
    revision: str = SQLField(sa_column=Column(String(36), nullable=False))
    value: dict = SQLField(sa_column=Column(JSON, nullable=False), repr=False)
    expires_at: datetime = SQLField(sa_type=UTCDateTime, index=True)


class Workspace(BaseModel):
    scope: str
    user_id: int
    principal_id: Optional[int]
    space: Literal["platform", "organization", "personal"]
    role: Literal["admin", "owner", "member", "personal"]
    skills: List[InspectionKind]
    can_propose: bool


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    style: Literal["default", "brief", "steps"] = "default"
    language: Literal["auto", "zh", "ja", "ko", "en"] = "auto"
    favorites: List[InspectionKind] = Field(default_factory=list, max_length=3)
    paused: bool = False

    @field_validator("favorites")
    @classmethod
    def unique_favorites(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("Choose distinct skills")
        return value


class MemoryView(BaseModel):
    revision: Optional[UUID] = None
    preferences: Optional[Preferences] = None
    expires_at: Optional[datetime] = None


class SaveMemory(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: Optional[UUID] = None
    preferences: Preferences
    days: Optional[Literal[1, 7, 30]] = None

    @field_validator("days", mode="before")
    @classmethod
    def strict_days(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("Choose a retention period")
        return value


class RunInspection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: InspectionKind
    locale: str = Field(default="zh-CN", max_length=32)
    memory_revision: Optional[UUID] = None
    temporary: bool = Field(default=False, strict=True)
