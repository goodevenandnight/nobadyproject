"use client";

import { Empty } from "antd";

/**
 * 只注入服务端返回的 HTML（services/markdown.py 以 html=False + 协议白名单渲染）。
 * 前端不引入 Markdown 渲染依赖，保证预览与公开站一致（ADR-P2-9）。
 */
export function MarkdownPreview({ html, emptyText = "暂无内容" }: { html: string; emptyText?: string }) {
  if (!html.trim()) {
    return (
      <div className="markdown-body markdown-empty">
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={emptyText} />
      </div>
    );
  }
  return <div className="markdown-body" dangerouslySetInnerHTML={{ __html: html }} />;
}
