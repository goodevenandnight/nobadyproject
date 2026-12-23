import { describe, expect, it } from "vitest";

import {
  buildFirmwareTree,
  firmwareNodeSummary,
  firmwareTreeFileName,
} from "./firmware";
import type { FirmwareTreeNode } from "./types";

function node(
  path: string,
  parent: string | null,
  kind: string,
  size = 0,
): FirmwareTreeNode {
  return {
    path,
    parent,
    kind,
    size,
    format: kind === "directory" ? "directory" : "raw",
    description: "",
    status: "extracted",
    depth: path.split("/").length - 1,
    container: false,
    note: null,
  };
}

describe("firmware report helpers", () => {
  it("rebuilds a tree and keeps directories before files", () => {
    const roots = buildFirmwareTree([
      node("rootfs.d/etc/passwd", "rootfs.d/etc", "file", 30),
      node("rootfs.d", null, "directory"),
      node("rootfs.d/bin", "rootfs.d", "directory"),
      node("rootfs.d/bin/busybox", "rootfs.d/bin", "file", 64),
      node("rootfs.d/etc", "rootfs.d", "directory"),
    ]);

    expect(roots).toHaveLength(1);
    expect(roots[0].key).toBe("rootfs.d");
    expect(roots[0].children.map((item) => item.key)).toEqual([
      "rootfs.d/bin",
      "rootfs.d/etc",
    ]);
    expect(roots[0].children[0].children[0].key).toBe("rootfs.d/bin/busybox");
  });

  it("formats node summaries and file names", () => {
    expect(firmwareTreeFileName("rootfs.d/etc/passwd")).toBe("passwd");
    expect(firmwareNodeSummary(node("a.bin", null, "file", 2048))).toBe("raw · 2.0 KB");
    expect(firmwareNodeSummary(node("a.dir", null, "directory"))).toBe("directory");
  });
});
