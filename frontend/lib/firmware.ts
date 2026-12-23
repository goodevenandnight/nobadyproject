import { formatBytes } from "./format";
import type { FirmwareTreeNode } from "./types";

export interface FirmwareTreeItem {
  key: string;
  node: FirmwareTreeNode;
  children: FirmwareTreeItem[];
}

function sortItems(items: FirmwareTreeItem[]): void {
  items.sort((left, right) => {
    if (left.node.kind !== right.node.kind) {
      if (left.node.kind === "directory") {
        return -1;
      }
      if (right.node.kind === "directory") {
        return 1;
      }
    }
    return left.key.localeCompare(right.key);
  });
  for (const item of items) {
    sortItems(item.children);
  }
}

/** 把 report.tree 的扁平节点还原成 Ant Design Tree 可消费的层级结构。 */
export function buildFirmwareTree(nodes: FirmwareTreeNode[]): FirmwareTreeItem[] {
  const index = new Map<string, FirmwareTreeItem>();
  for (const node of nodes) {
    index.set(node.path, { key: node.path, node, children: [] });
  }

  const roots: FirmwareTreeItem[] = [];
  for (const node of nodes) {
    const item = index.get(node.path);
    if (!item) {
      continue;
    }
    const parent = node.parent ? index.get(node.parent) : undefined;
    if (parent) {
      parent.children.push(item);
    } else {
      roots.push(item);
    }
  }
  sortItems(roots);
  return roots;
}

export function firmwareTreeFileName(path: string): string {
  const parts = path.split("/").filter(Boolean);
  return parts.length > 0 ? parts[parts.length - 1] : path;
}

export function firmwareNodeSummary(node: FirmwareTreeNode): string {
  const pieces: string[] = [];
  if (node.format) {
    pieces.push(node.format);
  }
  if (node.size > 0) {
    pieces.push(formatBytes(node.size));
  }
  if (node.status !== "extracted" && node.status !== "detected") {
    pieces.push(node.status);
  }
  return pieces.join(" · ");
}
