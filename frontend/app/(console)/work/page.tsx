"use client";

import { ModulePlaceholder } from "@/components/ModulePlaceholder";

export default function WorkPage() {
  return (
    <ModulePlaceholder
      title="工作中心"
      phase="P2"
      summary="承载“我在做什么、做到哪了、产出了什么”：项目 → 工作项 → 工作日志 → 交付物引用。"
      planned={[
        "项目与工作项两级结构，状态流转 todo / doing / blocked / done",
        "列表与简易看板视图（不做甘特图与复杂拖拽）",
        "工作日志与周期回顾（按周/月汇总，不建额外汇总表）",
        "工作项引用资料库条目、知识库笔记、工具产物（只存引用不复制文件）",
      ]}
    />
  );
}
