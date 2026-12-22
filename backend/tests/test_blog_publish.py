"""博客发布：私有引用拦截、双链转纯文本、状态补偿、幂等发布时间。"""

from pathlib import Path

from httpx import AsyncClient

from app.config import get_settings
from tests.p2_helpers import create_note, create_post


def _dist() -> Path:
    return Path(get_settings().blog_dist_dir)


async def test_publish_writes_site_and_public_url(authed_client: AsyncClient) -> None:
    post = await create_post(
        authed_client,
        title="发布演示",
        body_md="# 正文\n\n这是正文。",
        tags=["发布"],
    )
    response = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["post"]["status"] == "published"
    assert payload["rendered"]["posts"] >= 1
    assert payload["post"]["public_url"] == f"https://blog.test/posts/{post['slug']}.html"

    page = _dist() / "posts" / f"{post['slug']}.html"
    assert page.exists()
    assert "发布演示" in page.read_text(encoding="utf-8")

    status = await authed_client.get("/api/v1/blog/status")
    assert status.json()["published_posts"] >= 1
    assert status.json()["last_built_at"] is not None


async def test_publish_rejects_private_references(authed_client: AsyncClient) -> None:
    cases = {
        "asset": "见 [手册](asset://0b1c0000-0000-4000-8000-000000000001)",
        "api": "见 /api/v1/assets/0b1c/download",
        "relative": "见 [站内](/posts/other.html)",
        "mail-image": "![图](mailto:someone@example.com)",
    }
    for name, body in cases.items():
        post = await create_post(authed_client, title=f"私有引用 {name}", body_md=body)
        response = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
        assert response.status_code == 409, (name, response.text)
        assert response.json()["error"]["code"] == "blog_private_reference"
        detail = await authed_client.get(f"/api/v1/blog/posts/{post['id']}")
        assert detail.json()["status"] == "draft"
        assert not (_dist() / "posts" / f"{post['slug']}.html").exists()


async def test_publish_turns_wikilinks_into_plain_text(authed_client: AsyncClient) -> None:
    note = await create_note(authed_client, title="内部笔记", body_md="内部内容")
    post = await create_post(
        authed_client,
        title="双链发布",
        body_md="见 [[内部笔记]] 与 [[内部笔记|别名]]。",
    )
    response = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert response.status_code == 200, response.text
    warnings = response.json()["warnings"]
    assert warnings and warnings[0]["code"] == "wikilinks_plain"

    html = (_dist() / "posts" / f"{post['slug']}.html").read_text(encoding="utf-8")
    assert "内部笔记" in html
    assert "别名" in html
    assert "/knowledge/" not in html
    assert note["id"] not in html
    assert "wikilink" not in html


async def test_publish_is_idempotent_and_unpublish_removes_file(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="下线演示", body_md="下线正文")
    first = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    published_at = first.json()["post"]["published_at"]
    assert published_at is not None

    second = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert second.status_code == 200
    assert second.json()["post"]["published_at"] == published_at

    page = _dist() / "posts" / f"{post['slug']}.html"
    assert page.exists()

    unpublished = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/unpublish")
    assert unpublished.status_code == 200
    assert not page.exists()
    index = (_dist() / "index.html").read_text(encoding="utf-8")
    assert "下线演示" not in index


async def test_publish_rolls_back_on_render_failure(
    authed_client: AsyncClient, monkeypatch
) -> None:
    keeper = await create_post(authed_client, title="保留站点", body_md="保留正文")
    assert (
        await authed_client.post(f"/api/v1/blog/posts/{keeper['id']}/publish")
    ).status_code == 200
    before = (_dist() / "index.html").read_text(encoding="utf-8")

    from app.services import blog_site

    def _boom(payload: object, dist_dir: Path) -> int:
        raise OSError("disk full")

    monkeypatch.setattr(blog_site, "_render_and_write", _boom)

    broken = await create_post(authed_client, title="构建失败", body_md="正文")
    response = await authed_client.post(f"/api/v1/blog/posts/{broken['id']}/publish")
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "blog_render_failed"

    detail = await authed_client.get(f"/api/v1/blog/posts/{broken['id']}")
    assert detail.json()["status"] == "draft"
    assert detail.json()["published_at"] is None
    assert (_dist() / "index.html").read_text(encoding="utf-8") == before


async def test_blog_disabled_rejects_publish(authed_client: AsyncClient, monkeypatch) -> None:
    from app.config import get_settings

    post = await create_post(authed_client, title="博客关闭", body_md="正文")
    monkeypatch.setattr(
        "app.services.blog.get_settings",
        lambda: get_settings().model_copy(update={"blog_enabled": False}),
    )
    response = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "blog_disabled"

    rebuild = await authed_client.post("/api/v1/blog/rebuild")
    assert rebuild.status_code == 409
    assert rebuild.json()["error"]["code"] == "blog_disabled"


async def test_rebuild_matches_published_count(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="重建统计", body_md="重建正文")
    assert (await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")).status_code == 200

    rebuilt = await authed_client.post("/api/v1/blog/rebuild")
    assert rebuilt.status_code == 200
    rendered = rebuilt.json()["rendered"]
    assert rendered["posts"] >= 1
    files = list((_dist() / "posts").glob("*.html"))
    status = await authed_client.get("/api/v1/blog/status")
    assert len(files) == status.json()["published_posts"]
    assert rebuilt.json()["duration_ms"] >= 0


async def test_preview_warns_but_does_not_publish(authed_client: AsyncClient) -> None:
    post = await create_post(
        authed_client,
        title="预览警告",
        body_md="[[某笔记]] 与 [站内](/local)",
    )
    preview = await authed_client.get(f"/api/v1/blog/posts/{post['id']}/preview")
    assert preview.status_code == 200
    codes = {item["code"] for item in preview.json()["warnings"]}
    assert "wikilinks_plain" in codes
    assert "blog_private_reference" in codes
    assert preview.json()["word_count"] > 0
    assert "wikilink" not in preview.json()["html"]
