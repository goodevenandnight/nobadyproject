"""Markdown 渲染：知识库预览、博客预览与公开站共用同一实现（ADR-P2-9）。

安全基线：
- ``html=False``：原始 HTML 一律转义为文本；
- ``linkify=False``：不自动识别 URL；
- 链接/图片协议白名单：``http`` / ``https`` / ``mailto``（知识库额外允许 ``asset://``）。
"""

import html
import re
import uuid
from collections.abc import Callable
from functools import lru_cache
from typing import Any, Literal

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline

RenderMode = Literal["note", "blog"]

_UUID_PATTERN = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
WIKILINK_RE = re.compile(r"\[\[([^\[\]\n]{1,200}?)(?:\|([^\[\]\n]{1,200}?))?\]\]")
ASSET_URL_RE = re.compile(rf"asset://({_UUID_PATTERN})")
MARKDOWN_LINK_RE = re.compile(r"(!?)\[[^\]\n]*\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")

_ALLOWED_SCHEMES = {"http", "https", "mailto"}


def url_scheme(url: str) -> str:
    """返回 URL 的 scheme（小写）；相对路径/锚点返回空串。"""
    index = url.find(":")
    if index <= 0:
        return ""
    head = url[:index]
    if "/" in head or "?" in head or "#" in head:
        return ""
    return head.lower()


def _make_validate_link(mode: RenderMode) -> Callable[[str], bool]:
    def _validate(url: str) -> bool:
        if not url:
            return False
        scheme = url_scheme(url)
        if scheme in _ALLOWED_SCHEMES:
            return True
        if scheme == "asset":
            # 资料库引用只在知识库内渲染；博客预览/公开站按纯文本处理
            return mode == "note"
        return scheme == ""

    return _validate


def _wikilink_rule(state: StateInline, silent: bool) -> bool:
    """解析 ``[[标题]]`` / ``[[标题|别名]]``。"""
    src = state.src
    pos = state.pos
    if pos + 3 > state.posMax or src[pos] != "[" or src[pos + 1] != "[":
        return False
    close = src.find("]]", pos + 2)
    if close < 0 or close >= state.posMax:
        return False
    inner = src[pos + 2 : close]
    if not inner.strip() or "\n" in inner or "[[" in inner:
        return False
    title, _, alias = inner.partition("|")
    title = title.strip()
    label = alias.strip() or title
    if not title or len(title) > 200 or len(label) > 200:
        return False
    if not silent:
        token = state.push("wikilink", "", 0)
        token.content = title
        token.meta = {"title": title, "label": label}
    state.pos = close + 2
    return True


def _render_wikilink(
    self: Any, tokens: list[Any], idx: int, options: Any, env: dict[str, Any]
) -> str:
    token = tokens[idx]
    title = str(token.meta["title"])
    label = str(token.meta["label"])
    if env.get("mode") == "blog":
        # 博客对外只保留显示文字，不泄漏笔记标题语义与 UUID
        return html.escape(label)
    resolve: Callable[[str], str | None] | None = env.get("resolve")
    note_id = resolve(title) if resolve is not None else None
    if note_id:
        return f'<a class="wikilink" href="/knowledge/{note_id}">{html.escape(label)}</a>'
    return (
        f'<a class="wikilink wikilink-missing" href="#" '
        f'data-title="{html.escape(title)}">{html.escape(label)}</a>'
    )


def _link_open(self: Any, tokens: list[Any], idx: int, options: Any, env: dict[str, Any]) -> str:
    href = tokens[idx].attrGet("href") or ""
    if href.startswith("asset://"):
        match = ASSET_URL_RE.fullmatch(href)
        if env.get("mode") != "blog" and match is not None:
            return f'<a class="asset-ref" data-asset-id="{match.group(1)}" href="#">'
        return '<span class="asset-ref-plain">'
    return self.renderToken(tokens, idx, options, env)


def _link_close(self: Any, tokens: list[Any], idx: int, options: Any, env: dict[str, Any]) -> str:
    for pos in range(idx - 1, -1, -1):
        if tokens[pos].type == "link_open":
            href = tokens[pos].attrGet("href") or ""
            if href.startswith("asset://"):
                valid = ASSET_URL_RE.fullmatch(href) is not None
                return "</a>" if env.get("mode") != "blog" and valid else "</span>"
            break
    return self.renderToken(tokens, idx, options, env)


@lru_cache(maxsize=2)
def _renderer(mode: RenderMode) -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False})
    md.enable(["table", "strikethrough"])
    md.validateLink = _make_validate_link(mode)  # type: ignore[method-assign,assignment]
    md.inline.ruler.before("link", "wikilink", _wikilink_rule)
    md.add_render_rule("wikilink", _render_wikilink)
    md.add_render_rule("link_open", _link_open)
    md.add_render_rule("link_close", _link_close)
    return md


def render_markdown(
    body_md: str,
    *,
    mode: RenderMode = "note",
    resolve: Callable[[str], str | None] | None = None,
) -> str:
    env: dict[str, Any] = {"mode": mode, "resolve": resolve}
    return str(_renderer(mode).render(body_md or "", env)).strip()


def plain_text(body_md: str, *, mode: RenderMode = "note") -> str:
    """渲染后去标签，用于摘要与字数统计。"""
    rendered = render_markdown(body_md, mode=mode)
    stripped = re.sub(r"<[^>]+>", " ", rendered)
    return re.sub(r"\s+", " ", html.unescape(stripped)).strip()


def excerpt(body_md: str, limit: int = 280) -> str:
    return plain_text(body_md)[:limit]


def word_count(body_md: str) -> int:
    """去除 Markdown 标记后的非空白字符数（中文按字计）。"""
    rendered = render_markdown(body_md)
    stripped = re.sub(r"<[^>]+>", " ", rendered)
    return len(re.sub(r"\s+", "", html.unescape(stripped)))


def extract_wikilinks(body_md: str) -> list[tuple[str, str | None]]:
    result: list[tuple[str, str | None]] = []
    for match in WIKILINK_RE.finditer(body_md or ""):
        title = match.group(1).strip()
        alias = (match.group(2) or "").strip() or None
        if title:
            result.append((title, alias))
    return result


def extract_asset_ids(body_md: str) -> list[uuid.UUID]:
    seen: set[uuid.UUID] = set()
    result: list[uuid.UUID] = []
    for match in ASSET_URL_RE.finditer(body_md or ""):
        try:
            asset_id = uuid.UUID(match.group(1))
        except ValueError:
            continue
        if asset_id not in seen:
            seen.add(asset_id)
            result.append(asset_id)
    return result


def markdown_link_targets(text: str) -> list[tuple[str, bool]]:
    """返回正文中的链接目标与是否图片：[(target, is_image)]。"""
    return [
        (match.group(2), bool(match.group(1))) for match in MARKDOWN_LINK_RE.finditer(text or "")
    ]
