"use client";

import { Tag } from "antd";

import {
  ITEM_STATUS_COLORS,
  ITEM_STATUS_LABELS,
  PROJECT_STATUS_COLORS,
  PROJECT_STATUS_LABELS,
  PROJECT_TYPE_LABELS,
} from "@/lib/work";

export function WorkStatusTag({ status, kind = "item" }: { status: string; kind?: "item" | "project" }) {
  const colors = kind === "project" ? PROJECT_STATUS_COLORS : ITEM_STATUS_COLORS;
  const labels = kind === "project" ? PROJECT_STATUS_LABELS : ITEM_STATUS_LABELS;
  return <Tag color={colors[status] ?? "default"}>{labels[status] ?? status}</Tag>;
}

export function ProjectTypeTag({ type }: { type: string }) {
  return <Tag>{PROJECT_TYPE_LABELS[type] ?? type}</Tag>;
}
