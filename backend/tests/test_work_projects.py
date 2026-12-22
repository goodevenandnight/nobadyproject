"""工作中心：项目 CRUD、状态机、进度、逾期、删除保护。"""

from datetime import timedelta

from httpx import AsyncClient

from app.timeutil import local_today
from tests.p2_helpers import create_item, create_project


async def test_project_crud_progress_and_status(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client, name="IPC 固件审计", goal="完成 rootfs 提取")
    project_id = project["id"]
    assert project["status"] == "active"
    assert project["progress"] == 0
    assert project["counts"]["items_total"] == 0

    items = [
        await create_item(authed_client, project_id, title=f"任务 {index}") for index in range(3)
    ]
    assert len(items) == 3

    for item in items:
        doing = await authed_client.patch(
            f"/api/v1/work/items/{item['id']}", json={"status": "doing"}
        )
        assert doing.status_code == 200, doing.text
        done = await authed_client.patch(
            f"/api/v1/work/items/{item['id']}", json={"status": "done"}
        )
        assert done.status_code == 200, done.text
        assert done.json()["closed_at"] is not None

    detail = await authed_client.get(f"/api/v1/work/projects/{project_id}")
    assert detail.status_code == 200
    payload = detail.json()
    assert payload["progress"] == 100
    assert payload["counts"]["items_done"] == 3
    assert payload["counts"]["items_total"] == 3

    completed = await authed_client.patch(
        f"/api/v1/work/projects/{project_id}", json={"status": "completed"}
    )
    assert completed.status_code == 200
    assert completed.json()["status"] == "completed"
    assert completed.json()["completed_at"] is not None

    reopened = await authed_client.patch(
        f"/api/v1/work/projects/{project_id}", json={"status": "active"}
    )
    assert reopened.status_code == 200
    assert reopened.json()["completed_at"] is None

    archived = await authed_client.patch(
        f"/api/v1/work/projects/{project_id}", json={"status": "archived"}
    )
    assert archived.status_code == 200
    assert archived.json()["archived_at"] is not None

    listed = await authed_client.get("/api/v1/work/projects", params={"status": "archived"})
    assert listed.status_code == 200
    assert any(row["id"] == project_id for row in listed.json()["items"])


async def test_invalid_status_transitions(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    item = await create_item(authed_client, project["id"])
    done = await authed_client.patch(f"/api/v1/work/items/{item['id']}", json={"status": "done"})
    assert done.status_code == 200

    # done 只能重开为 doing
    invalid = await authed_client.patch(f"/api/v1/work/items/{item['id']}", json={"status": "todo"})
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "invalid_status_transition"

    # archived 只能回到 active
    await authed_client.patch(f"/api/v1/work/projects/{project['id']}", json={"status": "archived"})
    invalid_project = await authed_client.patch(
        f"/api/v1/work/projects/{project['id']}", json={"status": "completed"}
    )
    assert invalid_project.status_code == 409
    assert invalid_project.json()["error"]["code"] == "invalid_status_transition"


async def test_overdue_is_computed_server_side(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    yesterday = (local_today() - timedelta(days=1)).isoformat()
    overdue = await create_item(authed_client, project["id"], title="逾期任务", due_on=yesterday)
    assert overdue["overdue"] is True

    future = await create_item(
        authed_client, project["id"], due_on=(local_today() + timedelta(days=3)).isoformat()
    )
    assert future["overdue"] is False

    done_overdue = await create_item(
        authed_client, project["id"], title="已完成逾期", due_on=yesterday
    )
    await authed_client.patch(f"/api/v1/work/items/{done_overdue['id']}", json={"status": "done"})

    listed = await authed_client.get("/api/v1/work/items", params={"overdue": "true"})
    assert listed.status_code == 200
    ids = {row["id"] for row in listed.json()["items"]}
    assert overdue["id"] in ids
    assert future["id"] not in ids
    assert done_overdue["id"] not in ids


async def test_delete_protection_and_cascade(authed_client: AsyncClient) -> None:
    empty = await create_project(authed_client)
    removed = await authed_client.delete(f"/api/v1/work/projects/{empty['id']}")
    assert removed.status_code == 204
    missing = await authed_client.get(f"/api/v1/work/projects/{empty['id']}")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "project_not_found"

    project = await create_project(authed_client)
    item = await create_item(authed_client, project["id"])
    blocked = await authed_client.delete(f"/api/v1/work/projects/{project['id']}")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "project_not_empty"

    forced = await authed_client.delete(
        f"/api/v1/work/projects/{project['id']}", params={"force": "true"}
    )
    assert forced.status_code == 204
    assert (await authed_client.get(f"/api/v1/work/items/{item['id']}")).status_code == 404
    logs = await authed_client.get("/api/v1/work/logs", params={"project_id": project["id"]})
    assert logs.json()["total"] == 0


async def test_summary_shape(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    await create_item(authed_client, project["id"])
    summary = await authed_client.get("/api/v1/work/summary")
    assert summary.status_code == 200
    payload = summary.json()
    assert set(payload) == {
        "active_projects",
        "items_total",
        "items_done",
        "items_doing",
        "items_overdue",
        "links_total",
        "logs_this_week",
    }
    assert payload["active_projects"] >= 1
    assert payload["items_total"] >= 1


async def test_due_before_and_status_filters(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    soon = await create_item(
        authed_client, project["id"], due_on=(local_today() + timedelta(days=1)).isoformat()
    )
    later = await create_item(
        authed_client, project["id"], due_on=(local_today() + timedelta(days=30)).isoformat()
    )
    response = await authed_client.get(
        "/api/v1/work/items",
        params={
            "project_id": project["id"],
            "due_before": (local_today() + timedelta(days=7)).isoformat(),
        },
    )
    assert response.status_code == 200
    ids = {row["id"] for row in response.json()["items"]}
    assert soon["id"] in ids
    assert later["id"] not in ids


async def test_no_execution_endpoints(authed_client: AsyncClient) -> None:
    spec = (await authed_client.get("/api/v1/openapi.json")).json()
    work_paths = [path for path in spec["paths"] if path.startswith("/api/v1/work")]
    for path in work_paths:
        for method in spec["paths"][path]:
            assert method in {"get", "post", "patch", "delete"}
        assert not path.endswith(("/run", "/scan", "/execute"))
