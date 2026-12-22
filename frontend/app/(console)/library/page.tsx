"use client";

import { ModulePlaceholder } from "@/components/ModulePlaceholder";

export default function LibraryPage() {
  return (
    <ModulePlaceholder
      title="资料库"
      phase="P1"
      summary="文件与链接的归档地：上传、内容寻址去重、标签与集合、预览与检索。"
      planned={[
        "上传与 URL 收藏（URL 抓取走沙箱 runner，禁内网网段）",
        "按 sha256 去重，多条目引用同一 blob",
        "标签、集合、按来源/时间/类型筛选",
        "四类预览（图片/PDF/文本/代码），Office 预览走工具箱转 PDF",
        "私有默认 + 短期签名分享链接",
      ]}
    />
  );
}
