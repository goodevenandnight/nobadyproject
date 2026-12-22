"""工作中心引用：目标校验、幂等冲突、ext 禁止、软引用、项目+任务合并。"""

from httpx import AsyncClient

from tests.p2_helpers import (
    create_artifact,
    create_item,
    create_job,
    create_note,
    create_project,
    upload_asset,
)


async def test_project_and_item_links(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    item = await create_item(authed_client, project["id"])
    asset = await upload_asset(authed_client, title="固件样本")

    project_link = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "asset", "target_id": asset["id"], "note": "项目级资料"},
    )
    assert project_link.status_code == 201, project_link.text
    assert project_link.json()["target_title"] == "固件样本"
    assert project_link.json()["resolved"] is True
    assert project_link.json()["project_id"] == project["id"]

    item_link = await authed_client.post(
        f"/api/v1/work/items/{item['id']}/links",
        json={"target_type": "asset", "target_id": asset["id"], "note": "任务交付物"},
    )
    assert item_link.status_code == 201
    assert item_link.json()["item_id"] == item["id"]
    assert item_link.json()["project_id"] is None

    merged = await authed_client.get(f"/api/v1/work/projects/{project['id']}/links")
    assert merged.status_code == 200
    assert merged.json()["total"] == 2

    only_project = await authed_client.get(
        f"/api/v1/work/projects/{project['id']}/links", params={"include_item_links": "false"}
    )
    assert only_project.json()["total"] == 1
    assert only_project.json()["items"][0]["project_id"] == project["id"]

    duplicate = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "asset", "target_id": asset["id"]},
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "work_link_exists"

    removed = await authed_client.delete(f"/api/v1/work/links/{item_link.json()['id']}")
    assert removed.status_code == 204
    after = await authed_client.get(f"/api/v1/work/items/{item['id']}/links")
    assert after.json()["total"] == 0


async def test_link_target_validation(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    missing = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "asset", "target_id": "0b1c0000-0000-4000-8000-0000000000ff"},
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "link_target_not_found"

    ext_job = await create_job(module="ext", tool_name="scan")
    forbidden = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "job", "target_id": str(ext_job)},
    )
    assert forbidden.status_code == 409
    assert forbidden.json()["error"]["code"] == "work_link_forbidden"

    tool_job = await create_job(module="tool", tool_name="hash")
    allowed = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "job", "target_id": str(tool_job)},
    )
    assert allowed.status_code == 201
    assert allowed.json()["target_title"] == "hash"

    _, ext_artifact = await create_artifact(module="ext")
    forbidden_artifact = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "artifact", "target_id": str(ext_artifact)},
    )
    assert forbidden_artifact.status_code == 409
    assert forbidden_artifact.json()["error"]["code"] == "work_link_forbidden"

    _, tool_artifact = await create_artifact(module="tool")
    artifact_link = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "artifact", "target_id": str(tool_artifact)},
    )
    assert artifact_link.status_code == 201
    assert artifact_link.json()["target_title"] == "result.json"


async def test_soft_reference_after_note_deleted(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    note = await create_note(authed_client, title="将被引用的笔记")
    created = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "note", "target_id": note["id"]},
    )
    assert created.status_code == 201
    assert created.json()["resolved"] is True

    deleted = await authed_client.delete(f"/api/v1/kb/notes/{note['id']}")
    assert deleted.status_code == 204

    listed = await authed_client.get(f"/api/v1/work/projects/{project['id']}/links")
    assert listed.status_code == 200
    row = listed.json()["items"][0]
    assert row["resolved"] is False
    assert row["target_title"] == "将被引用的笔记"


async def test_link_target_type_validation(authed_client: AsyncClient) -> None:
    project = await create_project(authed_client)
    invalid = await authed_client.post(
        f"/api/v1/work/projects/{project['id']}/links",
        json={"target_type": "file", "target_id": "0b1c0000-0000-4000-8000-0000000000ff"},
    )
    assert invalid.status_code == 422
    missing_link = await authed_client.delete(
        "/api/v1/work/links/0b1c0000-0000-4000-8000-0000000000ff"
    )
    assert missing_link.status_code == 404
    assert missing_link.json()["error"]["code"] == "work_link_not_found"
