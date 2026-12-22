"use client";

import { ModulePlaceholder } from "@/components/ModulePlaceholder";

export default function BlogPage() {
  return (
    <ModulePlaceholder
      title="博客入口"
      phase="P2"
      summary="对外公开的静态博客：独立子域、独立部署单元，与私用平台不共享进程、Cookie 与数据库。"
      planned={[
        "Astro 静态生成，内容源为仓库内 content/blog/*.md",
        "首页 / 文章 / 标签 / 归档 / RSS",
        "静态部署到对象存储或 CDN，Caddy 提供 TLS",
        "本页在 P2 改为跳转到博客域名，不在平台内渲染文章",
      ]}
    />
  );
}
