"""工作日志：日期过滤、任务归属校验、删除任务后日志保留。"""

from httpx import AsyncClient

from tests.p2_helpers import create_item, create_project


async def test_log_crud_and_date_filter(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    created = await authed_client.post(
        "/api/v1/work/logs",
        json={
            "project_id": project["id"],
            "log_date": "2026-12-01",
            "summary": "第一天：完成依赖梳理",
        },
    )
    assert created.status_code == 201, created.text
    log_id = created.json()["id"]
    assert created.json()["source"] == "manual"

    second = await authed_client.post(
        "/api/v1/work/logs",
        json={"project_id": project["id"], "log_date": "2026-12-10", "summary": "第二天"},
    )
    assert second.status_code == 201

    filtered = await authed_client.get(
        "/api/v1/work/logs",
        params={"project_id": project["id"], "from": "2026-12-01", "to": "2026-12-05"},
    )
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total"] == 1
    assert body["items"][0]["id"] == log_id

    updated = await authed_client.patch(
        f"/api/v1/work/logs/{log_id}", json={"summary": "第一天：补充记录"}
    )
    assert updated.status_code == 200
    assert updated.json()["summary"] == "第一天：补充记录"

    detail = await authed_client.get(f"/api/v1/work/projects/{project['id']}")
    assert detail.json()["counts"]["log_count"] == 2

    removed = await authed_client.delete(f"/api/v1/work/logs/{log_id}")
    assert removed.status_code == 204
    missing = await authed_client.get("/api/v1/work/logs", params={"project_id": project["id"]})
    assert missing.json()["total"] == 1


async def test_log_item_must_belong_to_project(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    other = await create_project(authed_client)
    foreign_item = await create_item(authed_client, other["id"])

    response = await authed_client.post(
        "/api/v1/work/logs",
        json={"project_id": project["id"], "item_id": foreign_item["id"], "summary": "越界"},
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_params"


async def test_delete_item_keeps_log_with_null_item(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    item = await create_item(authed_client, project["id"])
    log = await authed_client.post(
        "/api/v1/work/logs",
        json={"project_id": project["id"], "item_id": item["id"], "summary": "关联任务的日志"},
    )
    assert log.status_code == 201

    removed = await authed_client.delete(f"/api/v1/work/items/{item['id']}")
    assert removed.status_code == 204

    listed = await authed_client.get("/api/v1/work/logs", params={"project_id": project["id"]})
    assert listed.json()["total"] == 1
    row = listed.json()["items"][0]
    assert row["item_id"] is None
    assert row["summary"] == "关联任务的日志"


async def test_log_summary_limit(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    too_long = await authed_client.post(
        "/api/v1/work/logs",
        json={"project_id": project["id"], "summary": "x" * 4001},
    )
    assert too_long.status_code == 413
    assert too_long.json()["error"]["code"] == "payload_too_large"


async def test_log_project_not_found(authed_client: AsyncClient) -> None:
    response = await authed_client.post(
        "/api/v1/work/logs",
        json={"project_id": "0b1c0000-0000-4000-8000-0000000000ff", "summary": "无项目"},
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "project_not_found"
