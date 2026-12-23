import type {
  ArchiveResult,
  Asset,
  AssetCreated,
  AssetDetail,
  AssetList,
  AssetQuery,
  AssetReferences,
  BlogPostDetail,
  BlogPostList,
  BlogPreview,
  BlogPublishResult,
  BlogRebuildResult,
  BlogStatus,
  FirmwareReport,
  HealthStatus,
  Job,
  JobArtifact,
  JobDetail,
  JobEvent,
  JobList,
  KbAssetRef,
  KbNote,
  KbNoteList,
  KbPreview,
  KbPublishResult,
  TagCount,
  Tool,
  User,
  WorkItemDetail,
  WorkItemList,
  WorkLink,
  WorkLinkList,
  WorkLog,
  WorkLogList,
  WorkProject,
  WorkProjectList,
  WorkSummary,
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

type QueryValue = string | number | boolean | undefined | null;

function qs(params: Record<string, QueryValue> = {}): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") {
      continue;
    }
    search.set(key, String(value));
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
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
    return request<JobList>(`/jobs${qs({ status, limit, offset })}`);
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

  archiveJob(jobId: string, artifactIds?: string[], tags?: string[]): Promise<ArchiveResult> {
    const payload: Record<string, unknown> = {};
    if (artifactIds?.length) {
      payload.artifact_ids = artifactIds;
    }
    if (tags?.length) {
      payload.tags = tags;
    }
    return request<ArchiveResult>(`/jobs/${jobId}/archive`, jsonInit("POST", payload));
  },

  async artifactJson<T = FirmwareReport>(url: string): Promise<T> {
    const response = await fetch(url, { credentials: "include", cache: "no-store" });
    if (!response.ok) {
      throw new ApiError(
        response.status,
        "artifact_fetch_failed",
        response.status >= 500 ? "产物暂不可用，请稍后重试" : `无法读取产物（HTTP ${response.status}）`,
      );
    }
    return (await response.json()) as T;
  },

  listAssets(query: AssetQuery = {}): Promise<AssetList> {
    const params = qs({
      q: query.q,
      tag: query.tag,
      kind: query.kind,
      source_type: query.sourceType,
      source_job_id: query.sourceJobId,
      limit: query.limit ?? 50,
      offset: query.offset ?? 0,
    });
    return request<AssetList>(`/assets${params}`);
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

  assetReferences(assetId: string): Promise<AssetReferences> {
    return request<AssetReferences>(`/assets/${assetId}/references`);
  },

  listTags(scope: "asset" | "note" | "blog" | "all" = "asset"): Promise<TagCount[]> {
    return request<TagCount[]>(`/tags${qs({ scope })}`);
  },

  // -------------------------------------------------------------------------
  // P2 工作中心
  // -------------------------------------------------------------------------
  workSummary(): Promise<WorkSummary> {
    return request<WorkSummary>("/work/summary");
  },

  listWorkProjects(params: {
    status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {}): Promise<WorkProjectList> {
    return request<WorkProjectList>(`/work/projects${qs(params)}`);
  },

  createWorkProject(payload: Record<string, unknown>): Promise<WorkProject> {
    return request<WorkProject>("/work/projects", jsonInit("POST", payload));
  },

  getWorkProject(projectId: string): Promise<WorkProject> {
    return request<WorkProject>(`/work/projects/${projectId}`);
  },

  updateWorkProject(projectId: string, payload: Record<string, unknown>): Promise<WorkProject> {
    return request<WorkProject>(`/work/projects/${projectId}`, jsonInit("PATCH", payload));
  },

  deleteWorkProject(projectId: string, force = false): Promise<void> {
    return request<void>(`/work/projects/${projectId}${qs({ force })}`, { method: "DELETE" });
  },

  listProjectItems(
    projectId: string,
    params: { status?: string; limit?: number; offset?: number } = {},
  ): Promise<WorkItemList> {
    return request<WorkItemList>(`/work/projects/${projectId}/items${qs(params)}`);
  },

  createWorkItem(projectId: string, payload: Record<string, unknown>): Promise<WorkItemDetail> {
    return request<WorkItemDetail>(
      `/work/projects/${projectId}/items`,
      jsonInit("POST", payload),
    );
  },

  listWorkItems(
    params: {
      project_id?: string;
      status?: string;
      due_before?: string;
      overdue?: boolean;
      q?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<WorkItemList> {
    return request<WorkItemList>(`/work/items${qs(params)}`);
  },

  getWorkItem(itemId: string): Promise<WorkItemDetail> {
    return request<WorkItemDetail>(`/work/items/${itemId}`);
  },

  updateWorkItem(itemId: string, payload: Record<string, unknown>): Promise<WorkItemDetail> {
    return request<WorkItemDetail>(`/work/items/${itemId}`, jsonInit("PATCH", payload));
  },

  deleteWorkItem(itemId: string): Promise<void> {
    return request<void>(`/work/items/${itemId}`, { method: "DELETE" });
  },

  listItemLinks(
    itemId: string,
    params: { target_type?: string; limit?: number; offset?: number } = {},
  ): Promise<WorkLinkList> {
    return request<WorkLinkList>(`/work/items/${itemId}/links${qs(params)}`);
  },

  createItemLink(itemId: string, payload: Record<string, unknown>): Promise<WorkLink> {
    return request<WorkLink>(`/work/items/${itemId}/links`, jsonInit("POST", payload));
  },

  listProjectLinks(
    projectId: string,
    params: {
      target_type?: string;
      include_item_links?: boolean;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<WorkLinkList> {
    return request<WorkLinkList>(`/work/projects/${projectId}/links${qs(params)}`);
  },

  createProjectLink(projectId: string, payload: Record<string, unknown>): Promise<WorkLink> {
    return request<WorkLink>(`/work/projects/${projectId}/links`, jsonInit("POST", payload));
  },

  deleteWorkLink(linkId: string): Promise<void> {
    return request<void>(`/work/links/${linkId}`, { method: "DELETE" });
  },

  listWorkLogs(
    params: {
      project_id?: string;
      item_id?: string;
      from?: string;
      to?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<WorkLogList> {
    return request<WorkLogList>(`/work/logs${qs(params)}`);
  },

  createWorkLog(payload: Record<string, unknown>): Promise<WorkLog> {
    return request<WorkLog>("/work/logs", jsonInit("POST", payload));
  },

  updateWorkLog(logId: string, payload: Record<string, unknown>): Promise<WorkLog> {
    return request<WorkLog>(`/work/logs/${logId}`, jsonInit("PATCH", payload));
  },

  deleteWorkLog(logId: string): Promise<void> {
    return request<void>(`/work/logs/${logId}`, { method: "DELETE" });
  },

  // -------------------------------------------------------------------------
  // P2 知识库
  // -------------------------------------------------------------------------
  listKbNotes(
    params: {
      q?: string;
      tag?: string;
      folder?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<KbNoteList> {
    return request<KbNoteList>(`/kb/notes${qs(params)}`);
  },

  createKbNote(payload: Record<string, unknown>): Promise<KbNote> {
    return request<KbNote>("/kb/notes", jsonInit("POST", payload));
  },

  getKbNote(noteId: string): Promise<KbNote> {
    return request<KbNote>(`/kb/notes/${noteId}`);
  },

  updateKbNote(noteId: string, payload: Record<string, unknown>): Promise<KbNote> {
    return request<KbNote>(`/kb/notes/${noteId}`, jsonInit("PATCH", payload));
  },

  deleteKbNote(noteId: string): Promise<void> {
    return request<void>(`/kb/notes/${noteId}`, { method: "DELETE" });
  },

  previewKbNote(bodyMd: string): Promise<KbPreview> {
    return request<KbPreview>("/kb/preview", jsonInit("POST", { body_md: bodyMd }));
  },

  publishNoteToBlog(
    noteId: string,
    payload: { slug?: string; title?: string; summary?: string } = {},
  ): Promise<KbPublishResult> {
    return request<KbPublishResult>(
      `/kb/notes/${noteId}/publish-to-blog`,
      jsonInit("POST", payload),
    );
  },

  listNoteAssets(
    noteId: string,
    params: { limit?: number; offset?: number } = {},
  ): Promise<{ items: KbAssetRef[]; total: number }> {
    return request<{ items: KbAssetRef[]; total: number }>(
      `/kb/notes/${noteId}/assets${qs(params)}`,
    );
  },

  addNoteAsset(noteId: string, assetId: string): Promise<KbAssetRef> {
    return request<KbAssetRef>(
      `/kb/notes/${noteId}/assets`,
      jsonInit("POST", { asset_id: assetId }),
    );
  },

  removeNoteAsset(noteId: string, assetId: string): Promise<void> {
    return request<void>(`/kb/notes/${noteId}/assets/${assetId}`, { method: "DELETE" });
  },

  // -------------------------------------------------------------------------
  // P2 博客
  // -------------------------------------------------------------------------
  blogStatus(): Promise<BlogStatus> {
    return request<BlogStatus>("/blog/status");
  },

  listBlogPosts(
    params: {
      status?: string;
      q?: string;
      tag?: string;
      limit?: number;
      offset?: number;
    } = {},
  ): Promise<BlogPostList> {
    return request<BlogPostList>(`/blog/posts${qs(params)}`);
  },

  createBlogPost(payload: Record<string, unknown>): Promise<BlogPostDetail> {
    return request<BlogPostDetail>("/blog/posts", jsonInit("POST", payload));
  },

  getBlogPost(postId: string): Promise<BlogPostDetail> {
    return request<BlogPostDetail>(`/blog/posts/${postId}`);
  },

  updateBlogPost(postId: string, payload: Record<string, unknown>): Promise<BlogPostDetail> {
    return request<BlogPostDetail>(`/blog/posts/${postId}`, jsonInit("PATCH", payload));
  },

  deleteBlogPost(postId: string): Promise<void> {
    return request<void>(`/blog/posts/${postId}`, { method: "DELETE" });
  },

  previewBlogPost(postId: string): Promise<BlogPreview> {
    return request<BlogPreview>(`/blog/posts/${postId}/preview`);
  },

  publishBlogPost(postId: string): Promise<BlogPublishResult> {
    return request<BlogPublishResult>(`/blog/posts/${postId}/publish`, { method: "POST" });
  },

  unpublishBlogPost(postId: string): Promise<BlogRebuildResult> {
    return request<BlogRebuildResult>(`/blog/posts/${postId}/unpublish`, { method: "POST" });
  },

  rebuildBlog(): Promise<BlogRebuildResult> {
    return request<BlogRebuildResult>("/blog/rebuild", { method: "POST" });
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
