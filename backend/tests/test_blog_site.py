"""博客静态站：输出文件集合、RSS、未发布不出现、路径穿越防护。"""

import os
from pathlib import Path

import pytest
from httpx import AsyncClient

from app.config import get_settings
from app.services import blog_site
from tests.p2_helpers import create_post


def _dist() -> Path:
    return Path(get_settings().blog_dist_dir)


async def test_output_file_set(authed_client: AsyncClient) -> None:
    post = await create_post(
        authed_client,
        title="输出集合",
        body_md="正文内容",
        tags=["固件"],
    )
    assert (await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")).status_code == 200

    dist = _dist()
    for relative in (
        "index.html",
        f"posts/{post['slug']}.html",
        "tags/固件.html",
        "archive.html",
        "about.html",
        "feed.xml",
        "robots.txt",
        "assets/blog.css",
    ):
        assert (dist / relative).exists(), relative

    article = (dist / "posts" / f"{post['slug']}.html").read_text(encoding="utf-8")
    assert "输出集合" in article
    assert "固件" in article
    assert "正文内容" in article
    assert "<script" not in article

    about = (dist / "about.html").read_text(encoding="utf-8")
    assert "这里是关于页。" in about

    robots = (dist / "robots.txt").read_text(encoding="utf-8")
    assert "Allow: /" in robots


async def test_draft_not_published_anywhere(authed_client: AsyncClient) -> None:
    draft = await create_post(authed_client, title="草稿不该出现", body_md="草稿正文")
    await authed_client.post("/api/v1/blog/rebuild")

    dist = _dist()
    assert not (dist / "posts" / f"{draft['slug']}.html").exists()
    assert "草稿不该出现" not in (dist / "index.html").read_text(encoding="utf-8")
    assert "草稿不该出现" not in (dist / "feed.xml").read_text(encoding="utf-8")


async def test_rss_contains_only_published(authed_client: AsyncClient) -> None:
    post = await create_post(
        authed_client, title="RSS 收录", body_md="RSS 正文", summary="RSS 摘要"
    )
    await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    draft = await create_post(authed_client, title="RSS 草稿", body_md="草稿")
    await authed_client.post("/api/v1/blog/rebuild")

    feed = (_dist() / "feed.xml").read_text(encoding="utf-8")
    assert "<rss" in feed
    assert "RSS 收录" in feed
    assert "RSS 摘要" in feed
    assert f"https://blog.test/posts/{post['slug']}.html" in feed
    assert "RSS 草稿" not in feed
    assert draft["id"] not in feed


async def test_xss_payload_is_escaped_in_public_html(authed_client: AsyncClient) -> None:
    body = "<script>alert(1)</script>\n\n普通段落"
    post = await create_post(authed_client, title="XSS 测试", body_md=body)
    published = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert published.status_code == 200

    html = (_dist() / "posts" / f"{post['slug']}.html").read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'href="javascript:' not in html

    # javascript: 链接在发布阶段直接拒绝（协议白名单）
    bad = await create_post(authed_client, title="坏链接", body_md="[坏](javascript:alert(2))")
    rejected = await authed_client.post(f"/api/v1/blog/posts/{bad['id']}/publish")
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "blog_private_reference"


async def test_tag_filename_path_traversal_is_rejected(authed_client: AsyncClient) -> None:
    assert blog_site.safe_tag_filename("../evil") is None
    assert blog_site.safe_tag_filename("a/b") is None
    assert blog_site.safe_tag_filename("a\\b") is None
    assert blog_site.safe_tag_filename("..") is None
    assert blog_site.safe_tag_filename("正常标签") == "正常标签.html"

    post = await create_post(
        authed_client,
        title="异常标签",
        body_md="正文",
        tags=["a/b", "正常标签"],
    )
    assert (await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")).status_code == 200

    dist = _dist()
    assert not (dist / "tags" / "a").exists()
    assert (dist / "tags" / "正常标签.html").exists()
    index = (dist / "index.html").read_text(encoding="utf-8")
    assert 'href="/tags/a%2Fb.html"' not in index
    assert "a/b" in index


async def test_published_posts_match_files(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="文件数一致", body_md="正文")
    await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    rebuilt = await authed_client.post("/api/v1/blog/rebuild")
    assert rebuilt.status_code == 200

    status = await authed_client.get("/api/v1/blog/status")
    files = list((_dist() / "posts").glob("*.html"))
    assert len(files) == status.json()["published_posts"]


async def test_no_temp_directories_left(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="临时目录清理", body_md="正文")
    await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    await authed_client.post("/api/v1/blog/rebuild")

    dist = _dist()
    leftovers = [
        path.name
        for path in dist.parent.iterdir()
        if path.name.startswith(f"{dist.name}.tmp-") or path.name.startswith(f"{dist.name}.old-")
    ]
    assert leftovers == []


async def test_build_works_when_dist_is_mountpoint(
    authed_client: AsyncClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """容器卷挂载点不能 rename、父目录多不可写：应在卷内建临时目录并就地替换。"""
    settings = get_settings()
    mount_dir = tmp_path / "blog-mount"
    mount_dir.mkdir()
    (mount_dir / "stale.html").write_text("旧文件", encoding="utf-8")
    monkeypatch.setattr(settings, "blog_dist_dir", mount_dir)
    real_ismount = os.path.ismount
    monkeypatch.setattr(
        blog_site.os.path,
        "ismount",
        lambda path: str(path) == str(mount_dir) or real_ismount(path),
    )

    post = await create_post(authed_client, title="挂载点发布", body_md="正文")
    published = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert published.status_code == 200, published.text

    assert (mount_dir / "index.html").exists()
    assert (mount_dir / "posts" / f"{post['slug']}.html").exists()
    assert not (mount_dir / "stale.html").exists()
    assert list(mount_dir.glob(".build-*")) == []
    assert [path.name for path in tmp_path.iterdir() if ".tmp-" in path.name] == []
