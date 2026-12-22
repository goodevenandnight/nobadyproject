"use client";

import { ModulePlaceholder } from "@/components/ModulePlaceholder";

export default function KnowledgePage() {
  return (
    <ModulePlaceholder
      title="知识库"
      phase="P2"
      summary="Markdown 笔记与双链：可复用知识的沉淀处，与资料库、工作项互相引用。"
      planned={[
        "Markdown 编辑与实时预览、目录树",
        "双向链接与反链查询",
        "Postgres tsvector 全文检索（中文分词扩展）",
        "Obsidian / Markdown 批量导入",
        "语义检索与 RAG 作为可插拔增值功能，默认关闭、不外发",
      ]}
    />
  );
}
