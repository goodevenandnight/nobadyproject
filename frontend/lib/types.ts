export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "canceled" | "timeout";

export interface User {
  id: string;
  username: string;
  is_active: boolean;
}

export interface JsonSchemaProperty {
  type?: string;
  title?: string;
  description?: string;
  enum?: string[];
  default?: unknown;
  maximum?: number;
  minimum?: number;
  maxLength?: number;
}

export interface ToolParamSchema {
  type?: string;
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
}

export interface ToolInput {
  name: string;
  type: string;
  accept?: string[];
  max_size?: number | null;
}

export interface Tool {
  name: string;
  title: string;
  description: string;
  category: string;
  schema_version: number;
  image: string;
  network: string;
  resources: Record<string, string | number>;
  inputs: ToolInput[];
  params: ToolParamSchema;
  outputs: Array<{ name: string; type: string; kind: string }>;
}

export interface Job {
  id: string;
  tool_name: string;
  module: string;
  status: JobStatus;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_code: string | null;
  error_message: string | null;
}

export interface JobArtifact {
  id: string;
  name: string;
  kind: string;
  size: number;
  sha256: string;
  mime: string;
  download_url: string;
}

export interface JobDetail extends Job {
  params: Record<string, unknown>;
  inputs: Array<{ filename: string; role: string; size: number; sha256: string }>;
  artifacts: JobArtifact[];
}

export interface JobList {
  items: Job[];
  total: number;
}

export interface JobEvent {
  id: number;
  ts: string | null;
  level: string;
  message: string;
  data: Record<string, unknown> | null;
}

export interface HealthStatus {
  status: string;
  version: string;
  checks: Record<string, string>;
}

export interface Asset {
  id: string;
  title: string;
  kind: string;
  source_type: string;
  filename: string;
  mime: string;
  size: number;
  sha256: string | null;
  description: string | null;
  source_job_id: string | null;
  source_artifact_id: string | null;
  tags: string[];
  download_url: string;
  preview_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface AssetDetail extends Asset {
  source_url: string | null;
  meta: Record<string, string>;
}

export interface AssetList {
  items: Asset[];
  total: number;
}

export interface AssetCreated {
  asset: Asset;
  deduplicated: boolean;
}

export interface ArchiveResult {
  assets: Asset[];
  created: number;
  deduplicated: number;
}

export interface TagCount {
  name: string;
  count: number;
}

export interface AssetQuery {
  q?: string;
  tag?: string;
  kind?: string;
  sourceType?: string;
  sourceJobId?: string;
  limit?: number;
  offset?: number;
}

// ---------------------------------------------------------------------------
// P2：工作中心
// ---------------------------------------------------------------------------
export type WorkProjectStatus = "active" | "completed" | "archived";
export type WorkItemStatus = "todo" | "doing" | "blocked" | "done";
export type WorkPriority = "low" | "medium" | "high";
export type WorkLinkTargetType = "asset" | "note" | "job" | "artifact";

export interface WorkProjectCounts {
  items_total: number;
  items_done: number;
  items_doing: number;
  items_blocked: number;
  items_overdue: number;
  links_total: number;
  note_count: number;
  log_count: number;
}

export interface WorkProject {
  id: string;
  name: string;
  type: string;
  status: WorkProjectStatus;
  goal: string | null;
  description_md: string | null;
  started_on: string | null;
  due_on: string | null;
  completed_at: string | null;
  archived_at: string | null;
  progress: number;
  counts: WorkProjectCounts;
  created_at: string;
  updated_at: string;
}

export interface WorkProjectList {
  items: WorkProject[];
  total: number;
}

export interface WorkItem {
  id: string;
  project_id: string;
  project_name: string;
  title: string;
  status: WorkItemStatus;
  priority: WorkPriority;
  due_on: string | null;
  overdue: boolean;
  closed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkItemDetail extends WorkItem {
  description_md: string | null;
  link_count: number;
  log_count: number;
}

export interface WorkItemList {
  items: WorkItem[];
  total: number;
}

export interface WorkLink {
  id: string;
  project_id: string | null;
  item_id: string | null;
  target_type: WorkLinkTargetType;
  target_id: string;
  target_title: string | null;
  note: string | null;
  resolved: boolean;
  created_at: string;
}

export interface WorkLinkList {
  items: WorkLink[];
  total: number;
}

export interface WorkLog {
  id: string;
  project_id: string;
  item_id: string | null;
  log_date: string;
  summary: string;
  source: string;
  created_at: string;
  updated_at: string;
}

export interface WorkLogList {
  items: WorkLog[];
  total: number;
}

export interface WorkSummary {
  active_projects: number;
  items_total: number;
  items_done: number;
  items_doing: number;
  items_overdue: number;
  links_total: number;
  logs_this_week: number;
}

// ---------------------------------------------------------------------------
// P2：知识库
// ---------------------------------------------------------------------------
export interface KbNoteLink {
  title: string;
  note_id: string | null;
  resolved: boolean;
}

export interface KbBacklink {
  id: string;
  title: string;
}

export interface KbAssetRef {
  asset_id: string;
  title: string | null;
  mime: string | null;
  size: number | null;
  preview_url: string | null;
  download_url: string | null;
  resolved: boolean;
}

export interface KbNote {
  id: string;
  title: string;
  body_md: string;
  excerpt: string;
  html: string;
  folder: string | null;
  tags: string[];
  links: KbNoteLink[];
  backlinks: KbBacklink[];
  asset_refs: KbAssetRef[];
  created_at: string;
  updated_at: string;
}

export interface KbNoteListItem {
  id: string;
  title: string;
  excerpt: string;
  folder: string | null;
  tags: string[];
  backlink_count: number;
  created_at: string;
  updated_at: string;
}

export interface KbNoteList {
  items: KbNoteListItem[];
  total: number;
}

export interface KbPreview {
  html: string;
  links: KbNoteLink[];
  asset_refs: KbAssetRef[];
}

export interface KbPublishResult {
  post_id: string;
  slug: string;
  status: string;
  created: boolean;
}

// ---------------------------------------------------------------------------
// P2：博客
// ---------------------------------------------------------------------------
export type BlogPostStatus = "draft" | "published";

export interface BlogWarning {
  code: string;
  message: string;
}

export interface BlogPost {
  id: string;
  slug: string;
  title: string;
  summary: string | null;
  status: BlogPostStatus;
  tags: string[];
  published_at: string | null;
  source_note_id: string | null;
  public_url: string | null;
  created_at: string;
  updated_at: string;
}

export interface BlogPostDetail extends BlogPost {
  body_md: string;
}

export interface BlogPostList {
  items: BlogPost[];
  total: number;
}

export interface BlogPreview {
  html: string;
  warnings: BlogWarning[];
  word_count: number;
}

export interface BlogRendered {
  posts: number;
  tags: number;
  pages: number;
}

export interface BlogPublishResult {
  post: BlogPostDetail;
  rendered: BlogRendered;
  warnings: BlogWarning[];
}

export interface BlogRebuildResult {
  rendered: BlogRendered;
  duration_ms: number;
}

export interface BlogStatus {
  enabled: boolean;
  draft_posts: number;
  published_posts: number;
  last_built_at: string | null;
  dist_dir: string;
  base_url: string | null;
}

export interface AssetRefNote {
  id: string;
  title: string;
}

export interface AssetRefWorkLink {
  id: string;
  project_id: string | null;
  project_name: string | null;
  item_id: string | null;
  item_title: string | null;
  note: string | null;
}

export interface AssetReferences {
  notes: AssetRefNote[];
  work_links: AssetRefWorkLink[];
}

// ---------------------------------------------------------------------------
// P3：固件提取报告
// ---------------------------------------------------------------------------
export interface FirmwareTreeNode {
  path: string;
  parent: string | null;
  kind: "file" | "directory" | "partition" | string;
  size: number;
  format: string;
  description: string;
  status: string;
  depth: number;
  container: boolean;
  note: string | null;
}

export interface FirmwarePartition {
  index: number;
  scheme: string;
  offset: number;
  size: number;
  type: string;
  type_code: string;
  name: string | null;
  bootable: boolean;
  detected_format: string | null;
}

export interface FirmwareWarning {
  code: string;
  message: string;
  path: string | null;
}

export interface FirmwareOmittedFile {
  path: string;
  size: number;
  reason: string;
}

export interface FirmwareReportStats {
  nodes: number;
  files: number;
  directories: number;
  partitions: number;
  extracted_bytes: number;
  packaged_files: number;
  packaged_bytes: number;
  warnings: number;
  omitted: number;
}

export interface FirmwareReport {
  schema_version: number;
  tool: string;
  runner_version: string;
  status: string;
  input: {
    filename: string;
    size: number;
    sha256: string;
    format: string;
    description: string;
  };
  engine: {
    name: string;
    external_tools: Record<string, boolean>;
  };
  limits: {
    depth: number;
    max_files: number;
    max_bytes: number;
    package_bytes: number;
    include_partitions: boolean;
  };
  stats: FirmwareReportStats;
  partitions: FirmwarePartition[];
  tree: FirmwareTreeNode[];
  warnings: FirmwareWarning[];
  omitted: FirmwareOmittedFile[];
  duration_ms: number;
}
