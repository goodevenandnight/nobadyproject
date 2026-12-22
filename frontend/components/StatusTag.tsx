"use client";

import { Tag } from "antd";

const STATUS_MAP: Record<string, { color: string; label: string }> = {
  queued: { color: "default", label: "排队中" },
  running: { color: "processing", label: "执行中" },
  succeeded: { color: "success", label: "成功" },
  failed: { color: "error", label: "失败" },
  canceled: { color: "warning", label: "已取消" },
  timeout: { color: "warning", label: "超时" },
};

export function StatusTag({ status }: { status: string }) {
  const meta = STATUS_MAP[status] ?? { color: "default", label: status };
  return <Tag color={meta.color}>{meta.label}</Tag>;
}
