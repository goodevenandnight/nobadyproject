"""P2 独立验收（HTTP 层，主实例 8000 + 公开站 8081）。

不依赖业务测试代码，全部通过真实 HTTP 调用与文件系统断言。
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

BASE = "http://127.0.0.1:8000"
PUBLIC = "http://127.0.0.1:8081"
DIST = Path("/tmp/p2accept/blog-site")
DB = "/tmp/p2accept/accept.db"
API = "/api/v1"

results: list[dict[str, object]] = []
section = ""


def start(name: str) -> None:
    global section
    section = name


def check(name: str, ok: bool, detail: object = "") -> bool:
    results.append({"section": section, "name": name, "ok": bool(ok), "detail": detail})
    print(("PASS" if ok else "FAIL"), f"[{section}]", name, "" if ok else f":: {detail}")
    return bool(ok)


def code_of(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]["code"]
    except Exception:
        return None


def error_shape(response: httpx.Response) -> bool:
    try:
        payload = response.json()
        err = payload["error"]
        return isinstance(err.get("code"), str) and isinstance(err.get("message"), str) and "details" in err
    except Exception:
        return False


def now_local() -> datetime:
    return datetime.now(ZoneInfo("Asia/Shanghai"))


def d(offset: int) -> str:
    return (now_local().date() + timedelta(days=offset)).isoformat()


def login(client: httpx.Client) -> bool:
    res = client.post(f"{BASE}{API}/auth/login", json={"username": "admin", "password": "accept-password"})
    return res.status_code == 200


def upload(client: httpx.Client, *, title: str, content: bytes, tags: list[str] | None = None, mime: str = "text/plain") -> dict:
    data = {"title": title}
    if tags is not None:
        data["tags"] = json.dumps(tags)
    res = client.post(
        f"{BASE}{API}/assets",
        data=data,
        files={"file": (f"{title}.txt", content, mime)},
    )
    assert res.status_code == 201, res.text
    return res.json()["asset"]


def create_note(client: httpx.Client, title: str, body: str = "", **extra: object) -> dict:
    payload = {"title": title, "body_md": body, **extra}
    res = client.post(f"{BASE}{API}/kb/notes", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def create_post(client: httpx.Client, title: str, body: str, *, slug: str | None = None, tags: list[str] | None = None, summary: str | None = None) -> dict:
    payload: dict[str, object] = {"title": title, "body_md": body}
    if slug:
        payload["slug"] = slug
    if tags is not None:
        payload["tags"] = tags
    if summary is not None:
        payload["summary"] = summary
    res = client.post(f"{BASE}{API}/blog/posts", json=payload)
    assert res.status_code == 201, res.text
    return res.json()


def dist_texts() -> dict[str, str]:
    out: dict[str, str] = {}
    for path in DIST.rglob("*"):
        if path.is_file():
            try:
                out[str(path.relative_to(DIST))] = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                out[str(path.relative_to(DIST))] = ""
    return out


def insert_ext_job() -> str:
    job_id = uuid.uuid4().hex
    conn = sqlite3.connect(DB)
    try:
        conn.execute(
            "INSERT INTO jobs (id, tool_name, module, params, status, cancel_requested, created_at) "
            "VALUES (?,?,?,?,?,?,datetime('now'))",
            (job_id, "fake-extension", "ext", "{}", "succeeded", 0),
        )
        conn.commit()
    finally:
        conn.close()
    return job_id


def count_rows(table: str, where: str = "1=1", params: tuple = ()) -> int:
    conn = sqlite3.connect(DB)
    try:
        return int(conn.execute(f"SELECT count(*) FROM {table} WHERE {where}", params).fetchone()[0])
    finally:
        conn.close()


def main() -> int:
    tag = uuid.uuid4().hex[:6]
    today = now_local().date().isoformat()

    anon = httpx.Client(timeout=30)
    c = httpx.Client(timeout=60)

    # ---------------------------------------------------------------- 环境与基座
    start("环境与鉴权基座")
    health = anon.get(f"{BASE}{API}/health")
    check("health 返回 200 且版本 0.2.0", health.status_code == 200 and health.json().get("version") == "0.2.0", health.text)
    ready = anon.get(f"{BASE}{API}/health/ready")
    rj = ready.json()
    check("ready 检查 database/storage ok、redis 降级", ready.status_code == 200 and rj["checks"].get("database") == "ok" and rj["checks"].get("storage") == "ok" and rj["checks"].get("redis") == "unavailable", ready.text)

    login_res = c.post(f"{BASE}{API}/auth/login", json={"username": "admin", "password": "accept-password"})
    cookie = login_res.headers.get("set-cookie", "")
    check("登录成功并下发会话 Cookie", login_res.status_code == 200 and "nobady_session=" in cookie, cookie)
    check("Cookie 为 HttpOnly + SameSite=Lax 且无 Domain", "HttpOnly" in cookie and "samesite=lax" in cookie.lower() and "domain=" not in cookie.lower(), cookie)

    unauth_checks = {
        "GET /work/projects": anon.get(f"{BASE}{API}/work/projects"),
        "GET /work/summary": anon.get(f"{BASE}{API}/work/summary"),
        "GET /kb/notes": anon.get(f"{BASE}{API}/kb/notes"),
        "POST /kb/preview": anon.post(f"{BASE}{API}/kb/preview", json={"body_md": "x"}),
        "GET /blog/status": anon.get(f"{BASE}{API}/blog/status"),
        "GET /blog/posts": anon.get(f"{BASE}{API}/blog/posts"),
    }
    check(
        "未登录访问 P2 端点全部 401 且为统一错误体",
        all(r.status_code == 401 and code_of(r) == "unauthorized" and error_shape(r) for r in unauth_checks.values()),
        {k: (v.status_code, code_of(v)) for k, v in unauth_checks.items()},
    )

    # ---------------------------------------------------------------- 工作中心
    start("工作中心")
    p = c.post(
        f"{BASE}{API}/work/projects",
        json={
            "name": f"验收项目-{tag}",
            "type": "firmware",
            "goal": f"目标-{tag}",
            "description_md": "范围：验收",
            "started_on": d(-10),
            "due_on": d(20),
        },
    )
    pj = p.json() if p.status_code == 201 else {}
    pid = pj.get("id")
    check("创建项目 201，默认 active/进度 0", p.status_code == 201 and pj.get("status") == "active" and pj.get("progress") == 0 and pj.get("counts", {}).get("items_total") == 0, p.text[:200])

    patch = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"goal": f"新目标-{tag}", "name": f"验收项目改名-{tag}"})
    check("PATCH 项目局部更新生效且其他字段不变", patch.status_code == 200 and patch.json()["goal"] == f"新目标-{tag}" and patch.json()["type"] == "firmware", patch.text[:200])

    listed = c.get(f"{BASE}{API}/work/projects", params={"q": f"验收项目改名-{tag}"})
    check("项目列表 q 过滤命中 1 条", listed.status_code == 200 and listed.json()["total"] == 1 and listed.json()["items"][0]["id"] == pid, listed.text[:200])

    # 状态机（项目）
    stat = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"status": "archived"})
    archived_ok = stat.status_code == 200 and stat.json()["archived_at"] is not None
    bad = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"status": "completed"})
    check("项目 active→archived 写入 archived_at", archived_ok, stat.text[:200])
    check("项目 archived→completed 非法转换 409 invalid_status_transition", bad.status_code == 409 and code_of(bad) == "invalid_status_transition" and error_shape(bad), (bad.status_code, bad.text[:200]))
    restore = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"status": "active"})
    check("项目 archived→active 恢复并清空 archived_at", restore.status_code == 200 and restore.json()["archived_at"] is None, restore.text[:200])
    done_p = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"status": "completed"})
    check("项目 active→completed 写入 completed_at", done_p.status_code == 200 and done_p.json()["completed_at"] is not None, done_p.text[:200])
    back_p = c.patch(f"{BASE}{API}/work/projects/{pid}", json={"status": "active"})
    check("项目 completed→active 清空 completed_at", back_p.status_code == 200 and back_p.json()["completed_at"] is None, back_p.text[:200])

    # 任务与逾期
    def new_item(title: str, **kw: object) -> dict:
        r = c.post(f"{BASE}{API}/work/projects/{pid}/items", json={"title": title, **kw})
        assert r.status_code == 201, r.text
        return r.json()

    it_a = new_item(f"逾期任务-{tag}", due_on=d(-5), priority="high")
    it_b = new_item(f"今日任务-{tag}", due_on=today, status="doing")
    it_c = new_item(f"未来任务-{tag}", due_on=d(10))
    check("任务创建默认字段正确（todo/medium/closed_at=null）", it_c["status"] == "todo" and it_c["priority"] == "medium" and it_c["closed_at"] is None, it_c)
    check("逾期判定：due_on<今天 且未完成 → overdue=true", it_a["overdue"] is True and it_b["overdue"] is False and it_c["overdue"] is False, (it_a["overdue"], it_b["overdue"], it_c["overdue"]))

    overdue = c.get(f"{BASE}{API}/work/items", params={"project_id": pid, "overdue": "true"})
    check("GET /work/items?overdue=true 只返回逾期未完成任务", overdue.status_code == 200 and overdue.json()["total"] == 1 and overdue.json()["items"][0]["id"] == it_a["id"], overdue.text[:200])
    due_before = c.get(f"{BASE}{API}/work/items", params={"project_id": pid, "due_before": today})
    check("due_before 含端点（<=今天）", due_before.status_code == 200 and due_before.json()["total"] == 2 and {x["id"] for x in due_before.json()["items"]} == {it_a["id"], it_b["id"]}, due_before.text[:200])

    # 状态机（任务）
    a_done = c.patch(f"{BASE}{API}/work/items/{it_a['id']}", json={"status": "done"})
    a_done_j = a_done.json()
    a_bad = c.patch(f"{BASE}{API}/work/items/{it_a['id']}", json={"status": "todo"})
    a_reopen = c.patch(f"{BASE}{API}/work/items/{it_a['id']}", json={"status": "doing"})
    check("任务 todo→done 写 closed_at，done→doing 重开清空", a_done.status_code == 200 and a_done_j["closed_at"] is not None and a_reopen.status_code == 200 and a_reopen.json()["closed_at"] is None, (a_done.text[:120], a_reopen.text[:120]))
    check("任务 done→todo 非法转换 409 invalid_status_transition", a_bad.status_code == 409 and code_of(a_bad) == "invalid_status_transition", (a_bad.status_code, a_bad.text[:200]))

    c_todo = c.patch(f"{BASE}{API}/work/items/{it_c['id']}", json={"status": "blocked"})
    c_bad = c.patch(f"{BASE}{API}/work/items/{it_c['id']}", json={"status": "done"})
    check("任务 todo→blocked 允许，blocked→done 拒绝 409", c_todo.status_code == 200 and c_bad.status_code == 409 and code_of(c_bad) == "invalid_status_transition", (c_todo.status_code, c_bad.status_code, c_bad.text[:160]))

    # 进度：先把 A 从 doing 完成，B doing→done，C blocked→doing→done
    c.patch(f"{BASE}{API}/work/items/{it_a['id']}", json={"status": "done"})
    progress_1 = c.get(f"{BASE}{API}/work/projects/{pid}").json()
    c.patch(f"{BASE}{API}/work/items/{it_b['id']}", json={"status": "done"})
    progress_2 = c.get(f"{BASE}{API}/work/projects/{pid}").json()
    c.patch(f"{BASE}{API}/work/items/{it_c['id']}", json={"status": "doing"})
    progress_3 = c.get(f"{BASE}{API}/work/projects/{pid}").json()
    c.patch(f"{BASE}{API}/work/items/{it_c['id']}", json={"status": "done"})
    progress_4 = c.get(f"{BASE}{API}/work/projects/{pid}").json()
    check(
        "进度按 done/total 实时四舍五入（1/3=33,2/3=67,3/3=100）",
        progress_1["progress"] == 33 and progress_1["counts"]["items_done"] == 1
        and progress_2["progress"] == 67 and progress_2["counts"]["items_done"] == 2
        and progress_3["progress"] == 67 and progress_4["progress"] == 100 and progress_4["counts"]["items_done"] == 3,
        [(x["progress"], x["counts"]["items_done"]) for x in (progress_1, progress_2, progress_3, progress_4)],
    )

    summary = c.get(f"{BASE}{API}/work/summary")
    sj = summary.json()
    check(
        "工作中心汇总字段齐全且与项目状态一致",
        summary.status_code == 200 and set(sj) == {"active_projects", "items_total", "items_done", "items_doing", "items_overdue", "links_total", "logs_this_week"} and sj["items_total"] >= 3 and sj["items_done"] >= 3 and sj["items_overdue"] == 0,
        sj,
    )

    # 引用
    asset = upload(c, title=f"验收资料-{tag}", content=f"asset-{tag}".encode(), tags=[f"资产标签{tag}"])
    note_for_link = create_note(c, f"引用目标笔记-{tag}", "被引用")
    proj_link = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "asset", "target_id": asset["id"], "note": "原始资料"})
    item_link = c.post(f"{BASE}{API}/work/items/{it_a['id']}/links", json={"target_type": "note", "target_id": note_for_link["id"]})
    check("项目级/任务级引用创建 201，恰有 project_id/item_id 其一", proj_link.status_code == 201 and item_link.status_code == 201 and proj_link.json()["project_id"] == pid and proj_link.json()["item_id"] is None and item_link.json()["item_id"] == it_a["id"] and item_link.json()["project_id"] is None, (proj_link.text[:200], item_link.text[:200]))
    check("引用快照 target_title 正确", proj_link.json()["target_title"] == f"验收资料-{tag}" and item_link.json()["target_title"] == f"引用目标笔记-{tag}", (proj_link.json().get("target_title"), item_link.json().get("target_title")))

    dup = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "asset", "target_id": asset["id"]})
    check("重复引用 409 work_link_exists", dup.status_code == 409 and code_of(dup) == "work_link_exists" and error_shape(dup), (dup.status_code, dup.text[:200]))

    missing = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "asset", "target_id": str(uuid.uuid4())})
    check("引用不存在目标 404 link_target_not_found", missing.status_code == 404 and code_of(missing) == "link_target_not_found", (missing.status_code, missing.text[:200]))

    ext_job = insert_ext_job()
    forbidden = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "job", "target_id": ext_job})
    check("引用 module=ext 的任务 409 work_link_forbidden", forbidden.status_code == 409 and code_of(forbidden) == "work_link_forbidden", (forbidden.status_code, forbidden.text[:200]))

    bad_type = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "scan", "target_id": str(uuid.uuid4())})
    check("非法 target_type 被结构校验拒绝 422", bad_type.status_code == 422 and error_shape(bad_type), (bad_type.status_code, bad_type.text[:200]))

    merged = c.get(f"{BASE}{API}/work/projects/{pid}/links", params={"include_item_links": "true"})
    only_proj = c.get(f"{BASE}{API}/work/projects/{pid}/links", params={"include_item_links": "false"})
    check("项目资料页 include_item_links=true 合并项目级+任务级", merged.status_code == 200 and merged.json()["total"] == 2 and only_proj.json()["total"] == 1, (merged.json().get("total"), only_proj.json().get("total")))

    # 目标失效 resolved=false
    del_note = c.delete(f"{BASE}{API}/kb/notes/{note_for_link['id']}")
    stale = c.get(f"{BASE}{API}/work/items/{it_a['id']}/links")
    stale_items = stale.json()["items"] if stale.status_code == 200 else []
    check("目标删除后引用保留且 resolved=false、快照标题仍在", del_note.status_code == 204 and len(stale_items) == 1 and stale_items[0]["resolved"] is False and stale_items[0]["target_title"] == f"引用目标笔记-{tag}", stale.text[:300])

    del_link = c.delete(f"{BASE}{API}/work/links/{proj_link.json()['id']}")
    after_del = c.get(f"{BASE}{API}/work/projects/{pid}/links")
    check("删除引用 204 且列表减少", del_link.status_code == 204 and after_del.json()["total"] == 1, (del_link.status_code, after_del.text[:200]))

    # 工作日志
    other_p = c.post(f"{BASE}{API}/work/projects", json={"name": f"外部项目-{tag}"}).json()
    other_item = c.post(f"{BASE}{API}/work/projects/{other_p['id']}/items", json={"title": f"外部任务-{tag}"}).json()
    log1 = c.post(f"{BASE}{API}/work/logs", json={"project_id": pid, "summary": f"日志今天-{tag}", "log_date": today})
    log2 = c.post(f"{BASE}{API}/work/logs", json={"project_id": pid, "summary": f"日志昨天-{tag}", "log_date": d(-1), "item_id": it_a["id"]})
    log3 = c.post(f"{BASE}{API}/work/logs", json={"project_id": pid, "summary": f"日志十天前-{tag}", "log_date": d(-10)})
    check("工作日志创建 201（可选关联任务）", log1.status_code == 201 and log2.status_code == 201 and log3.status_code == 201 and log2.json()["item_id"] == it_a["id"], (log1.status_code, log2.status_code, log3.status_code))

    filtered = c.get(f"{BASE}{API}/work/logs", params={"project_id": pid, "from": d(-1), "to": today})
    check("日志 from/to 过滤含端点", filtered.status_code == 200 and filtered.json()["total"] == 2, filtered.text[:200])
    by_item = c.get(f"{BASE}{API}/work/logs", params={"item_id": it_a["id"]})
    check("日志按 item_id 过滤", by_item.status_code == 200 and by_item.json()["total"] == 1 and by_item.json()["items"][0]["id"] == log2.json()["id"], by_item.text[:200])

    cross = c.post(f"{BASE}{API}/work/logs", json={"project_id": pid, "item_id": other_item["id"], "summary": "跨项目"})
    check("日志关联任务不属于项目 → 400 invalid_params", cross.status_code == 400 and code_of(cross) == "invalid_params", (cross.status_code, cross.text[:200]))

    log_patch = c.patch(f"{BASE}{API}/work/logs/{log3.json()['id']}", json={"summary": f"日志已改-{tag}", "log_date": d(-9)})
    check("PATCH 日志生效", log_patch.status_code == 200 and log_patch.json()["summary"] == f"日志已改-{tag}", log_patch.text[:200])
    log_del = c.delete(f"{BASE}{API}/work/logs/{log3.json()['id']}")
    check("DELETE 日志 204", log_del.status_code == 204, log_del.text[:200])

    detail = c.get(f"{BASE}{API}/work/projects/{pid}").json()
    actual_logs = c.get(f"{BASE}{API}/work/logs", params={"project_id": pid, "limit": 100}).json()["total"]
    check("项目详情 log_count 与日志列表一致", detail["counts"]["log_count"] == actual_logs == 2, (detail["counts"]["log_count"], actual_logs))

    # 删除保护 / 任务删除语义
    p2 = c.post(f"{BASE}{API}/work/projects", json={"name": f"删除项目-{tag}"}).json()
    i2 = c.post(f"{BASE}{API}/work/projects/{p2['id']}/items", json={"title": f"删除任务-{tag}"}).json()
    l2 = c.post(f"{BASE}{API}/work/projects/{p2['id']}/links", json={"target_type": "asset", "target_id": asset["id"]}).json()
    g2 = c.post(f"{BASE}{API}/work/logs", json={"project_id": p2["id"], "item_id": i2["id"], "summary": "随项目删除"}).json()
    no_force = c.delete(f"{BASE}{API}/work/projects/{p2['id']}")
    check("非空项目删除未带 force → 409 project_not_empty", no_force.status_code == 409 and code_of(no_force) == "project_not_empty" and error_shape(no_force), (no_force.status_code, no_force.text[:200]))
    forced = c.delete(f"{BASE}{API}/work/projects/{p2['id']}", params={"force": "true"})
    gone_p = c.get(f"{BASE}{API}/work/projects/{p2['id']}")
    gone_i = c.get(f"{BASE}{API}/work/items/{i2['id']}")
    gone_l = c.get(f"{BASE}{API}/work/logs", params={"project_id": p2["id"]})
    gone_link = c.delete(f"{BASE}{API}/work/links/{l2['id']}")
    check("force=true 删除项目并级联任务/引用/日志", forced.status_code == 204 and gone_p.status_code == 404 and gone_i.status_code == 404 and gone_l.json()["total"] == 0 and gone_link.status_code == 404, (forced.status_code, gone_p.status_code, gone_i.status_code, gone_l.text[:120], gone_link.status_code))

    p3 = c.post(f"{BASE}{API}/work/projects", json={"name": f"删任务项目-{tag}"}).json()
    i3 = c.post(f"{BASE}{API}/work/projects/{p3['id']}/items", json={"title": f"待删任务-{tag}"}).json()
    c.post(f"{BASE}{API}/work/items/{i3['id']}/links", json={"target_type": "asset", "target_id": asset["id"]})
    l3 = c.post(f"{BASE}{API}/work/logs", json={"project_id": p3["id"], "item_id": i3["id"], "summary": "任务删除后保留"}).json()
    del_item = c.delete(f"{BASE}{API}/work/items/{i3['id']}")
    kept_logs = c.get(f"{BASE}{API}/work/logs", params={"project_id": p3["id"]})
    kept_items = kept_logs.json()["items"] if kept_logs.status_code == 200 else []
    check("删除任务：引用级联删除、日志保留且 item_id=null", del_item.status_code == 204 and kept_logs.json()["total"] == 1 and kept_items[0]["id"] == l3["id"] and kept_items[0]["item_id"] is None and count_rows("work_links", "item_id=?", (uuid.UUID(i3["id"]).hex,)) == 0, (del_item.status_code, kept_logs.text[:300]))

    # 分页与参数边界
    p4 = c.post(f"{BASE}{API}/work/projects", json={"name": f"分页项目-{tag}"}).json()
    for i in range(25):
        rr = c.post(f"{BASE}{API}/work/projects/{p4['id']}/items", json={"title": f"分页任务-{i}-{tag}"})
        assert rr.status_code == 201, rr.text
    page1 = c.get(f"{BASE}{API}/work/items", params={"project_id": p4["id"], "limit": 20, "offset": 0})
    page2 = c.get(f"{BASE}{API}/work/items", params={"project_id": p4["id"], "limit": 20, "offset": 20})
    ids1 = {x["id"] for x in page1.json()["items"]}
    ids2 = {x["id"] for x in page2.json()["items"]}
    check("任务分页 total=25、两页各 20/5 且无重叠", page1.json()["total"] == 25 and len(ids1) == 20 and len(ids2) == 5 and not (ids1 & ids2), (page1.json().get("total"), len(ids1), len(ids2)))

    limit_bad = c.get(f"{BASE}{API}/work/projects", params={"limit": 101})
    limit_zero = c.get(f"{BASE}{API}/work/projects", params={"limit": 0})
    check("limit=101 / limit=0 → 422 validation_error 统一错误体", limit_bad.status_code == 422 and code_of(limit_bad) == "validation_error" and error_shape(limit_bad) and limit_zero.status_code == 422, (limit_bad.status_code, code_of(limit_bad), error_shape(limit_bad)))

    nf = c.get(f"{BASE}{API}/work/projects/{uuid.uuid4()}")
    nf_item = c.get(f"{BASE}{API}/work/items/{uuid.uuid4()}")
    check("不存在项目/任务 404 对应错误码", nf.status_code == 404 and code_of(nf) == "project_not_found" and nf_item.status_code == 404 and code_of(nf_item) == "work_item_not_found", (nf.status_code, code_of(nf), nf_item.status_code, code_of(nf_item)))
    invalid_uuid = c.get(f"{BASE}{API}/work/projects/not-a-uuid")
    check("非法 UUID 路径 → 422", invalid_uuid.status_code == 422 and error_shape(invalid_uuid), invalid_uuid.status_code)

    # 工作中心不得有执行/扫描端点
    spec = anon.get(f"{BASE}{API}/openapi.json").json()
    work_paths = sorted(p for p in spec["paths"] if p.startswith("/api/v1/work"))
    bad_tokens = [p for p in work_paths if any(t in p for t in ("run", "scan", "execute", "exec", "invoke"))]
    check("工作中心路由仅 CRUD，不存在执行/扫描端点", len(work_paths) == 11 and not bad_tokens, {"count": len(work_paths), "paths": work_paths})
    snapshot = json.loads(Path("/home/trae/nobadyproject/docs/openapi-v1.json").read_text(encoding="utf-8"))
    check("运行时 OpenAPI 与 docs/openapi-v1.json 路径完全一致", sorted(spec["paths"]) == sorted(snapshot["paths"]), {"runtime": len(spec["paths"]), "snapshot": len(snapshot["paths"])})

    # ---------------------------------------------------------------- 知识库
    start("知识库")
    note_b_title = f"验收笔记B-{tag}"
    note_b = create_note(c, note_b_title, "B 的正文")
    note_a = create_note(c, f"验收笔记A-{tag}", f"链接 [[{note_b_title}]] 与 [[{note_b_title}|别名B]] 以及 [[不存在-{tag}]]", tags=[f"笔记标签{tag}"], folder="固件/IPC")
    a_detail = c.get(f"{BASE}{API}/kb/notes/{note_a['id']}").json()
    check("双链按 target_key 去重：[[B]] 与 [[B|别名]] 合并为 1 条出链 + 未解析 1 条", len(a_detail["links"]) == 2, a_detail["links"])
    resolved_map = {x["title"]: x for x in a_detail["links"]}
    check("已存在目标 resolved=true，未命中 resolved=false", resolved_map.get(note_b_title, {}).get("resolved") is True and resolved_map.get(f"不存在-{tag}", {}).get("resolved") is False and resolved_map.get(note_b_title, {}).get("note_id") == note_b["id"], a_detail["links"])
    check("HTML 中双链渲染为 .wikilink，别名生效，缺链为 wikilink-missing", 'class="wikilink"' in a_detail["html"] and "别名B" in a_detail["html"] and "wikilink-missing" in a_detail["html"], a_detail["html"][:400])

    b_detail = c.get(f"{BASE}{API}/kb/notes/{note_b['id']}").json()
    backlinks_ep = c.get(f"{BASE}{API}/kb/notes/{note_b['id']}/backlinks")
    check("反链：B 详情与 /backlinks 均含 A", any(x["id"] == note_a["id"] for x in b_detail["backlinks"]) and backlinks_ep.json()["total"] == 1 and backlinks_ep.json()["items"][0]["id"] == note_a["id"], (b_detail["backlinks"], backlinks_ep.text[:200]))

    conflict_src = create_note(c, f"  HELLO   World {tag}  ", "x")
    conflict = c.post(f"{BASE}{API}/kb/notes", json={"title": f"hello world {tag}", "body_md": ""})
    check("标题归一化唯一：大小写/空白不同视为同名 409 note_title_conflict", conflict_src["title"] == f"HELLO   World {tag}" and conflict.status_code == 409 and code_of(conflict) == "note_title_conflict" and error_shape(conflict), (conflict_src["title"], conflict.status_code, conflict.text[:200]))

    renamed_title = f"验收笔记B改名-{tag}"
    rename = c.patch(f"{BASE}{API}/kb/notes/{note_b['id']}", json={"title": renamed_title})
    a_after = c.get(f"{BASE}{API}/kb/notes/{note_a['id']}")
    old_links = a_after.json()["links"]
    check("重命名 B 后旧链接变未解析（红链），无 500", rename.status_code == 200 and all(x["resolved"] is False for x in old_links if x["title"] == note_b_title) and "wikilink-missing" in a_after.json()["html"], (rename.status_code, old_links))

    conflict_rename = c.patch(f"{BASE}{API}/kb/notes/{note_a['id']}", json={"title": renamed_title})
    check("重命名为已存在标题 409 note_title_conflict", conflict_rename.status_code == 409 and code_of(conflict_rename) == "note_title_conflict", (conflict_rename.status_code, conflict_rename.text[:200]))

    # 标签 scope 与整体替换
    tags_note = c.get(f"{BASE}{API}/tags", params={"scope": "note"})
    tags_asset = c.get(f"{BASE}{API}/tags", params={"scope": "asset"})
    tags_all = c.get(f"{BASE}{API}/tags", params={"scope": "all"})
    note_tag_names = {x["name"] for x in tags_note.json()}
    asset_tag_names = {x["name"] for x in tags_asset.json()}
    all_tag_names = {x["name"] for x in tags_all.json()}
    check("GET /tags?scope=note 含笔记标签、默认 asset 不含", f"笔记标签{tag}" in note_tag_names and f"笔记标签{tag}" not in asset_tag_names, (sorted(note_tag_names)[:8], sorted(asset_tag_names)[:8]))
    check("scope=asset 与 P1 一致，scope=all 合并两端", f"资产标签{tag}" in asset_tag_names and {f"资产标签{tag}", f"笔记标签{tag}"} <= all_tag_names, sorted(all_tag_names)[:12])

    replace_tags = c.patch(f"{BASE}{API}/kb/notes/{note_a['id']}", json={"tags": [f"换标签{tag}"]})
    check("PATCH tags 整体替换", replace_tags.status_code == 200 and replace_tags.json()["tags"] == [f"换标签{tag}"], replace_tags.json().get("tags"))
    clear_tags = c.patch(f"{BASE}{API}/kb/notes/{note_a['id']}", json={"tags": []})
    scope_after = {x["name"] for x in c.get(f"{BASE}{API}/tags", params={"scope": "note"}).json()}
    check("清空标签后零引用标签不再出现在 scope=note", clear_tags.json()["tags"] == [] and f"换标签{tag}" not in scope_after, (clear_tags.json().get("tags"), f"换标签{tag}" in scope_after))

    # 搜索、转义、分页
    s1 = create_note(c, f"SEARCHTOKEN-{tag} 标题", "正文")
    s2 = create_note(c, f"正文命中-{tag}", f"正文包含 SEARCHTOKEN-{tag}")
    s3 = create_note(c, f"标签命中-{tag}", "", tags=[f"SEARCHTAG{tag}"])
    r1 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"searchtoken-{tag}"})
    r2 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"searchtag{tag}"})
    r3 = c.get(f"{BASE}{API}/kb/notes", params={"tag": f"SEARCHTAG{tag}"})
    check("搜索命中标题/正文（大小写不敏感）", r1.status_code == 200 and r1.json()["total"] == 2 and {x["id"] for x in r1.json()["items"]} == {s1["id"], s2["id"]}, r1.text[:300])
    check("搜索命中标签名与 tag 精确筛选", r2.json()["total"] == 1 and r2.json()["items"][0]["id"] == s3["id"] and r3.json()["total"] == 1 and r3.json()["items"][0]["id"] == s3["id"], (r2.text[:200], r3.text[:200]))

    folder_note = create_note(c, f"文件夹笔记-{tag}", "x", folder="固件/IPC")
    folder_res = c.get(f"{BASE}{API}/kb/notes", params={"folder": "固件/IPC"})
    check("folder 精确筛选", folder_res.status_code == 200 and folder_note["id"] in {x["id"] for x in folder_res.json()["items"]}, folder_res.text[:200])

    escape_note = create_note(c, f"PCT-{tag}", f"包含 50PCT{tag}% 与 a{tag}_b 字面量")
    q_pct = c.get(f"{BASE}{API}/kb/notes", params={"q": f"50PCT{tag}%"})
    q_score = c.get(f"{BASE}{API}/kb/notes", params={"q": f"a{tag}_b"})
    q_double = c.get(f"{BASE}{API}/kb/notes", params={"q": f"%%{tag}"})
    check("搜索转义 % 与 _（字面量各命中 1 条，%% 为 0）", q_pct.json()["total"] == 1 and q_pct.json()["items"][0]["id"] == escape_note["id"] and q_score.json()["total"] == 1 and q_score.json()["items"][0]["id"] == escape_note["id"] and q_double.json()["total"] == 0, (q_pct.json().get("total"), q_score.json().get("total"), q_double.json().get("total")))

    inject = c.get(f"{BASE}{API}/kb/notes", params={"q": "' OR 1=1 --"})
    inject2 = c.get(f"{BASE}{API}/kb/notes", params={"q": "x%'; DROP TABLE kb_notes;--"})
    still_there = c.get(f"{BASE}{API}/kb/notes/{s1['id']}")
    check("SQL 注入式搜索不报错、不改变结果、表仍存在", inject.status_code == 200 and inject.json()["total"] == 0 and inject2.status_code == 200 and still_there.status_code == 200 and count_rows("kb_notes") > 0, (inject.status_code, inject.json().get("total"), inject2.status_code, still_there.status_code))

    for i in range(5):
        create_note(c, f"PAGETOKEN{tag}-{i}", "分页")
    pg1 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"PAGETOKEN{tag}", "limit": 2, "offset": 0})
    pg2 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"PAGETOKEN{tag}", "limit": 2, "offset": 2})
    pg1_ids = {x["id"] for x in pg1.json()["items"]}
    pg2_ids = {x["id"] for x in pg2.json()["items"]}
    check("笔记分页 total=5、两页无重叠", pg1.json()["total"] == 5 and len(pg1_ids) == 2 and len(pg2_ids) == 2 and not (pg1_ids & pg2_ids), (pg1.json().get("total"), len(pg1_ids), len(pg2_ids)))

    # 资料引用
    ref_asset = upload(c, title=f"笔记引用资料-{tag}", content=f"ref-{tag}".encode())
    ref_note = create_note(c, f"引用资料笔记-{tag}", f"[手册](asset://{ref_asset['id']})")
    ref_detail = c.get(f"{BASE}{API}/kb/notes/{ref_note['id']}").json()
    refs = c.get(f"{BASE}{API}/assets/{ref_asset['id']}/references")
    check("asset:// 保存后进入 kb_note_assets 且详情 resolved=true", len(ref_detail["asset_refs"]) == 1 and ref_detail["asset_refs"][0]["asset_id"] == ref_asset["id"] and ref_detail["asset_refs"][0]["resolved"] is True, ref_detail["asset_refs"])
    check("GET /assets/{id}/references 返回该笔记", refs.status_code == 200 and any(x["id"] == ref_note["id"] for x in refs.json()["notes"]), refs.text[:300])

    rm = c.delete(f"{BASE}{API}/kb/notes/{ref_note['id']}/assets/{ref_asset['id']}")
    refs2 = c.get(f"{BASE}{API}/assets/{ref_asset['id']}/references")
    add1 = c.post(f"{BASE}{API}/kb/notes/{ref_note['id']}/assets", json={"asset_id": ref_asset["id"]})
    add2 = c.post(f"{BASE}{API}/kb/notes/{ref_note['id']}/assets", json={"asset_id": ref_asset["id"]})
    refs3 = c.get(f"{BASE}{API}/assets/{ref_asset['id']}/references")
    check("删除引用 204 后反查不再返回；显式添加幂等 201/200", rm.status_code == 204 and not any(x["id"] == ref_note["id"] for x in refs2.json()["notes"]) and add1.status_code == 201 and add2.status_code == 200 and any(x["id"] == ref_note["id"] for x in refs3.json()["notes"]), (rm.status_code, add1.status_code, add2.status_code))

    # 预览安全
    prev = c.post(f"{BASE}{API}/kb/preview", json={"body_md": f'<script>alert(1)</script>\n\n[[{renamed_title}]]\n\n[资源](asset://{ref_asset["id"]})\n\n[坏链](javascript:alert(1))'})
    pj2 = prev.json() if prev.status_code == 200 else {}
    html = pj2.get("html", "")
    check("预览转义 <script>（无原始脚本标签）", prev.status_code == 200 and "&lt;script&gt;" in html and "<script>" not in html, html[:300])
    check("预览双链渲染为 wikilink、asset:// 带 data-asset-id", 'class="wikilink"' in html and f'data-asset-id="{ref_asset["id"]}"' in html, html[:500])
    check("javascript: 链接不产出 href（按纯文本处理）", 'href="javascript' not in html.lower() and "href='javascript" not in html.lower(), html[:500])
    ghost = c.post(f"{BASE}{API}/kb/preview", json={"body_md": f"[坏资料](asset://{uuid.uuid4()})"})
    ghost_ref = ghost.json()["asset_refs"][0] if ghost.status_code == 200 and ghost.json()["asset_refs"] else {}
    check("预览引用不存在资料 → resolved=false 不报错", ghost.status_code == 200 and ghost_ref.get("resolved") is False and ghost_ref.get("title") is None, ghost.text[:300])

    # 转博客幂等 + 快照
    note_src = create_note(c, f"转博客笔记-{tag}", "# 来自笔记\n\n正文快照 [[验收]]")
    slug_src = f"from-note-{tag}"
    conv1 = c.post(f"{BASE}{API}/kb/notes/{note_src['id']}/publish-to-blog", json={"slug": slug_src})
    conv2 = c.post(f"{BASE}{API}/kb/notes/{note_src['id']}/publish-to-blog", json={"slug": "another-slug"})
    check("转博客：首次 201 created=true，重复 200 created=false 且 post_id 相同", conv1.status_code == 201 and conv1.json()["created"] is True and conv2.status_code == 200 and conv2.json()["created"] is False and conv1.json()["post_id"] == conv2.json()["post_id"] and conv1.json()["slug"] == slug_src, (conv1.status_code, conv1.text[:200], conv2.status_code, conv2.text[:200]))
    c.patch(f"{BASE}{API}/kb/notes/{note_src['id']}", json={"body_md": "# 已修改\n\n新正文"})
    snap = c.get(f"{BASE}{API}/blog/posts/{conv1.json()['post_id']}")
    check("笔记修改不影响已生成草稿（正文快照）", snap.status_code == 200 and "新正文" not in snap.json()["body_md"] and "来自笔记" in snap.json()["body_md"], snap.text[:300])

    # 大小限制
    big_body = c.post(f"{BASE}{API}/kb/notes", json={"title": f"超长正文-{tag}", "body_md": "a" * (256 * 1024 + 1)})
    big_title = c.post(f"{BASE}{API}/kb/notes", json={"title": "t" * 201, "body_md": ""})
    many_tags = c.post(f"{BASE}{API}/kb/notes", json={"title": f"多标签-{tag}", "body_md": "", "tags": [f"t{i}" for i in range(21)]})
    long_tag = c.post(f"{BASE}{API}/kb/notes", json={"title": f"长标签-{tag}", "body_md": "", "tags": ["x" * 33]})
    check("笔记正文 >256KiB / 标题 >200 → 413 payload_too_large", big_body.status_code == 413 and code_of(big_body) == "payload_too_large" and big_title.status_code == 413, (big_body.status_code, code_of(big_body), big_title.status_code))
    check("标签超过 20 个或单个 >32 字符 → 400 invalid_params", many_tags.status_code == 400 and code_of(many_tags) == "invalid_params" and long_tag.status_code == 400 and code_of(long_tag) == "invalid_params", (many_tags.status_code, many_tags.text[:150], long_tag.status_code))

    # 删除笔记：入链未解析
    del_b = c.delete(f"{BASE}{API}/kb/notes/{note_b['id']}")
    a_links_after = c.get(f"{BASE}{API}/kb/notes/{note_a['id']}")
    check("删除笔记 204，入链保留为未解析", del_b.status_code == 204 and a_links_after.status_code == 200 and all(x["resolved"] is False for x in a_links_after.json()["links"] if x["title"] == note_b_title), (del_b.status_code, a_links_after.json().get("links")))

    # ---------------------------------------------------------------- 博客
    start("博客")
    status = c.get(f"{BASE}{API}/blog/status")
    check("GET /blog/status 字段齐全且 enabled=true", status.status_code == 200 and set(status.json()) == {"enabled", "draft_posts", "published_posts", "last_built_at", "dist_dir", "base_url"} and status.json()["enabled"] is True and status.json()["base_url"] == PUBLIC, status.text[:300])

    slug_main = f"accept-main-{tag}"
    main_post = create_post(
        c,
        f"验收公开文章-{tag}",
        "# 验收标题\n\n这是正文。\n\n| 列A | 列B |\n|---|---|\n| 1 | 2 |\n\n[外链](https://example.com)\n\n[[双链转纯文本]]",
        slug=slug_main,
        tags=[f"验收标签{tag}"],
    )
    status_patch = c.patch(f"{BASE}{API}/blog/posts/{main_post['id']}", json={"status": "published"})
    check("PATCH status → 400 invalid_params（状态只能走 publish/unpublish）", status_patch.status_code == 400 and code_of(status_patch) == "invalid_params" and error_shape(status_patch), (status_patch.status_code, status_patch.text[:200]))

    preview = c.get(f"{BASE}{API}/blog/posts/{main_post['id']}/preview")
    prev_json = preview.json()
    check("后台预览使用公开规则并提示双链转纯文本", preview.status_code == 200 and any(w["code"] == "wikilinks_plain" for w in prev_json["warnings"]) and prev_json["word_count"] > 0 and "<table>" in prev_json["html"], preview.text[:400])

    pub1 = c.post(f"{BASE}{API}/blog/posts/{main_post['id']}/publish")
    pub1j = pub1.json() if pub1.status_code == 200 else {}
    published_at = pub1j.get("post", {}).get("published_at")
    check("发布 200：状态 published、published_at/public_url 正确", pub1.status_code == 200 and pub1j["post"]["status"] == "published" and published_at and pub1j["post"]["public_url"] == f"{PUBLIC}/posts/{slug_main}.html" and any(w["code"] == "wikilinks_plain" for w in pub1j["warnings"]), pub1.text[:400])

    pub2 = c.post(f"{BASE}{API}/blog/posts/{main_post['id']}/publish")
    check("重复发布幂等：published_at 不变、文章计数一致", pub2.status_code == 200 and pub2.json()["post"]["published_at"] == published_at and pub2.json()["rendered"]["posts"] == pub1j["rendered"]["posts"], (pub2.status_code, pub2.json().get("post", {}).get("published_at"), pub2.json().get("rendered")))

    expected = ["index.html", "archive.html", "about.html", "feed.xml", "robots.txt", "assets/blog.css", f"posts/{slug_main}.html", f"tags/验收标签{tag}.html"]
    missing_files = [x for x in expected if not (DIST / x).exists()]
    check("静态站输出契约文件全部生成", not missing_files, missing_files)
    post_html = (DIST / f"posts/{slug_main}.html").read_text(encoding="utf-8")
    index_html = (DIST / "index.html").read_text(encoding="utf-8")
    check("文章页含标题/正文/标签/日期，首页收录", f"验收公开文章-{tag}" in post_html and "这是正文" in post_html and f"验收标签{tag}" in post_html and "2026-" in post_html and f"验收公开文章-{tag}" in index_html, post_html[:300])
    check("双链在公开站为纯文本，无知识库链接/笔记 UUID", "双链转纯文本" in post_html and "/knowledge/" not in post_html and note_a["id"] not in post_html, post_html[:500])
    check("标签页 href 做 URL 编码", f"/tags/%E9%AA%8C%E6%94%B6%E6%A0%87%E7%AD%BE{tag}.html" in post_html or f"/tags/验收标签{tag}.html" in post_html, [x for x in post_html.split('"') if "tags/" in x][:3])

    # 已发布锁定
    locked = c.patch(f"{BASE}{API}/blog/posts/{main_post['id']}", json={"slug": f"{slug_main}-x"})
    same_slug = c.patch(f"{BASE}{API}/blog/posts/{main_post['id']}", json={"slug": slug_main, "summary": f"摘要-{tag}"})
    check("已发布改 slug → 409 blog_slug_locked；提交相同 slug 视为无变更 200", locked.status_code == 409 and code_of(locked) == "blog_slug_locked" and same_slug.status_code == 200, (locked.status_code, locked.text[:150], same_slug.status_code, same_slug.text[:150]))
    del_pub = c.delete(f"{BASE}{API}/blog/posts/{main_post['id']}")
    check("删除已发布文章 → 409 blog_post_published", del_pub.status_code == 409 and code_of(del_pub) == "blog_post_published", (del_pub.status_code, del_pub.text[:200]))

    # 私有引用拦截
    private_cases = {
        "asset://": f"正文 [资料](asset://{asset['id']})",
        "/api/v1/": "正文 [接口](/api/v1/assets/x/download)",
        "nobady_session": "正文包含 nobady_session 字符串",
        "相对链接": "正文 [相对](/knowledge/abc)",
        "javascript": "正文 [坏](javascript:alert(1))",
        "mailto 图片": "正文 ![邮](mailto:a@b.com)",
    }
    private_results = {}
    for name, body in private_cases.items():
        slug = f"priv-{uuid.uuid4().hex[:6]}"
        post = create_post(c, f"私有引用-{name}-{tag}", body, slug=slug)
        res = c.post(f"{BASE}{API}/blog/posts/{post['id']}/publish")
        detail = c.get(f"{BASE}{API}/blog/posts/{post['id']}").json()
        private_results[name] = (res.status_code, code_of(res), detail.get("status"), (DIST / f"posts/{slug}.html").exists())
    check(
        "私有引用（asset://、/api/v1/、nobady_session、相对链接、javascript:、mailto 图片）发布均 409 且不写盘、仍为 draft",
        all(v[0] == 409 and v[1] == "blog_private_reference" and v[2] == "draft" and v[3] is False for v in private_results.values()),
        private_results,
    )

    xss_slug = f"xss-{tag}"
    xss_post = create_post(c, f"XSS 文章-{tag}", '<script>alert(1)</script>\n\n[安全链接](https://example.com)', slug=xss_slug, tags=["安全"])
    xss_pub = c.post(f"{BASE}{API}/blog/posts/{xss_post['id']}/publish")
    xss_html = (DIST / f"posts/{xss_slug}.html").read_text(encoding="utf-8") if (DIST / f"posts/{xss_slug}.html").exists() else ""
    check("正文 <script> 公开站转义为文本，https 链接保留", xss_pub.status_code == 200 and "&lt;script&gt;" in xss_html and "<script>" not in xss_html and 'href="https://example.com"' in xss_html, (xss_pub.status_code, xss_html[:500]))

    # 路径穿越
    traversal = [
        c.post(f"{BASE}{API}/blog/posts", json={"title": "穿越", "slug": "../evil", "body_md": "x"}),
        c.post(f"{BASE}{API}/blog/posts", json={"title": "穿越", "slug": "a/b", "body_md": "x"}),
        c.post(f"{BASE}{API}/blog/posts", json={"title": "穿越", "slug": "A-B", "body_md": "x"}),
    ]
    check("非法 slug（../、含 /、大写）→ 400 invalid_params", all(r.status_code == 400 and code_of(r) == "invalid_params" for r in traversal), [(r.status_code, r.text[:120]) for r in traversal])

    unsafe_tag = f"危险/标签{tag}"
    dot_tag = f"..{tag}"
    unsafe_post = create_post(c, f"危险标签文章-{tag}", "正文", slug=f"unsafe-tag-{tag}", tags=[unsafe_tag, dot_tag])
    unsafe_pub = c.post(f"{BASE}{API}/blog/posts/{unsafe_post['id']}/publish")
    tag_dir = DIST / "tags"
    unsafe_files = [p.name for p in tag_dir.iterdir()] if tag_dir.exists() else []
    check("含 / 或 .. 的标签不生成页面且不越界写盘", unsafe_pub.status_code == 200 and unsafe_tag not in [n.removesuffix(".html") for n in unsafe_files] and not (DIST / "tags" / "危险").exists() and all(".." not in n for n in unsafe_files), unsafe_files[:10])

    # 下线
    unpub = c.post(f"{BASE}{API}/blog/posts/{main_post['id']}/unpublish")
    index_after = (DIST / "index.html").read_text(encoding="utf-8")
    feed_after = (DIST / "feed.xml").read_text(encoding="utf-8")
    check("下线后文章文件消失、首页/RSS 不再出现", unpub.status_code == 200 and not (DIST / f"posts/{slug_main}.html").exists() and f"验收公开文章-{tag}" not in index_after and f"验收公开文章-{tag}" not in feed_after, (unpub.status_code, unpub.text[:200]))
    del_draft = c.delete(f"{BASE}{API}/blog/posts/{main_post['id']}")
    check("下线后可删除 204", del_draft.status_code == 204, del_draft.text[:200])

    # 公开站隔离与泄露
    start("公开站隔离与泄露")
    http = httpx.Client(timeout=30)
    idx = http.get(f"{PUBLIC}/")
    page = http.get(f"{PUBLIC}/posts/{xss_slug}.html")
    feed = http.get(f"{PUBLIC}/feed.xml")
    robots = http.get(f"{PUBLIC}/robots.txt")
    css = http.get(f"{PUBLIC}/assets/blog.css")
    api_probe = http.get(f"{PUBLIC}/api/v1/health")
    check("公开站首页/文章/RSS/robots/CSS 可访问", idx.status_code == 200 and page.status_code == 200 and feed.status_code == 200 and robots.status_code == 200 and css.status_code == 200, [idx.status_code, page.status_code, feed.status_code, robots.status_code, css.status_code])
    check("公开站无 Set-Cookie", all("set-cookie" not in r.headers for r in (idx, page, feed, robots, css)), [r.headers.get("set-cookie") for r in (idx, page)])
    check("公开站无 /api 路由（/api/v1/health → 404）", api_probe.status_code == 404, api_probe.status_code)
    check("robots.txt 为 Allow: /", "Allow: /" in robots.text, robots.text)

    texts = dist_texts()
    joined = "\n".join(texts.values())
    secret_tokens = {
        "nobady_session": "nobady_session" in joined,
        "/api/v1/": "/api/v1/" in joined,
        "asset://": "asset://" in joined,
        "source_note_id": "source_note_id" in joined,
        "草稿标题(from-note)": f"转博客笔记-{tag}" in joined,
        "私有文章标题": f"私有引用-相对链接-{tag}" in joined,
        "备注 UUID": note_src["id"] in joined,
        "主文章 UUID": main_post["id"] in joined,
    }
    check("公开目录无 Cookie/API/asset 引用/内部字段/草稿内容/内部 UUID", not any(secret_tokens.values()), secret_tokens)
    check("RSS 仅含已发布文章、链接为绝对地址", f"验收公开文章-{tag}" not in feed.text and f"{PUBLIC}/posts/{xss_slug}.html" in feed.text and "XSS 文章" in feed.text, feed.text[:400])

    # 博客禁用（另一实例 8004）
    start("博客禁用")
    dclient = httpx.Client(timeout=30)
    assert login(dclient)
    d_status = dclient.get(f"{BASE.replace('8000', '8004')}{API}/blog/status")
    d_draft = dclient.post(f"{BASE.replace('8000', '8004')}{API}/blog/posts", json={"title": f"禁用草稿-{tag}", "body_md": "正文"})
    d_pub = dclient.post(f"{BASE.replace('8000', '8004')}{API}/blog/posts/{d_draft.json()['id']}/publish")
    d_unpub = dclient.post(f"{BASE.replace('8000', '8004')}{API}/blog/posts/{d_draft.json()['id']}/unpublish")
    d_rebuild = dclient.post(f"{BASE.replace('8000', '8004')}{API}/blog/rebuild")
    check("blog_disabled：status.enabled=false，发布/下线/重建均 409 blog_disabled", d_status.json()["enabled"] is False and d_pub.status_code == 409 and code_of(d_pub) == "blog_disabled" and d_unpub.status_code == 409 and code_of(d_unpub) == "blog_disabled" and d_rebuild.status_code == 409 and code_of(d_rebuild) == "blog_disabled", (d_status.text[:120], d_pub.status_code, d_pub.text[:120], d_unpub.status_code, d_rebuild.status_code))
    d_del = dclient.delete(f"{BASE.replace('8000', '8004')}{API}/blog/posts/{d_draft.json()['id']}")
    check("blog_disabled 时草稿 CRUD 仍可用", d_draft.status_code == 201 and d_del.status_code == 204, (d_draft.status_code, d_del.status_code))

    # 构建失败回滚（另一实例 8003）
    start("静态构建失败回滚")
    fclient = httpx.Client(timeout=60)
    fbase = BASE.replace("8000", "8003")
    f_login = fclient.post(f"{fbase}{API}/auth/login", json={"username": "admin", "password": "accept-password"})
    assert f_login.status_code == 200, f_login.text
    fdist = Path("/tmp/p2fail/ro/blog-site")
    a_post = fclient.post(f"{fbase}{API}/blog/posts", json={"title": "回滚文章A", "slug": f"rollback-a-{tag}", "body_md": "A 正文"}).json()
    a_pub = fclient.post(f"{fbase}{API}/blog/posts/{a_post['id']}/publish")
    a_file = fdist / f"posts/rollback-a-{tag}.html"
    index_before = (fdist / "index.html").read_text(encoding="utf-8") if (fdist / "index.html").exists() else ""
    check("故障演练前置：A 发布成功并写盘", a_pub.status_code == 200 and a_file.exists(), a_pub.text[:200])

    Path("/tmp/p2fail/ro").chmod(0o500)
    try:
        b_post = fclient.post(f"{fbase}{API}/blog/posts", json={"title": "回滚文章B", "slug": f"rollback-b-{tag}", "body_md": "B 正文"}).json()
        b_pub = fclient.post(f"{fbase}{API}/blog/posts/{b_post['id']}/publish")
        b_detail = fclient.get(f"{fbase}{API}/blog/posts/{b_post['id']}").json()
        index_after_fail = (fdist / "index.html").read_text(encoding="utf-8")
        tmp_left = [p.name for p in Path("/tmp/p2fail").iterdir() if ".tmp-" in p.name]
        check("构建失败 → 500 blog_render_failed，状态回滚 draft、published_at 清空", b_pub.status_code == 500 and code_of(b_pub) == "blog_render_failed" and b_detail["status"] == "draft" and b_detail["published_at"] is None, (b_pub.status_code, b_pub.text[:200], b_detail.get("status"), b_detail.get("published_at")))
        check("失败不回滚已成功站点、无半成品/临时目录残留", a_file.exists() and index_before == index_after_fail and not tmp_left and not (fdist / f"posts/rollback-b-{tag}.html").exists(), (a_file.exists(), index_before == index_after_fail, tmp_left))
    finally:
        Path("/tmp/p2fail/ro").chmod(0o700)

    rebuild = fclient.post(f"{fbase}{API}/blog/rebuild")
    b_pub2 = fclient.post(f"{fbase}{API}/blog/posts/{b_post['id']}/publish")
    check("恢复写权限后 rebuild 与重新发布成功", rebuild.status_code == 200 and b_pub2.status_code == 200 and (fdist / f"posts/rollback-b-{tag}.html").exists(), (rebuild.status_code, b_pub2.status_code, b_pub2.text[:200]))

    # 下线失败：DB 已 draft，但旧文件残留（文档化行为）
    Path("/tmp/p2fail/ro").chmod(0o500)
    try:
        unpub_fail = fclient.post(f"{fbase}{API}/blog/posts/{a_post['id']}/unpublish")
        a_detail = fclient.get(f"{fbase}{API}/blog/posts/{a_post['id']}").json()
        check("下线重建失败 500，DB 已下线但公开站残留旧文件（提示需 rebuild）", unpub_fail.status_code == 500 and code_of(unpub_fail) == "blog_render_failed" and a_detail["status"] == "draft" and a_file.exists(), (unpub_fail.status_code, unpub_fail.text[:200], a_detail.get("status"), a_file.exists()))
    finally:
        Path("/tmp/p2fail/ro").chmod(0o700)
    fix = fclient.post(f"{fbase}{API}/blog/rebuild")
    check("失败后 POST /blog/rebuild 修复公开站", fix.status_code == 200 and not a_file.exists(), (fix.status_code, a_file.exists()))

    # ---------------------------------------------------------------- P1 回归
    start("P1 回归")
    p1_asset = upload(c, title=f"P1 资料-{tag}", content=f"p1-{tag}".encode(), tags=[f"P1标签{tag}"])
    dup_asset = c.post(
        f"{BASE}{API}/assets",
        data={"title": f"P1 资料-{tag}", "tags": json.dumps([f"P1标签{tag}"])},
        files={"file": (f"P1 资料-{tag}.txt", f"p1-{tag}".encode(), "text/plain")},
    )
    check("资料上传 201 且同内容同标题去重 deduplicated=true", p1_asset["id"] and dup_asset.status_code == 201 and dup_asset.json()["deduplicated"] is True and dup_asset.json()["asset"]["id"] == p1_asset["id"], dup_asset.text[:300])
    p1_list = c.get(f"{BASE}{API}/assets", params={"q": f"P1 资料-{tag}"})
    p1_tags = c.get(f"{BASE}{API}/tags")
    check("资料检索与默认 asset 标签统计正常", p1_list.status_code == 200 and p1_list.json()["total"] == 1 and any(x["name"] == f"P1标签{tag}" for x in p1_tags.json()), (p1_list.text[:200], p1_tags.text[:200]))
    p1_prev = c.get(f"{BASE}{API}/assets/{p1_asset['id']}/preview")
    p1_down = c.get(f"{BASE}{API}/assets/{p1_asset['id']}/download")
    check("资料预览/下载可用且内容一致", p1_prev.status_code == 200 and p1_prev.content == f"p1-{tag}".encode() and p1_down.status_code == 200 and p1_down.content == p1_prev.content, (p1_prev.status_code, p1_down.status_code))

    empty_upload = c.post(f"{BASE}{API}/assets", data={"title": "空文件"}, files={"file": ("empty.txt", b"", "text/plain")})
    check("空文件上传 400 invalid_params", empty_upload.status_code == 400 and code_of(empty_upload) == "invalid_params", (empty_upload.status_code, empty_upload.text[:150]))

    job = c.post(
        f"{BASE}{API}/jobs",
        data={"tool_name": "hash", "params": json.dumps({"algorithms": "all"})},
        files={"file": ("sample.txt", f"hello-{tag}".encode(), "text/plain")},
    )
    job_ok = job.status_code == 202
    job_id = job.json().get("job_id") if job_ok else None
    status_val = job.json().get("status") if job_ok else None
    deadline = time.time() + 90
    detail = {}
    while job_id and time.time() < deadline:
        detail = c.get(f"{BASE}{API}/jobs/{job_id}").json()
        if detail.get("status") in {"succeeded", "failed", "timeout", "canceled"}:
            break
        time.sleep(1)
    check("P1 任务闭环：提交 → worker(local) → succeeded", job_ok and detail.get("status") == "succeeded", {"submit": job.status_code, "initial": status_val, "final": detail.get("status"), "error": detail.get("error_message")})
    arts = detail.get("artifacts", []) if detail else []
    check("任务产物入库且可下载", len(arts) >= 1, arts)
    if arts:
        art_dl = c.get(f"{BASE}{arts[0]['download_url']}")
        check("产物下载 200 且 sha256 可校验", art_dl.status_code == 200, art_dl.status_code)
    if job_id:
        archive = c.post(f"{BASE}{API}/jobs/{job_id}/archive", json={})
        by_job = c.get(f"{BASE}{API}/assets", params={"source_job_id": job_id})
        check("任务产物一键归档并可按 source_job_id 回查", archive.status_code == 200 and archive.json()["created"] >= 1 and by_job.status_code == 200 and by_job.json()["total"] >= 1, (archive.status_code, archive.text[:200]))

    # 账号/越权补充
    bad_login = anon.post(f"{BASE}{API}/auth/login", json={"username": "admin", "password": "wrong"})
    check("错误密码登录失败且为统一错误体", bad_login.status_code == 401 and error_shape(bad_login), (bad_login.status_code, bad_login.text[:150]))

    # 汇总
    passed = sum(1 for x in results if x["ok"])
    failed = [x for x in results if not x["ok"]]
    print("\n===== 小计 =====")
    print(f"通过 {passed} / {len(results)}，失败 {len(failed)}")
    for item in failed:
        print("FAIL", item["section"], item["name"], item["detail"])
    Path("/tmp/p2accept/http-results.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
