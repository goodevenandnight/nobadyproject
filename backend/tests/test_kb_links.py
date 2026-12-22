"""知识库双链：解析、别名、未解析、反链、重命名与出边重建。"""

from httpx import AsyncClient

from tests.p2_helpers import create_note


async def test_outlinks_and_backlinks(authed_client: AsyncClient) -> None:
    target = await create_note(authed_client, title="目标笔记 B", body_md="B 的正文")
    source = await create_note(
        authed_client,
        title="来源笔记 A",
        body_md="引用 [[目标笔记 B]]、[[目标笔记 B|别名 B]] 与 [[还没写的笔记]]。",
    )

    detail = await authed_client.get(f"/api/v1/kb/notes/{source['id']}")
    assert detail.status_code == 200
    payload = detail.json()
    # 出边按 target_key 去重：[[B]] 与 [[B|别名]] 共用一条边
    # （见 kb_links 的唯一约束 uq_kb_links_from_note_id_target_key）
    assert len(payload["links"]) == 2
    resolved = [link for link in payload["links"] if link["resolved"]]
    unresolved = [link for link in payload["links"] if not link["resolved"]]
    assert len(resolved) == 1
    assert resolved[0]["note_id"] == target["id"]
    assert len(unresolved) == 1
    assert unresolved[0]["note_id"] is None
    # 别名只在渲染层体现，链接边仍指向同一 target_key
    assert ">别名 B</a>" in payload["html"]
    assert "wikilink-missing" in payload["html"]

    backlinks = await authed_client.get(f"/api/v1/kb/notes/{target['id']}/backlinks")
    assert backlinks.status_code == 200
    assert backlinks.json()["total"] == 1
    assert backlinks.json()["items"][0]["id"] == source["id"]

    target_detail = await authed_client.get(f"/api/v1/kb/notes/{target['id']}")
    assert target_detail.json()["backlinks"][0]["id"] == source["id"]


async def test_rename_breaks_links_without_error(authed_client: AsyncClient) -> None:
    target = await create_note(authed_client, title="旧标题")
    source = await create_note(authed_client, title="引用方", body_md="见 [[旧标题]]")

    renamed = await authed_client.patch(
        f"/api/v1/kb/notes/{target['id']}", json={"title": "新标题"}
    )
    assert renamed.status_code == 200

    detail = await authed_client.get(f"/api/v1/kb/notes/{source['id']}")
    assert detail.status_code == 200
    link = detail.json()["links"][0]
    assert link["resolved"] is False
    assert link["note_id"] is None

    backlinks = await authed_client.get(f"/api/v1/kb/notes/{target['id']}/backlinks")
    assert backlinks.json()["total"] == 0

    new_target = await authed_client.get(f"/api/v1/kb/notes/{target['id']}")
    assert new_target.json()["title"] == "新标题"


async def test_save_rebuilds_outlinks_dedup(authed_client: AsyncClient) -> None:
    target = await create_note(authed_client, title="去重目标")
    source = await create_note(
        authed_client, title="重复引用", body_md="[[去重目标]] 与 [[去重目标]]"
    )
    first = await authed_client.get(f"/api/v1/kb/notes/{source['id']}")
    assert len(first.json()["links"]) == 1

    updated = await authed_client.patch(
        f"/api/v1/kb/notes/{source['id']}",
        json={"body_md": "改为 [[去重目标]] 与 [[另一个目标]]"},
    )
    assert updated.status_code == 200
    links = updated.json()["links"]
    assert len(links) == 2
    assert {link["title"] for link in links} == {"去重目标", "另一个目标"}
    assert target["id"] in {link["note_id"] for link in links if link["resolved"]}

    cleared = await authed_client.patch(
        f"/api/v1/kb/notes/{source['id']}", json={"body_md": "没有双链了"}
    )
    assert cleared.json()["links"] == []


async def test_backlink_count_in_list(authed_client: AsyncClient) -> None:
    target = await create_note(authed_client, title="被引用次数统计")
    await create_note(authed_client, title="引用者一", body_md="[[被引用次数统计]]")
    await create_note(authed_client, title="引用者二", body_md="[[被引用次数统计]]")

    listed = await authed_client.get("/api/v1/kb/notes", params={"q": "被引用次数统计"})
    assert listed.status_code == 200
    row = next(item for item in listed.json()["items"] if item["id"] == target["id"])
    assert row["backlink_count"] == 2


async def test_delete_note_leaves_other_body_untouched(authed_client: AsyncClient) -> None:
    target = await create_note(authed_client, title="将被删除的目标")
    source = await create_note(authed_client, title="幸存者", body_md="链接 [[将被删除的目标]]")
    await authed_client.delete(f"/api/v1/kb/notes/{target['id']}")

    detail = await authed_client.get(f"/api/v1/kb/notes/{source['id']}")
    assert detail.status_code == 200
    assert detail.json()["body_md"] == "链接 [[将被删除的目标]]"
    assert detail.json()["links"][0]["resolved"] is False
