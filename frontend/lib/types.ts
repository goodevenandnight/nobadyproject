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
