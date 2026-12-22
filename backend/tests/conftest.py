"""测试环境：独立 sqlite 库 + 本地存储 + local 执行器（无需 Docker）。"""

import asyncio
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="nobady-test-"))
_PROJECT_ROOT = Path(__file__).resolve().parents[2]

os.environ["NOBADY_ENV"] = "test"
os.environ["NOBADY_DATABASE_URL"] = f"sqlite+aiosqlite:///{_TMP / 'test.db'}"
os.environ["NOBADY_STORAGE_BACKEND"] = "local"
os.environ["NOBADY_STORAGE_LOCAL_ROOT"] = str(_TMP / "blobs")
os.environ["NOBADY_JOB_ROOT"] = str(_TMP / "jobs")
os.environ["NOBADY_EXECUTOR"] = "local"
os.environ["NOBADY_ADMIN_USERNAME"] = "admin"
os.environ["NOBADY_ADMIN_PASSWORD"] = "test-password"
os.environ["NOBADY_SECRET_KEY"] = "test-secret"
os.environ["NOBADY_TOOLS_DIR"] = str(_PROJECT_ROOT / "ext")
os.environ["NOBADY_RUNNERS_DIR"] = str(_PROJECT_ROOT / "runners")
os.environ["NOBADY_TIMEZONE"] = "Asia/Shanghai"
os.environ["NOBADY_BLOG_DIST_DIR"] = str(_TMP / "blog-site")
os.environ["NOBADY_BLOG_BASE_URL"] = "https://blog.test"
os.environ["NOBADY_BLOG_SITE_TITLE"] = "测试博客"
os.environ["NOBADY_BLOG_ABOUT_MD"] = "这里是关于页。"
# 故意指向不存在的 Redis：验证缺失时降级为轮询仍可用
os.environ["NOBADY_REDIS_URL"] = "redis://127.0.0.1:6399/0"

import pytest  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402

from app.bootstrap import bootstrap  # noqa: E402
from app.db import dispose_engine, get_engine  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base  # noqa: E402

ADMIN = "admin"
PASSWORD = "test-password"


def _prepare_database() -> None:
    async def _inner() -> None:
        async with get_engine().begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        await bootstrap()
        await dispose_engine()

    asyncio.run(_inner())


_prepare_database()


@pytest.fixture
async def client() -> AsyncClient:
    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as http_client:
        yield http_client


@pytest.fixture
async def authed_client(client: AsyncClient) -> AsyncClient:
    response = await client.post(
        "/api/v1/auth/login", json={"username": ADMIN, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    return client
