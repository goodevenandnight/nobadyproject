"use client";

import { ModulePlaceholder } from "@/components/ModulePlaceholder";

export default function ExtensionsPage() {
  return (
    <ModulePlaceholder
      title="扩展中心"
      phase="P4"
      summary="后续所有能力的接入面：新工具 = 一个 tool.yaml + 一个容器镜像，不改平台核心代码。"
      planned={[
        "P0 已具备：manifest 加载器、schema 版本校验、ext_tools 注册表",
        "manifest 的启用/停用与版本兼容提示",
        "多输入（引用已有产物）、结构化报告输出等契约字段落地",
        "开放 API Token + 作用域、Webhook 回调、定时任务",
        "扫描/分析类能力（SBOM、模糊测试）作为适配器接入，不进入工作中心",
      ]}
    />
  );
}
