"""文案守卫：扫页面与菜单的可见文字，命中禁用词或开发用语就失败。

规则来自 docs/design/2026-12-15-工作台视觉重做与我的洞察.md 第四节：
会员可见文字只能是正式产品、创作者视角，不出现测试/开发用语。
"""

from __future__ import annotations

import html as html_lib
import re
from html.parser import HTMLParser

# 禁用词：测试/开发视角、内部实现名、技术路径与生硬术语。
BANNED_WORDS: tuple[str, ...] = (
    "原型",
    "假数据",
    "PROTOTYPE",
    "本机",
    "离线",
    "127.0.0.1",
    "样张",
    "文件路径",
    "Markdown",
    "gbrain",
    ".md",
    ".json",
    "EDL",
    "NG",
    "CTA",
    "rewrite",
    "p001",
    "字段",
    "域",
    "页",
    "占位",
    "待补",
)

_ASCII_WORD = re.compile(r"^[A-Za-z.0-9]+$")


def _pattern(word: str) -> re.Pattern[str]:
    if word.startswith("."):
        return re.compile(re.escape(word) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    if _ASCII_WORD.match(word):
        return re.compile(r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(re.escape(word))


_PATTERNS = tuple((word, _pattern(word)) for word in BANNED_WORDS)


class _Visible(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pieces: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in ("script", "style", "template"):
            self._skip += 1
            return
        for name, value in attrs:
            if name.lower() in ("title", "placeholder", "aria-label", "alt") and value:
                self.pieces.append(value)

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in ("script", "style", "template") and self._skip:
            self._skip -= 1

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.pieces.append(data)


def visible_text(page: str) -> str:
    """一页 HTML 里会员能看到的文字（含提示语用的 title / placeholder / aria-label / alt）。"""
    parser = _Visible()
    parser.feed(page)
    parser.close()
    return html_lib.unescape("\n".join(parser.pieces))


def banned_hits(text: str) -> list[str]:
    """一段文字里命中的禁用词（按出现顺序，去重）。"""
    hits: list[str] = []
    for word, pattern in _PATTERNS:
        if pattern.search(text) and word not in hits:
            hits.append(word)
    return hits


def assert_copy_clean(text: str, where: str) -> None:
    """可见文字里不许出现禁用词；命中就带着词与原句报错。"""
    hits = banned_hits(text)
    assert not hits, f"{where} 出现禁用词：{'、'.join(hits)}\n{text[:500]}"
