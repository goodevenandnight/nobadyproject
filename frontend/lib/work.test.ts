import { describe, expect, it } from "vitest";

import {
  ITEM_STATUS_LABELS,
  PROJECT_TYPE_LABELS,
  cycleLabel,
  dueLabel,
  progressColor,
  statusLabel,
} from "./work";

describe("work labels", () => {
  it("maps known statuses and falls back to raw value", () => {
    expect(ITEM_STATUS_LABELS.done).toBe("完成");
    expect(statusLabel(ITEM_STATUS_LABELS, "blocked")).toBe("阻塞");
    expect(statusLabel(ITEM_STATUS_LABELS, "unknown")).toBe("unknown");
    expect(PROJECT_TYPE_LABELS.firmware).toBe("固件");
  });

  it("renders overdue only from server flag", () => {
    expect(dueLabel(null, false)).toBe("-");
    expect(dueLabel("2026-12-25", false)).toBe("2026-12-25");
    expect(dueLabel("2026-12-25", true)).toBe("2026-12-25（逾期）");
  });

  it("formats project cycle", () => {
    expect(cycleLabel(null, null)).toBe("未设置周期");
    expect(cycleLabel("2026-12-01", null)).toBe("2026-12-01 ~ 未定");
    expect(cycleLabel("2026-12-01", "2027-01-15")).toBe("2026-12-01 ~ 2027-01-15");
  });

  it("picks progress colors by threshold", () => {
    expect(progressColor(0)).toBe("#faad14");
    expect(progressColor(60)).toBe("#1668dc");
    expect(progressColor(100)).toBe("#52c41a");
  });
});
