export const PROJECT_STATUS_LABELS: Record<string, string> = {
  active: "进行中",
  completed: "已完成",
  archived: "已归档",
};

export const PROJECT_STATUS_COLORS: Record<string, string> = {
  active: "processing",
  completed: "success",
  archived: "default",
};

export const ITEM_STATUS_LABELS: Record<string, string> = {
  todo: "待办",
  doing: "进行中",
  blocked: "阻塞",
  done: "完成",
};

export const ITEM_STATUS_COLORS: Record<string, string> = {
  todo: "default",
  doing: "processing",
  blocked: "warning",
  done: "success",
};

export const PRIORITY_LABELS: Record<string, string> = {
  low: "低",
  medium: "中",
  high: "高",
};

export const PROJECT_TYPE_LABELS: Record<string, string> = {
  firmware: "固件",
  protocol: "协议",
  tooling: "工具",
  learning: "学习",
  other: "其它",
};

export const ITEM_STATUS_OPTIONS = Object.entries(ITEM_STATUS_LABELS).map(([value, label]) => ({
  value,
  label,
}));

export function statusLabel(map: Record<string, string>, value: string): string {
  return map[value] ?? value;
}

export function progressColor(progress: number): string {
  if (progress >= 100) {
    return "#52c41a";
  }
  if (progress >= 50) {
    return "#1668dc";
  }
  return "#faad14";
}

/** 逾期由服务端计算（overdue 字段），这里只负责展示文案。 */
export function dueLabel(dueOn: string | null, overdue: boolean): string {
  if (!dueOn) {
    return "-";
  }
  return overdue ? `${dueOn}（逾期）` : dueOn;
}

export function cycleLabel(startedOn: string | null, dueOn: string | null): string {
  if (!startedOn && !dueOn) {
    return "未设置周期";
  }
  return `${startedOn ?? "未定"} ~ ${dueOn ?? "未定"}`;
}
