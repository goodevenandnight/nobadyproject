"""知识库预览：HTML 转义、协议白名单、wikilink/asset 渲染、不落库。"""

from httpx import AsyncClient


async def test_preview_renders_and_escapes(authed_client: AsyncClient) -> None:
    body = (
        "# 标题\n\n<script>alert(1)</script>\n\n"
        "[[目标]] 与 [坏链接](javascript:alert(1))\n\n"
        "| a | b |\n|---|---|\n| 1 | 2 |\n"
    )
    response = await authed_client.post("/api/v1/kb/preview", json={"body_md": body})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert "&lt;script&gt;" in payload["html"]
    assert "<script>" not in payload["html"]
    assert 'href="javascript:' not in payload["html"]
    assert 'class="wikilink' in payload["html"]
    assert "<table>" in payload["html"]
    assert payload["links"][0]["resolved"] is False


async def test_preview_asset_refs_resolution(authed_client: AsyncClient) -> None:
    missing_id = "0b1c0000-0000-4000-8000-0000000000aa"
    response = await authed_client.post(
        "/api/v1/kb/preview",
        json={"body_md": f"[没有的资料](asset://{missing_id})"},
    )
    assert response.status_code == 200
    asset_refs = response.json()["asset_refs"]
    assert asset_refs[0]["resolved"] is False
    assert asset_refs[0]["asset_id"] == missing_id
    assert 'data-asset-id="0b1c0000-0000-4000-8000-0000000000aa"' in response.json()["html"]


async def test_preview_does_not_persist(authed_client: AsyncClient) -> None:
    before = (await authed_client.get("/api/v1/kb/notes")).json()["total"]
    response = await authed_client.post(
        "/api/v1/kb/preview", json={"body_md": "不该落库的 [[临时笔记]]"}
    )
    assert response.status_code == 200
    after = (await authed_client.get("/api/v1/kb/notes")).json()["total"]
    assert before == after


async def test_preview_resolves_existing_note(authed_client: AsyncClient) -> None:
    created = await authed_client.post(
        "/api/v1/kb/notes", json={"title": "预览可解析", "body_md": ""}
    )
    note_id = created.json()["id"]
    response = await authed_client.post("/api/v1/kb/preview", json={"body_md": "[[预览可解析]]"})
    payload = response.json()
    assert payload["links"][0]["resolved"] is True
    assert payload["links"][0]["note_id"] == note_id
    assert f'href="/knowledge/{note_id}"' in payload["html"]
