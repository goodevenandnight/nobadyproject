import type {
  ArchiveResult,
  Asset,
  AssetCreated,
  AssetDetail,
  AssetList,
  AssetQuery,
  HealthStatus,
  Job,
  JobArtifact,
  JobDetail,
  JobEvent,
  JobList,
  TagCount,
  Tool,
  User,
} from "./types";

const API_BASE = "/api/v1";

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    cache: "no-store",
    ...init,
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let body: unknown = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      // 后端不可用时，反向代理可能返回 HTML/纯文本；不要把它当 JSON 解析错误抛给用户
      throw new ApiError(
        response.status,
        "invalid_response",
        response.status >= 500
          ? "服务暂不可用，请稍后重试"
          : `服务返回了非预期响应（HTTP ${response.status}）`,
      );
    }
  }

  if (!response.ok) {
    const error = (body as ErrorBody | null)?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ??
        (response.status >= 500
          ? "服务暂不可用，请稍后重试"
          : `请求失败（HTTP ${response.status}）`),
      error?.details ?? null,
    );
  }

  return body as T;
}

function jsonInit(method: string, payload: unknown): RequestInit {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

export const api = {
  health(): Promise<HealthStatus> {
    return request<HealthStatus>("/health/ready");
  },

  login(username: string, password: string): Promise<User> {
    return request<User>("/auth/login", jsonInit("POST", { username, password }));
  },

  logout(): Promise<void> {
    return request<void>("/auth/logout", { method: "POST" });
  },

  me(): Promise<User> {
    return request<User>("/auth/me");
  },

  listTools(): Promise<Tool[]> {
    return request<Tool[]>("/tools");
  },

  listJobs(status?: string, limit = 20, offset = 0): Promise<JobList> {
    const query = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (status) {
      query.set("status", status);
    }
    return request<JobList>(`/jobs?${query.toString()}`);
  },

  getJob(jobId: string): Promise<JobDetail> {
    return request<JobDetail>(`/jobs/${jobId}`);
  },

  jobEvents(jobId: string, cursor = 0): Promise<JobEvent[]> {
    return request<JobEvent[]>(`/jobs/${jobId}/events/history?cursor=${cursor}`);
  },

  async createJob(toolName: string, params: Record<string, unknown>, file: File): Promise<Job> {
    const form = new FormData();
    form.append("tool_name", toolName);
    form.append("params", JSON.stringify(params));
    form.append("file", file);
    const created = await request<{ job_id: string; status: string }>("/jobs", {
      method: "POST",
      body: form,
    });
    return request<Job>(`/jobs/${created.job_id}`);
  },

  cancelJob(jobId: string): Promise<Job> {
    return request<Job>(`/jobs/${jobId}/cancel`, { method: "POST" });
  },

  jobArtifacts(jobId: string): Promise<JobArtifact[]> {
    return request<JobArtifact[]>(`/jobs/${jobId}/artifacts`);
  },

  archiveJob(
    jobId: string,
    artifactIds?: string[],
    tags?: string[],
  ): Promise<ArchiveResult> {
    const payload: Record<string, unknown> = {};
    if (artifactIds?.length) {
      payload.artifact_ids = artifactIds;
    }
    if (tags?.length) {
      payload.tags = tags;
    }
    return request<ArchiveResult>(`/jobs/${jobId}/archive`, jsonInit("POST", payload));
  },

  listAssets(query: AssetQuery = {}): Promise<AssetList> {
    const params = new URLSearchParams();
    if (query.q) {
      params.set("q", query.q);
    }
    if (query.tag) {
      params.set("tag", query.tag);
    }
    if (query.kind) {
      params.set("kind", query.kind);
    }
    if (query.sourceType) {
      params.set("source_type", query.sourceType);
    }
    if (query.sourceJobId) {
      params.set("source_job_id", query.sourceJobId);
    }
    params.set("limit", String(query.limit ?? 50));
    params.set("offset", String(query.offset ?? 0));
    return request<AssetList>(`/assets?${params.toString()}`);
  },

  getAsset(assetId: string): Promise<AssetDetail> {
    return request<AssetDetail>(`/assets/${assetId}`);
  },

  async uploadAsset(
    file: File,
    fields: { title?: string; description?: string; tags?: string[] } = {},
  ): Promise<AssetCreated> {
    const form = new FormData();
    form.append("file", file);
    if (fields.title) {
      form.append("title", fields.title);
    }
    if (fields.description) {
      form.append("description", fields.description);
    }
    if (fields.tags?.length) {
      form.append("tags", JSON.stringify(fields.tags));
    }
    return request<AssetCreated>("/assets", { method: "POST", body: form });
  },

  updateAssetTags(assetId: string, tags: string[]): Promise<Asset> {
    return request<Asset>(`/assets/${assetId}/tags`, jsonInit("PUT", { tags }));
  },

  listTags(): Promise<TagCount[]> {
    return request<TagCount[]>("/tags");
  },
};

export function describeError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "未知错误";
}
