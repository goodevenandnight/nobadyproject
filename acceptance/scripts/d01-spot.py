"""D-01 修复后的定点回归：KB 搜索/分页/反链 + P1 上传/任务/产物/归档。"""

import json
import re
import time
import uuid

import httpx

BASE = "http://127.0.0.1:8000"
API = "/api/v1"
results = []


def check(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS" if ok else "FAIL"), name, "" if ok else f":: {detail}")


def main():
    tag = uuid.uuid4().hex[:6]
    c = httpx.Client(timeout=90)
    assert c.post(f"{BASE}{API}/auth/login", json={"username": "admin", "password": "accept-password"}).status_code == 200

    def note(title, body="", **kw):
        r = c.post(f"{BASE}{API}/kb/notes", json={"title": title, "body_md": body, **kw})
        assert r.status_code == 201, r.text
        return r.json()

    # 1) 同秒写入后的排序与分页
    created = [note(f"SPOT{tag}-{i}", f"搜索标记 SPOT{tag}") for i in range(5)]
    pages = []
    total = None
    for offset in (0, 2, 4):
        r = c.get(f"{BASE}{API}/kb/notes", params={"q": f"SPOT{tag}", "limit": 2, "offset": offset})
        assert r.status_code == 200, r.text
        body = r.json()
        total = body["total"]
        pages.extend(body["items"])
    ids = [x["id"] for x in pages]
    check("搜索分页 total=5、3 页取全 5 条且不重不漏", total == 5 and len(ids) == 5 and len(set(ids)) == 5 and set(ids) == {x["id"] for x in created}, (total, ids))
    check("前 2 页无重叠", not ({x["id"] for x in pages[:2]} & {x["id"] for x in pages[2:4]}))
    stamps = [x["updated_at"] for x in created]
    check("新建笔记时间戳为微秒精度（含 6 位小数）", all(re.search(r"\.\d{6}", s) for s in stamps), stamps[:2])

    # 2) 双链/反链
    b = note(f"SPOT反链B-{tag}", "B 正文")
    a = note(f"SPOT反链A-{tag}", f"引用 [[SPOT反链B-{tag}]]")
    a_detail = c.get(f"{BASE}{API}/kb/notes/{a['id']}").json()
    b_detail = c.get(f"{BASE}{API}/kb/notes/{b['id']}").json()
    check("双链解析与反链无回归", any(x["title"] == f"SPOT反链B-{tag}" and x["resolved"] for x in a_detail["links"]) and any(x["id"] == a["id"] for x in b_detail["backlinks"]), (a_detail["links"], b_detail["backlinks"]))

    # 3) 搜索转义
    esc = note(f"SPOT-PCT-{tag}", f"字面量 PCT{tag}% 与 a{tag}_b")
    q1 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"PCT{tag}%"}).json()
    q2 = c.get(f"{BASE}{API}/kb/notes", params={"q": f"a{tag}_b"}).json()
    check("搜索 % / _ 仍按字面量转义", q1["total"] == 1 and q1["items"][0]["id"] == esc["id"] and q2["total"] == 1, (q1.get("total"), q2.get("total")))

    # 4) P1：上传去重 + 预览/下载
    content = f"P1 spot {tag}".encode()
    up = c.post(f"{BASE}{API}/assets", data={"title": f"SPOT资料-{tag}", "tags": json.dumps([f"SPOT标签{tag}"])}, files={"file": ("spot.txt", content, "text/plain")})
    up2 = c.post(f"{BASE}{API}/assets", data={"title": f"SPOT资料-{tag}"}, files={"file": ("spot.txt", content, "text/plain")})
    asset = up.json()["asset"]
    check("资料上传 201、同内容同标题去重", up.status_code == 201 and up2.status_code == 201 and up2.json()["deduplicated"] is True and up2.json()["asset"]["id"] == asset["id"], (up.status_code, up2.text[:160]))
    prev = c.get(f"{BASE}{asset['preview_url']}")
    down = c.get(f"{BASE}{asset['download_url']}")
    check("资料预览/下载内容一致", prev.status_code == 200 and down.status_code == 200 and prev.content == content == down.content, (prev.status_code, down.status_code))

    # 5) P1：任务闭环 → 产物 → 归档
    job = c.post(f"{BASE}{API}/jobs", data={"tool_name": "hash", "params": json.dumps({"algorithms": "sha256"})}, files={"file": ("spot.txt", f"job {tag}".encode(), "text/plain")})
    job_id = job.json().get("job_id") if job.status_code == 202 else None
    detail = {}
    deadline = time.time() + 90
    while job_id and time.time() < deadline:
        detail = c.get(f"{BASE}{API}/jobs/{job_id}").json()
        if detail.get("status") in {"succeeded", "failed", "timeout", "canceled"}:
            break
        time.sleep(1)
    check("P1 任务提交→worker→succeeded", job.status_code == 202 and detail.get("status") == "succeeded", (job.status_code, detail.get("status"), detail.get("error_message")))
    arts = detail.get("artifacts", []) if detail else []
    check("任务产物可下载", len(arts) >= 1 and c.get(f"{BASE}{arts[0]['download_url']}").status_code == 200, arts)
    if job_id:
        arch = c.post(f"{BASE}{API}/jobs/{job_id}/archive", json={})
        back = c.get(f"{BASE}{API}/assets", params={"source_job_id": job_id})
        check("产物归档与 source_job_id 回查", arch.status_code == 200 and arch.json()["created"] >= 1 and back.status_code == 200 and back.json()["total"] >= 1, (arch.status_code, arch.text[:160]))

    passed = sum(1 for x in results if x["ok"])
    print(f"\n定点回归：通过 {passed}/{len(results)}")
    with open("/tmp/d01/spot-results.json", "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
