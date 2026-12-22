"""平台配置：全部通过 NOBADY_ 前缀的环境变量或 backend/.env 注入。"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="NOBADY_",
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "nobadyplatform"
    version: str = "0.2.0"
    env: Literal["dev", "test", "prod"] = "dev"
    api_prefix: str = "/api/v1"

    # 数据库：默认 sqlite 仅用于本地开发；compose 中注入 postgresql+asyncpg
    database_url: str = f"sqlite+aiosqlite:///{BACKEND_DIR / 'var' / 'nobady.db'}"
    redis_url: str = "redis://127.0.0.1:6379/0"

    # 鉴权
    secret_key: str = "dev-only-change-me"
    session_cookie: str = "nobady_session"
    session_ttl_seconds: int = 7 * 24 * 3600
    cookie_secure: bool = False
    admin_username: str = "admin"
    admin_password: str = ""
    login_max_attempts: int = 10
    login_window_seconds: int = 300

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:3000"])

    # 对象存储
    storage_backend: Literal["local", "s3"] = "local"
    storage_local_root: Path = BACKEND_DIR / "var" / "blobs"
    s3_endpoint_url: str = "http://127.0.0.1:9000"
    # 预签名 URL 使用的浏览器可见地址；留空表示不走预签名，由后端流式转发下载
    s3_public_endpoint_url: str = ""
    s3_bucket: str = "nobady"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_region: str = "us-east-1"
    s3_presign_seconds: int = 600

    # 工具与执行
    tools_dir: Path = PROJECT_ROOT / "ext"
    runners_dir: Path = PROJECT_ROOT / "runners"
    job_root: Path = BACKEND_DIR / "var" / "jobs"
    executor: Literal["docker", "local"] = "docker"
    docker_bin: str = "docker"
    keep_job_dirs: bool = False
    max_upload_bytes: int = 100 * 1024 * 1024
    max_artifact_bytes: int = 200 * 1024 * 1024
    max_artifact_count: int = 200
    max_preview_bytes: int = 20 * 1024 * 1024

    worker_poll_seconds: float = 1.0
    worker_id: str = ""
    platform_version: str = "0.1"

    # P2：工作中心 / 知识库 / 博客
    timezone: str = "Asia/Shanghai"
    blog_enabled: bool = True
    blog_dist_dir: Path = BACKEND_DIR / "var" / "blog-site"
    blog_base_url: str = ""
    blog_site_title: str = "Nobady Blog"
    blog_site_description: str = ""
    blog_author: str = ""
    blog_about_md: str = ""

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")


@lru_cache
def get_settings() -> Settings:
    return Settings()
