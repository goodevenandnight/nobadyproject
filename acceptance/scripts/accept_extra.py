"""补充边界用例：超大输入、非法枚举、失效会话、空正文发布等。"""

import json
import uuid

import httpx

BASE = "http://127.0.0.1:8000"
API = "/api/v1"
results = []


def check(name, ok, detail=""):
    results.append({"name": name, "ok": bool(ok), "detail": detail})
    print(("PASS" if ok else "FAIL"), name, "" if ok else f":: {detail}")


def code(r):
    try:
        return r.json()["error"]["code"]
    except Exception:
        return None


def main():
    c = httpx.Client(timeout=120)
    assert c.post(f"{BASE}{API}/auth/login", json={"username": "admin", "password": "accept-password"}).status_code == 200

    p = c.post(f"{BASE}{API}/work/projects", json={"name": f"边界项目-{uuid.uuid4().hex[:6]}"})
    pid = p.json()["id"]

    r = c.post(f"{BASE}{API}/work/projects", json={"name": "x", "description_md": "a" * (32 * 1024 + 1)})
    check("项目说明 >32KiB → 413 payload_too_large", r.status_code == 413 and code(r) == "payload_too_large", (r.status_code, r.text[:140]))

    r = c.post(f"{BASE}{API}/work/logs", json={"project_id": pid, "summary": "x" * 4001})
    check("工作日志 >4000 字符 → 413 payload_too_large", r.status_code == 413 and code(r) == "payload_too_large", (r.status_code, r.text[:140]))

    r = c.post(f"{BASE}{API}/work/projects", json={"name": "x", "type": "not-a-type"})
    check("非法项目类型 → 422 validation_error", r.status_code == 422 and code(r) == "validation_error", (r.status_code, r.text[:140]))

    r = c.get(f"{BASE}{API}/work/projects", params={"offset": -1})
    check("offset=-1 → 422", r.status_code == 422 and code(r) == "validation_error", (r.status_code, r.text[:140]))

    r = c.get(f"{BASE}{API}/work/items", params={"status": "running"})
    check("非法任务状态筛选 → 422", r.status_code == 422, r.status_code)

    r = c.get(f"{BASE}{API}/tags", params={"scope": "unknown"})
    check("非法 tags scope → 422", r.status_code == 422, r.status_code)

    r = c.get(f"{BASE}{API}/kb/notes", params={"limit": 101})
    check("笔记 limit=101 → 422", r.status_code == 422, r.status_code)

    r = c.post(f"{BASE}{API}/kb/notes", json={"title": f"目录超长-{uuid.uuid4().hex[:5]}", "body_md": "", "folder": "f" * 256})
    check("笔记 folder >255 → 413", r.status_code == 413 and code(r) == "payload_too_large", (r.status_code, r.text[:140]))

    r = c.delete(f"{BASE}{API}/work/links/{uuid.uuid4()}")
    check("删除不存在引用 → 404 work_link_not_found", r.status_code == 404 and code(r) == "work_link_not_found", (r.status_code, r.text[:140]))

    r = c.post(f"{BASE}{API}/work/projects/{pid}/links", json={"target_type": "note", "target_id": str(uuid.uuid4())})
    check("引用不存在笔记 → 404 link_target_not_found", r.status_code == 404 and code(r) == "link_target_not_found", (r.status_code, r.text[:140]))

    bad_cookie = httpx.Client(timeout=30, cookies={"nobady_session": "forged-token"})
    r = bad_cookie.get(f"{BASE}{API}/work/projects")
    check("伪造/过期会话 Cookie → 401 unauthorized", r.status_code == 401 and code(r) == "unauthorized", (r.status_code, r.text[:140]))

    r = c.post(f"{BASE}{API}/work/projects/{pid}/run", json={})
    check("工作中心不存在 /run 执行端点（404/405）", r.status_code in (404, 405), r.status_code)

    big_body = c.post(f"{BASE}{API}/blog/posts", json={"title": "超长正文", "body_md": "a" * (256 * 1024 + 1)})
    check("博客正文 >256KiB → 413", big_body.status_code == 413 and code(big_body) == "payload_too_large", (big_body.status_code, big_body.text[:140]))

    big_summary = c.post(f"{BASE}{API}/blog/posts", json={"title": "超长摘要", "body_md": "x", "summary": "s" * 501})
    check("博客摘要 >500 → 413", big_summary.status_code == 413, (big_summary.status_code, big_summary.text[:140]))

    big_title = c.post(f"{BASE}{API}/blog/posts", json={"title": "t" * 201, "body_md": "x"})
    check("博客标题 >200 → 413", big_title.status_code == 413, (big_title.status_code, big_title.text[:140]))

    many_tags = c.post(f"{BASE}{API}/blog/posts", json={"title": "多标签文章", "body_md": "x", "tags": [f"t{i}" for i in range(21)]})
    check("博客标签 >20 → 400 invalid_params", many_tags.status_code == 400 and code(many_tags) == "invalid_params", (many_tags.status_code, many_tags.text[:140]))

    empty_body = c.post(f"{BASE}{API}/blog/posts", json={"title": f"空正文-{uuid.uuid4().hex[:5]}", "body_md": "   "})
    empty_pub = c.post(f"{BASE}{API}/blog/posts/{empty_body.json()['id']}/publish")
    check("空正文发布 → 400 invalid_params", empty_pub.status_code == 400 and code(empty_pub) == "invalid_params", (empty_pub.status_code, empty_pub.text[:140]))

    draft = c.post(f"{BASE}{API}/blog/posts", json={"title": f"未发布-{uuid.uuid4().hex[:5]}", "body_md": "正文"})
    unpub = c.post(f"{BASE}{API}/blog/posts/{draft.json()['id']}/unpublish")
    check("下线未发布文章 → 409 blog_post_not_published", unpub.status_code == 409 and code(unpub) == "blog_post_not_published", (unpub.status_code, unpub.text[:140]))

    slug_dup_1 = c.post(f"{BASE}{API}/blog/posts", json={"title": "slug1", "slug": f"dup-{uuid.uuid4().hex[:6]}", "body_md": "x"})
    slug_dup_2 = c.post(f"{BASE}{API}/blog/posts", json={"title": "slug2", "slug": slug_dup_1.json()["slug"], "body_md": "x"})
    check("slug 冲突 → 409 blog_slug_conflict", slug_dup_2.status_code == 409 and code(slug_dup_2) == "blog_slug_conflict", (slug_dup_2.status_code, slug_dup_2.text[:140]))

    passed = sum(1 for x in results if x["ok"])
    print(f"\n补充边界：通过 {passed}/{len(results)}")
    with open("/tmp/p2accept/extra-results.json", "w", encoding="utf-8") as fh:
        json.dump(results, fh, ensure_ascii=False, indent=2)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
