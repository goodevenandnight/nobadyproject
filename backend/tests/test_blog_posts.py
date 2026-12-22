"""博客后台：草稿 CRUD、slug 规则与锁定、删除保护、转博客幂等。"""

import re

from httpx import AsyncClient

from tests.p2_helpers import create_note, create_post


async def test_create_draft_and_slug_generation(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="Firmware to SBOM", body_md="# 正文")
    assert post["slug"] == "firmware-to-sbom"
    assert post["status"] == "draft"
    assert post["public_url"] is None

    chinese = await create_post(authed_client, title="纯中文标题", body_md="正文")
    assert re.match(r"^note-[0-9a-f]{8}$", chinese["slug"]), chinese["slug"]

    conflict = await authed_client.post(
        "/api/v1/blog/posts", json={"title": "重复", "slug": "firmware-to-sbom"}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "blog_slug_conflict"

    invalid = await authed_client.post(
        "/api/v1/blog/posts", json={"title": "非法 slug", "slug": "Bad_Slug"}
    )
    assert invalid.status_code == 400
    assert invalid.json()["error"]["code"] == "invalid_params"


async def test_patch_rejects_status(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="状态绕过", body_md="正文")
    response = await authed_client.patch(
        f"/api/v1/blog/posts/{post['id']}", json={"status": "published"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_params"


async def test_slug_locked_and_delete_protection(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="发布后锁定", body_md="正文内容")
    published = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/publish")
    assert published.status_code == 200, published.text
    assert published.json()["post"]["status"] == "published"
    assert published.json()["post"]["public_url"].endswith(f"/posts/{post['slug']}.html")

    locked = await authed_client.patch(
        f"/api/v1/blog/posts/{post['id']}", json={"slug": "new-slug"}
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "blog_slug_locked"

    same = await authed_client.patch(
        f"/api/v1/blog/posts/{post['id']}", json={"slug": post["slug"]}
    )
    assert same.status_code == 200

    blocked = await authed_client.delete(f"/api/v1/blog/posts/{post['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "blog_post_published"

    unpublished = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/unpublish")
    assert unpublished.status_code == 200

    editable = await authed_client.patch(
        f"/api/v1/blog/posts/{post['id']}", json={"slug": "edited-slug"}
    )
    assert editable.status_code == 200
    assert editable.json()["slug"] == "edited-slug"

    removed = await authed_client.delete(f"/api/v1/blog/posts/{post['id']}")
    assert removed.status_code == 204


async def test_unpublish_unpublished_returns_conflict(authed_client: AsyncClient) -> None:
    post = await create_post(authed_client, title="未发布下线", body_md="正文")
    response = await authed_client.post(f"/api/v1/blog/posts/{post['id']}/unpublish")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "blog_post_not_published"


async def test_publish_to_blog_is_idempotent_snapshot(authed_client: AsyncClient) -> None:
    note = await create_note(
        authed_client,
        title="可发布笔记",
        body_md="笔记正文第一版",
        tags=["发布"],
    )
    first = await authed_client.post(
        f"/api/v1/kb/notes/{note['id']}/publish-to-blog", json={"slug": "note-snapshot"}
    )
    assert first.status_code == 201, first.text
    assert first.json()["created"] is True
    assert first.json()["status"] == "draft"

    second = await authed_client.post(
        f"/api/v1/kb/notes/{note['id']}/publish-to-blog", json={"slug": "another-slug"}
    )
    assert second.status_code == 200
    assert second.json()["created"] is False
    assert second.json()["post_id"] == first.json()["post_id"]
    assert second.json()["slug"] == "note-snapshot"

    updated_note = await authed_client.patch(
        f"/api/v1/kb/notes/{note['id']}", json={"body_md": "笔记正文第二版"}
    )
    assert updated_note.status_code == 200

    post = await authed_client.get(f"/api/v1/blog/posts/{first.json()['post_id']}")
    assert post.status_code == 200
    assert post.json()["body_md"] == "笔记正文第一版"
    assert post.json()["source_note_id"] == note["id"]


async def test_blog_status_and_list_filters(authed_client: AsyncClient) -> None:
    draft = await create_post(authed_client, title="状态统计草稿", body_md="正文", tags=["统计"])
    status = await authed_client.get("/api/v1/blog/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload["enabled"] is True
    assert payload["draft_posts"] >= 1
    assert payload["base_url"] == "https://blog.test"

    listed = await authed_client.get(
        "/api/v1/blog/posts", params={"status": "draft", "q": "状态统计"}
    )
    assert listed.status_code == 200
    assert draft["id"] in {row["id"] for row in listed.json()["items"]}

    by_tag = await authed_client.get("/api/v1/blog/posts", params={"tag": "统计"})
    assert by_tag.json()["total"] >= 1
