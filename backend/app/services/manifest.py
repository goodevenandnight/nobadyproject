"""tool.yaml manifest 契约（L2 适配器）：加载、校验、参数填充、命令渲染。

P0 契约范围：单输入（file）+ 固定输出目录 /work/out。
多输入（artifact）、结构化报告、出网白名单等字段已预留但未实现，见 docs/api-contract-v1.md。
"""

import logging
import re
from pathlib import Path
from typing import Any, Literal

import jsonschema
import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
TEMPLATE_PATTERN = re.compile(r"\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}")


class ManifestError(ValueError):
    """manifest 本身不合法或与平台版本不兼容。"""


class ToolParamError(ValueError):
    """调用方传入的参数不满足 manifest 的 JSON Schema。"""

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.details = details


class InputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: Literal["file", "artifact"] = "file"
    accept: list[str] = Field(default_factory=list)
    max_size: int | None = None
    required: bool = True


class ResourceSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cpu: float = 1.0
    memory: str = "512Mi"
    timeout: int = 300
    pids: int = 128


class OutputSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    type: Literal["artifact"] = "artifact"
    kind: Literal["file", "directory", "json", "report-structured"] = "file"


class DevSpec(BaseModel):
    """本机无 Docker 时的等价命令（仅限可信输入）。"""

    model_config = ConfigDict(extra="forbid")

    entrypoint: list[str] | None = None
    note: str | None = None


class ToolManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    min_platform_version: str = "0.1"
    name: str
    title: str
    description: str = ""
    category: Literal["toolbox", "extension"] = "toolbox"
    image: str
    network: Literal["none", "egress-allowlist"] = "none"
    resources: ResourceSpec = Field(default_factory=ResourceSpec)
    inputs: list[InputSpec] = Field(default_factory=lambda: [InputSpec(name="src")])
    params: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})
    outputs: list[OutputSpec] = Field(default_factory=lambda: [OutputSpec(name="out")])
    entrypoint: list[str]
    dev: DevSpec = Field(default_factory=DevSpec)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        if not NAME_PATTERN.match(value):
            raise ValueError("name 需匹配 ^[a-z0-9][a-z0-9-]{1,63}$")
        return value

    @field_validator("entrypoint")
    @classmethod
    def _non_empty_entrypoint(cls, value: list[str]) -> list[str]:
        if not value or any(not str(part) for part in value):
            raise ValueError("entrypoint 不能为空")
        return [str(part) for part in value]

    @field_validator("schema_version")
    @classmethod
    def _supported_schema(cls, value: int) -> int:
        if value != 1:
            raise ValueError(f"暂不支持的 manifest schema_version: {value}")
        return value

    def validate_inputs(self) -> None:
        if len(self.inputs) != 1:
            raise ManifestError("P0 仅支持单输入 manifest（inputs 长度为 1）")
        if self.inputs[0].type != "file":
            raise ManifestError("P0 仅支持 inputs[].type = file")

    def max_input_bytes(self, fallback: int) -> int:
        declared = self.inputs[0].max_size if self.inputs else None
        return min(declared, fallback) if declared else fallback

    def accepts_mime(self, mime: str | None) -> bool:
        """按 inputs[0].accept 校验上传 MIME；支持 */* 与 type/* 通配。"""
        patterns = self.inputs[0].accept if self.inputs else []
        if not patterns:
            return True
        candidate = (mime or "application/octet-stream").split(";", 1)[0].strip().lower()
        for pattern in patterns:
            rule = pattern.strip().lower()
            if rule in {"*/*", candidate}:
                return True
            if rule.endswith("/*") and candidate.startswith(rule[:-1]):
                return True
        return False


def _version_tuple(value: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in value.split("."):
        digits = re.sub(r"\D", "", chunk)
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def load_manifests(tools_dir: Path, platform_version: str) -> dict[str, ToolManifest]:
    """扫描 ext/<name>/tool.yaml。单个 manifest 出错只记录日志，不阻断平台启动。"""
    manifests: dict[str, ToolManifest] = {}
    if not tools_dir.exists():
        logger.warning("工具目录不存在: %s", tools_dir)
        return manifests

    for path in sorted(tools_dir.glob("*/tool.yaml")):
        try:
            raw = yaml.safe_load(path.read_text("utf-8"))
            if not isinstance(raw, dict):
                raise ManifestError("根节点必须是对象")
            manifest = ToolManifest.model_validate(raw)
            manifest.validate_inputs()
            if _version_tuple(manifest.min_platform_version) > _version_tuple(platform_version):
                logger.warning(
                    "跳过 %s：要求平台 >= %s，当前 %s",
                    path,
                    manifest.min_platform_version,
                    platform_version,
                )
                continue
            if manifest.name in manifests:
                raise ManifestError(f"工具名重复: {manifest.name}")
            manifests[manifest.name] = manifest
        except (OSError, yaml.YAMLError, ManifestError, ValueError) as exc:
            logger.error("加载 manifest 失败 %s: %s", path, exc)
    return manifests


def apply_params(manifest: ToolManifest, raw: dict[str, Any] | None) -> dict[str, Any]:
    """按 JSON Schema 填默认值并校验。"""
    params = dict(raw or {})
    properties: dict[str, Any] = manifest.params.get("properties", {}) or {}
    for key, spec in properties.items():
        if key not in params and isinstance(spec, dict) and "default" in spec:
            params[key] = spec["default"]
    try:
        jsonschema.validate(instance=params, schema=manifest.params)
    except jsonschema.ValidationError as exc:
        raise ToolParamError("参数不满足工具 schema", details=exc.message) from exc
    return params


def render_command(
    template: list[str],
    *,
    params: dict[str, Any],
    extra: dict[str, str] | None = None,
) -> list[str]:
    extra = extra or {}

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key.startswith("params."):
            name = key.split(".", 1)[1]
            if name not in params:
                raise ManifestError(f"命令模板引用了未提供的参数: {name}")
            return str(params[name])
        if key in extra:
            return str(extra[key])
        raise ManifestError(f"命令模板引用了未知变量: {key}")

    return [TEMPLATE_PATTERN.sub(_replace, part) for part in template]
