import type {
  HealthStatus,
  Job,
  JobDetail,
  JobEvent,
  JobList,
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
  const body: unknown = text ? JSON.parse(text) : null;

  if (!response.ok) {
    const error = (body as ErrorBody | null)?.error;
    throw new ApiError(
      response.status,
      error?.code ?? "http_error",
      error?.message ?? `请求失败（HTTP ${response.status}）`,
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

  listJobs(status?: string, limit = 20): Promise<JobList> {
    const query = new URLSearchParams({ limit: String(limit) });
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
