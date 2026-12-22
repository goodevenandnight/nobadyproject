"""API 出入参模型。"""

import uuid
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_serializer


def utc_iso(value: datetime | None) -> str | None:
    """sqlite 返回 naive 时间（UTC），统一补上时区再序列化。"""
    if value is None:
        return None
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(UTC).isoformat()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    username: str
    is_active: bool


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class ToolOut(BaseModel):
    name: str
    title: str
    description: str
    category: str
    schema_version: int
    image: str
    network: str
    resources: dict[str, Any]
    inputs: list[dict[str, Any]]
    params: dict[str, Any]
    outputs: list[dict[str, Any]]


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    tool_name: str
    module: str
    status: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_code: str | None
    error_message: str | None

    @field_serializer("created_at", "started_at", "finished_at", when_used="json")
    def _serialize_dt(self, value: datetime | None) -> str | None:
        return utc_iso(value)


class JobInputOut(BaseModel):
    filename: str
    role: str
    size: int
    sha256: str


class ArtifactOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: str
    size: int
    sha256: str
    mime: str
    download_url: str


class JobDetailOut(JobOut):
    params: dict[str, Any]
    inputs: list[JobInputOut]
    artifacts: list[ArtifactOut]


class JobListOut(BaseModel):
    items: list[JobOut]
    total: int


class JobCreatedOut(BaseModel):
    job_id: uuid.UUID
    status: str


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ts: datetime
    level: str
    message: str
    data: dict[str, Any] | None

    @field_serializer("ts", when_used="json")
    def _serialize_ts(self, value: datetime | None) -> str | None:
        return utc_iso(value)


class HealthOut(BaseModel):
    status: str
    version: str
    checks: dict[str, str]


class AssetOut(BaseModel):
    id: uuid.UUID
    title: str
    kind: str
    source_type: str
    filename: str
    mime: str
    size: int
    sha256: str | None
    description: str | None
    source_job_id: uuid.UUID | None
    source_artifact_id: uuid.UUID | None
    tags: list[str]
    download_url: str
    preview_url: str | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at", when_used="json")
    def _serialize_dt(self, value: datetime) -> str:
        return utc_iso(value) or ""


class AssetDetailOut(AssetOut):
    source_url: str | None
    meta: dict[str, str]


class AssetListOut(BaseModel):
    items: list[AssetOut]
    total: int


class AssetCreatedOut(BaseModel):
    asset: AssetOut
    deduplicated: bool


class ArchiveRequest(BaseModel):
    artifact_ids: list[uuid.UUID] | None = None
    title: str | None = Field(default=None, max_length=255)
    tags: list[str] | None = None


class ArchiveResultOut(BaseModel):
    assets: list[AssetOut]
    created: int
    deduplicated: int


class TagOut(BaseModel):
    name: str
    count: int


class TagsUpdateRequest(BaseModel):
    tags: list[str] = Field(default_factory=list)
