"""Markdown 渲染：表格/代码块/转义/协议白名单/双链。"""

from app.services import markdown


def test_tables_and_code_blocks() -> None:
    html = markdown.render_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n\n```py\nprint(1)\n```\n")
    assert "<table>" in html
    assert 'class="language-py"' in html


def test_raw_html_is_escaped() -> None:
    html = markdown.render_markdown("<script>alert(1)</script>")
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_link_protocol_whitelist() -> None:
    html = markdown.render_markdown("[ok](https://example.com) [bad](javascript:alert(1))")
    assert 'href="https://example.com"' in html
    assert "javascript:" in html
    assert 'href="javascript:' not in html


def test_wikilink_and_asset_rendering() -> None:
    body = (
        "[[已存在]] [[已存在|别名]] [[不存在]] [手册](asset://0b1c0000-0000-4000-8000-000000000001)"
    )
    html = markdown.render_markdown(
        body, resolve=lambda title: "note-1" if title == "已存在" else None
    )
    assert 'class="wikilink"' in html
    assert ">别名</a>" in html
    assert "wikilink-missing" in html
    assert 'data-asset-id="0b1c0000-0000-4000-8000-000000000001"' in html
    assert html.count("</a>") == 4
    assert html.count("</span>") == 0


def test_blog_mode_turns_wikilinks_into_plain_text() -> None:
    html = markdown.render_markdown("查看 [[内部笔记]] 与 [[另一篇|别名]]", mode="blog")
    assert "内部笔记" in html
    assert "wikilink" not in html
    assert "/knowledge/" not in html


def test_extract_helpers() -> None:
    body = "[[A]] [[A|别名]] [[B]] [x](asset://0b1c0000-0000-4000-8000-000000000002)"
    assert markdown.extract_wikilinks(body) == [("A", None), ("A", "别名"), ("B", None)]
    ids = markdown.extract_asset_ids(body)
    assert [str(item) for item in ids] == ["0b1c0000-0000-4000-8000-000000000002"]
    assert markdown.word_count("**粗体** 与 `code`") == 7


def test_markdown_link_targets() -> None:
    targets = markdown.markdown_link_targets("[a](https://x.test) ![b](/local.png)")
    assert targets == [("https://x.test", False), ("/local.png", True)]
