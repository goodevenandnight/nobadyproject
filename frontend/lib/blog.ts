const SLUG_PATTERN = /^[a-z0-9](?:[a-z0-9-]{0,126}[a-z0-9])$/;

/**
 * 与后端 services/blog.slugify 对齐的本地预览：中文标题会得到空串，
 * 由后端回退为 note-<id8>，这里只用于表单提示。
 */
export function slugify(title: string): string {
  return title
    .normalize("NFKD")
    .replace(/[^\x00-\x7F]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 128)
    .replace(/-+$/g, "");
}

export function isValidSlug(slug: string): boolean {
  return SLUG_PATTERN.test(slug);
}

export function fallbackSlug(id: string): string {
  return `note-${id.replace(/-/g, "").slice(0, 8)}`;
}

export const BLOG_STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  published: "已发布",
};

export const BLOG_STATUS_COLORS: Record<string, string> = {
  draft: "default",
  published: "success",
};
