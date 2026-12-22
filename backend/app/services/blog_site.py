"""博客静态站构建：Jinja2 + markdown-it-py 渲染到独立目录（ADR-P2-6）。

输出契约见 P2 设计 §6.1：index / posts/<slug>.html / tags/<标签>.html /
archive.html / about.html / feed.xml / robots.txt / assets/blog.css。

构建策略：先渲染到临时目录，再整体替换正式目录；失败不留下半成品。
例外：正式目录是容器卷/绑定挂载点时，挂载点无法 rename、父目录通常不可写，
此时在卷内建临时目录并退化为「清空 + 搬入」（见 `_replace_contents`）。
"""

import asyncio
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.services import markdown

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates" / "blog"
STATIC_DIR = TEMPLATES_DIR
_build_lock = asyncio.Lock()
logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BuildResult:
    posts: int
    tags: int
    pages: int
    duration_ms: int


def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )


def last_built_at(settings: Settings) -> datetime | None:
    index = Path(settings.blog_dist_dir) / "index.html"
    if not index.exists():
        return None
    return datetime.fromtimestamp(index.stat().st_mtime, UTC)


def safe_tag_filename(name: str) -> str | None:
    """标签文件名用原始标签，但拒绝路径分隔符、``..`` 与控制字符。"""
    if not name or len(name) > 100:
        return None
    if name in {".", ".."} or ".." in name:
        return None
    if "/" in name or "\\" in name:
        return None
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return None
    return f"{name}.html"


def _tag_href(name: str) -> str | None:
    if safe_tag_filename(name) is None:
        return None
    return f"/tags/{quote(name)}.html"


def _date_label(value: datetime | None) -> str:
    if value is None:
        return ""
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(UTC).strftime("%Y-%m-%d")


def _month_label(value: datetime | None) -> str:
    if value is None:
        return "未发布"
    aware = value.replace(tzinfo=UTC) if value.tzinfo is None else value
    return aware.astimezone(UTC).strftime("%Y-%m")


def _write_file(root: Path, relative: str, content: str) -> None:
    target = (root / relative).resolve()
    root_resolved = root.resolve()
    if not str(target).startswith(str(root_resolved) + os.sep):
        raise RuntimeError(f"输出路径越界: {relative}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def _render_and_write(payload: dict[str, Any], dist_dir: Path) -> int:
    env = _environment()
    # 容器卷/绑定挂载点：不能 rename 挂载点，也不应在父目录（多为 root 只读）建临时目录
    mounted = dist_dir.exists() and os.path.ismount(dist_dir)
    if mounted:
        for stale in dist_dir.glob(".build-*"):
            shutil.rmtree(stale, ignore_errors=True)
        tmp_dir = dist_dir / f".build-{uuid.uuid4().hex}"
    else:
        tmp_dir = dist_dir.parent / f"{dist_dir.name}.tmp-{uuid.uuid4().hex}"
    tmp_dir.mkdir(parents=True, exist_ok=False)
    pages = 0
    try:
        templates = {
            "index.html": "index.html",
            "archive.html": "archive.html",
            "about.html": "about.html",
        }
        for filename, template in templates.items():
            if filename == "index.html":
                context = {"posts": payload["recent"], "site": payload["site"]}
            elif filename == "archive.html":
                context = {"groups": payload["archive"], "site": payload["site"]}
            else:
                context = {"about_html": payload["about_html"], "site": payload["site"]}
            _write_file(tmp_dir, filename, env.get_template(template).render(**context))
            pages += 1

        post_template = env.get_template("post.html")
        for post in payload["posts"]:
            _write_file(
                tmp_dir,
                f"posts/{post['slug']}.html",
                post_template.render(post=post, site=payload["site"]),
            )
            pages += 1

        tag_template = env.get_template("tag.html")
        for tag in payload["tags"]:
            _write_file(
                tmp_dir,
                f"tags/{tag['filename']}",
                tag_template.render(tag=tag, posts=tag["posts"], site=payload["site"]),
            )
            pages += 1

        _write_file(tmp_dir, "feed.xml", env.get_template("feed.xml").render(**payload))
        _write_file(tmp_dir, "robots.txt", "User-agent: *\nAllow: /\n")
        css = (STATIC_DIR / "blog.css").read_text(encoding="utf-8")
        _write_file(tmp_dir, "assets/blog.css", css)

        if mounted:
            _replace_contents(tmp_dir, dist_dir)
        else:
            _swap_into_place(tmp_dir, dist_dir)
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        raise
    return pages


def _replace_contents(tmp_dir: Path, dist_dir: Path) -> None:
    """挂载点场景下的替换：清空正式目录内容后把新产物搬入（非原子，秒级窗口）。

    挂载点本身无法被 rename（EBUSY），只能改内容；旧的 `.build-*` 残留跳过。
    """
    logger.info("静态站目录是挂载点，改用就地替换: %s", dist_dir)
    for entry in dist_dir.iterdir():
        if entry.name == tmp_dir.name or entry.name.startswith(".build-"):
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry)
        else:
            entry.unlink()
    for entry in tmp_dir.iterdir():
        entry.rename(dist_dir / entry.name)
    tmp_dir.rmdir()


def _swap_into_place(tmp_dir: Path, dist_dir: Path) -> None:
    dist_dir.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if dist_dir.exists():
        backup = dist_dir.parent / f"{dist_dir.name}.old-{uuid.uuid4().hex}"
        dist_dir.rename(backup)
    try:
        tmp_dir.rename(dist_dir)
    except Exception:
        if backup is not None and not dist_dir.exists():
            backup.rename(dist_dir)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


def _build_payload(rows: list[tuple[Any, list[str]]], settings: Settings) -> dict[str, Any]:
    base = settings.blog_base_url.strip().rstrip("/")
    posts: list[dict[str, Any]] = []
    tag_map: dict[str, list[dict[str, Any]]] = {}
    for post, tag_names in rows:
        url = f"{base}/posts/{post.slug}.html" if base else f"/posts/{post.slug}.html"
        summary = (post.summary or "").strip() or markdown.excerpt(post.body_md, 160)
        entry = {
            "title": post.title,
            "slug": post.slug,
            "url": url,
            "summary": summary,
            "content": Markup(markdown.render_markdown(post.body_md, mode="blog")),
            "tags": [{"name": name, "href": _tag_href(name)} for name in tag_names],
            "published_at": post.published_at,
            "date_label": _date_label(post.published_at),
            "pub_date": format_datetime(
                (post.published_at or post.updated_at).replace(tzinfo=UTC)
                if (post.published_at or post.updated_at).tzinfo is None
                else (post.published_at or post.updated_at)
            ),
            "month": _month_label(post.published_at),
            "word_count": markdown.word_count(post.body_md),
        }
        posts.append(entry)
        for name in tag_names:
            tag_map.setdefault(name, []).append(entry)

    tags: list[dict[str, Any]] = []
    for name in sorted(tag_map, key=lambda value: (-len(tag_map[value]), value)):
        filename = safe_tag_filename(name)
        if filename is None:
            continue
        tags.append(
            {
                "name": name,
                "filename": filename,
                "href": _tag_href(name),
                "count": len(tag_map[name]),
                "posts": tag_map[name],
            }
        )

    archive: list[dict[str, Any]] = []
    for post in posts:
        month = post["month"]
        if not archive or archive[-1]["label"] != month:
            archive.append({"label": month, "posts": []})
        archive[-1]["posts"].append(post)

    about = (settings.blog_about_md or "").strip()
    return {
        "site": {
            "title": settings.blog_site_title,
            "description": settings.blog_site_description,
            "author": settings.blog_author,
            "base_url": base,
        },
        "posts": posts,
        "recent": posts[:20],
        "tags": tags,
        "archive": archive,
        "about_html": Markup(
            markdown.render_markdown(about, mode="blog") if about else "<p>暂无介绍。</p>"
        ),
        "build_date": format_datetime(datetime.now(UTC)),
    }


async def build_site(session: AsyncSession, settings: Settings) -> BuildResult:
    """全量重建静态站（进程内互斥，单进程假设）。"""
    from app.services import blog

    started = time.perf_counter()
    async with _build_lock:
        rows = await blog.published_posts(session)
        payload = _build_payload(rows, settings)
        dist_dir = Path(settings.blog_dist_dir)
        pages = await asyncio.to_thread(_render_and_write, payload, dist_dir)
    duration_ms = int((time.perf_counter() - started) * 1000)
    return BuildResult(
        posts=len(payload["posts"]),
        tags=len(payload["tags"]),
        pages=pages,
        duration_ms=duration_ms,
    )
