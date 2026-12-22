"""知识库笔记：标题唯一、标签替换、资料引用、搜索分页与文本上限。"""

from httpx import AsyncClient

from tests.p2_helpers import create_note, upload_asset


async def test_title_normalization_conflict(authed_client: AsyncClient) -> None:
    first = await create_note(authed_client, title="Squashfs 提取失败")
    assert first["title"] == "Squashfs 提取失败"

    conflict = await authed_client.post(
        "/api/v1/kb/notes", json={"title": "  squashfs   提取失败 ", "body_md": ""}
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "note_title_conflict"

    # 改名到已存在的标题同样冲突
    other = await create_note(authed_client, title="另一篇笔记")
    renamed = await authed_client.patch(
        f"/api/v1/kb/notes/{other['id']}", json={"title": "SQUASHFS 提取失败"}
    )
    assert renamed.status_code == 409
    assert renamed.json()["error"]["code"] == "note_title_conflict"


async def test_tags_replacement(authed_client: AsyncClient) -> None:
    note = await create_note(authed_client, tags=["固件", "binwalk"])
    assert set(note["tags"]) == {"固件", "binwalk"}

    replaced = await authed_client.patch(
        f"/api/v1/kb/notes/{note['id']}", json={"tags": ["固件", "新标签", "新标签"]}
    )
    assert replaced.status_code == 200
    assert set(replaced.json()["tags"]) == {"固件", "新标签"}

    # 不传 tags 时保持不变
    untouched = await authed_client.patch(
        f"/api/v1/kb/notes/{note['id']}", json={"body_md": "新正文"}
    )
    assert untouched.status_code == 200
    assert set(untouched.json()["tags"]) == {"固件", "新标签"}

    tag_scope = await authed_client.get("/api/v1/tags", params={"scope": "note"})
    assert tag_scope.status_code == 200
    names = {row["name"] for row in tag_scope.json()}
    assert {"固件", "新标签"} <= names


async def test_asset_reference_parse_and_backreference(authed_client: AsyncClient) -> None:
    asset = await upload_asset(authed_client, title="分析手册")
    body = f"参考 [手册](asset://{asset['id']}) 完成。"
    note = await create_note(authed_client, title="引用手册的笔记", body_md=body)

    assets = await authed_client.get(f"/api/v1/kb/notes/{note['id']}/assets")
    assert assets.status_code == 200
    assert assets.json()["total"] == 1
    assert assets.json()["items"][0]["asset_id"] == asset["id"]

    references = await authed_client.get(f"/api/v1/assets/{asset['id']}/references")
    assert references.status_code == 200
    note_ids = {row["id"] for row in references.json()["notes"]}
    assert note["id"] in note_ids

    removed = await authed_client.delete(f"/api/v1/kb/notes/{note['id']}/assets/{asset['id']}")
    assert removed.status_code == 204
    references_after = await authed_client.get(f"/api/v1/assets/{asset['id']}/references")
    assert note["id"] not in {row["id"] for row in references_after.json()["notes"]}

    # 显式添加（幂等）
    added = await authed_client.post(
        f"/api/v1/kb/notes/{note['id']}/assets", json={"asset_id": asset["id"]}
    )
    assert added.status_code == 201
    again = await authed_client.post(
        f"/api/v1/kb/notes/{note['id']}/assets", json={"asset_id": asset["id"]}
    )
    assert again.status_code == 200


async def test_search_and_pagination(authed_client: AsyncClient) -> None:
    token = "独特标记ZQ"
    for index in range(3):
        await create_note(
            authed_client,
            title=f"检索笔记 {index}",
            body_md=f"正文包含 {token} 与其它内容",
        )
    by_title = await create_note(authed_client, title=f"{token} 标题命中")
    await create_note(authed_client, title="标签命中", tags=[token])

    first = await authed_client.get(
        "/api/v1/kb/notes", params={"q": token, "limit": 2, "offset": 0}
    )
    second = await authed_client.get(
        "/api/v1/kb/notes", params={"q": token, "limit": 2, "offset": 2}
    )
    assert first.status_code == 200
    assert first.json()["total"] >= 5
    first_ids = {row["id"] for row in first.json()["items"]}
    second_ids = {row["id"] for row in second.json()["items"]}
    assert not (first_ids & second_ids)
    assert by_title["id"] in first_ids | second_ids

    tag_filtered = await authed_client.get("/api/v1/kb/notes", params={"tag": token})
    assert tag_filtered.json()["total"] == 1


async def test_search_escapes_like_wildcards(authed_client: AsyncClient) -> None:
    await create_note(authed_client, title="百分比 100 记录")
    await create_note(authed_client, title="普通记录 ABC")
    response = await authed_client.get("/api/v1/kb/notes", params={"q": "%"})
    assert response.status_code == 200
    # % 被转义为字面量，不会匹配所有笔记
    assert response.json()["total"] <= 1


async def test_body_limit(authed_client: AsyncClient) -> None:
    oversized = await authed_client.post(
        "/api/v1/kb/notes",
        json={"title": "超大正文", "body_md": "a" * (256 * 1024 + 1)},
    )
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "payload_too_large"


async def test_note_delete_removes_from_lists(authed_client: AsyncClient) -> None:
    note = await create_note(authed_client, title="待删除笔记")
    deleted = await authed_client.delete(f"/api/v1/kb/notes/{note['id']}")
    assert deleted.status_code == 204
    missing = await authed_client.get(f"/api/v1/kb/notes/{note['id']}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "note_not_found"
