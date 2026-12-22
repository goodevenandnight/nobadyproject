"""API 出入参模型。"""

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_serializer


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


# ---------------------------------------------------------------------------
# P2：工作中心
# ---------------------------------------------------------------------------
UTCDateTime = Annotated[datetime, PlainSerializer(utc_iso, return_type=str, when_used="json")]

ProjectType = Literal["firmware", "protocol", "tooling", "learning", "other"]
ProjectStatus = Literal["active", "completed", "archived"]
ItemStatus = Literal["todo", "doing", "blocked", "done"]
ItemPriority = Literal["low", "medium", "high"]
LinkTargetType = Literal["asset", "note", "job", "artifact"]


class WorkProjectCountsOut(BaseModel):
    items_total: int
    items_done: int
    items_doing: int
    items_blocked: int
    items_overdue: int
    links_total: int
    note_count: int
    log_count: int


class WorkProjectOut(BaseModel):
    id: uuid.UUID
    name: str
    type: str
    status: str
    goal: str | None
    description_md: str | None
    started_on: date | None
    due_on: date | None
    completed_at: UTCDateTime | None
    archived_at: UTCDateTime | None
    progress: int
    counts: WorkProjectCountsOut
    created_at: UTCDateTime
    updated_at: UTCDateTime


class WorkProjectListOut(BaseModel):
    items: list[WorkProjectOut]
    total: int


class WorkProjectCreate(BaseModel):
    name: str
    type: ProjectType = "other"
    goal: str | None = None
    description_md: str | None = None
    started_on: date | None = None
    due_on: date | None = None


class WorkProjectUpdate(BaseModel):
    name: str | None = None
    type: ProjectType | None = None
    goal: str | None = None
    description_md: str | None = None
    started_on: date | None = None
    due_on: date | None = None
    status: ProjectStatus | None = None


class WorkItemOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    project_name: str
    title: str
    status: str
    priority: str
    due_on: date | None
    overdue: bool
    closed_at: UTCDateTime | None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class WorkItemDetailOut(WorkItemOut):
    description_md: str | None
    link_count: int
    log_count: int


class WorkItemListOut(BaseModel):
    items: list[WorkItemOut]
    total: int


class WorkItemCreate(BaseModel):
    title: str
    description_md: str | None = None
    status: ItemStatus = "todo"
    priority: ItemPriority = "medium"
    due_on: date | None = None


class WorkItemUpdate(BaseModel):
    title: str | None = None
    description_md: str | None = None
    status: ItemStatus | None = None
    priority: ItemPriority | None = None
    due_on: date | None = None


class WorkLinkCreate(BaseModel):
    target_type: LinkTargetType
    target_id: uuid.UUID
    note: str | None = None


class WorkLinkOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    item_id: uuid.UUID | None
    target_type: str
    target_id: uuid.UUID
    target_title: str | None
    note: str | None
    resolved: bool
    created_at: UTCDateTime


class WorkLinkListOut(BaseModel):
    items: list[WorkLinkOut]
    total: int


class WorkLogCreate(BaseModel):
    project_id: uuid.UUID
    item_id: uuid.UUID | None = None
    log_date: date | None = None
    summary: str


class WorkLogUpdate(BaseModel):
    item_id: uuid.UUID | None = None
    log_date: date | None = None
    summary: str | None = None


class WorkLogOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID
    item_id: uuid.UUID | None
    log_date: date
    summary: str
    source: str
    created_at: UTCDateTime
    updated_at: UTCDateTime


class WorkLogListOut(BaseModel):
    items: list[WorkLogOut]
    total: int


class WorkSummaryOut(BaseModel):
    active_projects: int
    items_total: int
    items_done: int
    items_doing: int
    items_overdue: int
    links_total: int
    logs_this_week: int


# ---------------------------------------------------------------------------
# P2：知识库
# ---------------------------------------------------------------------------
class KbNoteLinkOut(BaseModel):
    title: str
    note_id: uuid.UUID | None
    resolved: bool


class KbBacklinkOut(BaseModel):
    id: uuid.UUID
    title: str


class KbAssetRefOut(BaseModel):
    asset_id: uuid.UUID
    title: str | None
    mime: str | None
    size: int | None
    preview_url: str | None
    download_url: str | None
    resolved: bool


class KbNoteOut(BaseModel):
    id: uuid.UUID
    title: str
    body_md: str
    excerpt: str
    html: str
    folder: str | None
    tags: list[str]
    links: list[KbNoteLinkOut]
    backlinks: list[KbBacklinkOut]
    asset_refs: list[KbAssetRefOut]
    created_at: UTCDateTime
    updated_at: UTCDateTime


class KbNoteListItemOut(BaseModel):
    id: uuid.UUID
    title: str
    excerpt: str
    folder: str | None
    tags: list[str]
    backlink_count: int
    created_at: UTCDateTime
    updated_at: UTCDateTime


class KbNoteListOut(BaseModel):
    items: list[KbNoteListItemOut]
    total: int


class KbNoteCreate(BaseModel):
    title: str
    body_md: str = ""
    folder: str | None = None
    tags: list[str] | None = None


class KbNoteUpdate(BaseModel):
    title: str | None = None
    body_md: str | None = None
    folder: str | None = None
    tags: list[str] | None = None


class KbPreviewRequest(BaseModel):
    body_md: str = ""


class KbPreviewOut(BaseModel):
    html: str
    links: list[KbNoteLinkOut]
    asset_refs: list[KbAssetRefOut]


class KbBacklinkListOut(BaseModel):
    items: list[KbBacklinkOut]
    total: int


class KbAssetListOut(BaseModel):
    items: list[KbAssetRefOut]
    total: int


class KbAssetAddRequest(BaseModel):
    asset_id: uuid.UUID


class KbPublishToBlogRequest(BaseModel):
    slug: str | None = None
    title: str | None = None
    summary: str | None = None


class KbPublishToBlogOut(BaseModel):
    post_id: uuid.UUID
    slug: str
    status: str
    created: bool


class AssetRefNoteOut(BaseModel):
    id: uuid.UUID
    title: str


class AssetRefWorkLinkOut(BaseModel):
    id: uuid.UUID
    project_id: uuid.UUID | None
    project_name: str | None
    item_id: uuid.UUID | None
    item_title: str | None
    note: str | None


class AssetReferencesOut(BaseModel):
    notes: list[AssetRefNoteOut]
    work_links: list[AssetRefWorkLinkOut]


# ---------------------------------------------------------------------------
# P2：博客
# ---------------------------------------------------------------------------
BlogStatus = Literal["draft", "published"]


class BlogTagOut(BaseModel):
    name: str
    href: str | None = None


class BlogWarningOut(BaseModel):
    code: str
    message: str


class BlogPostOut(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    summary: str | None
    status: str
    tags: list[str]
    published_at: UTCDateTime | None
    source_note_id: uuid.UUID | None
    public_url: str | None
    created_at: UTCDateTime
    updated_at: UTCDateTime


class BlogPostDetailOut(BlogPostOut):
    body_md: str


class BlogPostListOut(BaseModel):
    items: list[BlogPostOut]
    total: int


class BlogPostCreate(BaseModel):
    title: str
    slug: str | None = None
    summary: str | None = None
    body_md: str = ""
    tags: list[str] | None = None


class BlogPostUpdate(BaseModel):
    title: str | None = None
    slug: str | None = None
    summary: str | None = None
    body_md: str | None = None
    tags: list[str] | None = None
    # 仅用于识别「出现了 status 字段」并返回 400，状态只能走 publish/unpublish
    status: str | None = None


class BlogPreviewOut(BaseModel):
    html: str
    warnings: list[BlogWarningOut]
    word_count: int


class BlogRenderedOut(BaseModel):
    posts: int
    tags: int
    pages: int


class BlogPublishOut(BaseModel):
    post: BlogPostDetailOut
    rendered: BlogRenderedOut
    warnings: list[BlogWarningOut]


class BlogRebuildOut(BaseModel):
    rendered: BlogRenderedOut
    duration_ms: int


class BlogStatusOut(BaseModel):
    enabled: bool
    draft_posts: int
    published_posts: int
    last_built_at: UTCDateTime | None
    dist_dir: str
    base_url: str | None
