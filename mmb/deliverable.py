"""交付物：skill 做出来、交给工作台渲染的东西——一个目录，里面是一份清单和一个自包含的页面。

契约写在 AGENTS.md「交付物」一节，决策与取舍见 ADR-0011：
交付物放在会员家目录下的 `~/.mmb/deliverables/<skill 名>/<编号>-v<版本>/`——跟大脑一样在家目录下，
不进仓库克隆目录（那是 git 仓库，升级、卸载都不该动会员的东西）。大脑是事实源，交付物是渲染结果。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from html.parser import HTMLParser
from pathlib import Path

from . import atomic
from .links import show
from .manifest import SKILL_NAME

# 交付物在会员家目录下的位置。
ROOT = Path(".mmb") / "deliverables"

# 清单的文件名。
MANIFEST = "manifest.json"

# 清单里必须有的字段；另有一项可选的「摘要」。
REQUIRED = ("标题", "类型", "日期", "入口文件", "skill", "版本", "编号", "大脑页面")

# 日期写成 2026-12-11 的样子。
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 交付物的目录名、入口文件名：只用英文字母、数字、连字符、下划线和点——三种系统上都安全，放进网址里也不用转义。
SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# 「运行资产」的写法：工作台从 skill 目录端出来的同源本地文件（目前只有提词器页用）。
# 写成 /assets/<skill 名>/<文件名>，不带协议、不带 ..、不带空白；别的地址一律不算数。
RUNTIME_URL = re.compile(r"^/assets/[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")

# 「本地接口」的写法：工作台同源本地接口（目前只有审查页回写标记 /api/shencha/marks 用）。
# 写成 /api/<分组>/<动作>，不带协议、不带域名、不带 ..、不带空白。
LOCAL_API_URL = re.compile(r"^/api/[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")


class DeliverableError(Exception):
    """交付物写不进去：清单不合契约，或者页面不是自包含的。消息是给维护者和 agent 看的中文。"""


def folder(home: Path) -> Path:
    """全部交付物的目录。"""
    return home / ROOT


def place(home: Path, skill: str, name: str) -> Path:
    """一个交付物的目录：~/.mmb/deliverables/<skill 名>/<编号>-v<版本>/。"""
    return folder(home) / skill / name


def check_manifest(manifest: Mapping[str, object], name: str, skill: str) -> list[str]:
    """清单合不合契约：返回全部不合的地方，空列表表示合格。"""
    problems: list[str] = []
    if SKILL_NAME.match(skill) is None:
        problems.append(f"skill 名「{skill}」不对：要写成 mmb- 加拼音，例如 mmb-zhuizigao。")
    if SAFE_NAME.match(name) is None:
        problems.append(f"交付物的目录名「{name}」只能用英文字母、数字、连字符、下划线和点，并且以字母或数字开头。")
    for key in REQUIRED:
        if key not in manifest:
            problems.append(f"清单里缺了「{key}」。")
    if problems:
        return problems  # 缺字段的毛病先说清，下面逐项细查
    for key in ("标题", "类型", "编号"):
        value = manifest[key]
        if not isinstance(value, str) or not value.strip():
            problems.append(f"清单里的「{key}」应该是一句不为空的文字。")
    date = manifest["日期"]
    if not isinstance(date, str) or DATE.match(date) is None:
        problems.append(f"清单里的「日期」要写成 2026-12-11 的样子，现在是：{date!r}。")
    entry = manifest["入口文件"]
    if not isinstance(entry, str) or SAFE_NAME.match(entry) is None or not entry.endswith(".html"):
        problems.append(f"清单里的「入口文件」要是一个 .html 文件名（只写文件名，不带路径），现在是：{entry!r}。")
    version = manifest["版本"]
    if type(version) is not int or version < 1:
        problems.append(f"清单里的「版本」要是从 1 起的整数，现在是：{version!r}。")
    pages = manifest["大脑页面"]
    if not isinstance(pages, list) or not all(isinstance(page, str) for page in pages):
        problems.append("清单里的「大脑页面」应该是一个由路径组成的数组；没有关联的页面就写空数组 []。")
    runtime = manifest.get("运行资产")
    if runtime is not None:
        if not isinstance(runtime, list) or not all(isinstance(item, str) for item in runtime):
            problems.append("清单里的「运行资产」应该是一个由 /assets/<skill 名>/<文件名> 组成的数组；没有就整项不写。")
        else:
            bad = [item for item in runtime if RUNTIME_URL.match(item) is None]
            if bad:
                problems.append(
                    "清单里的「运行资产」只认工作台的同源本地文件，写成 /assets/<skill 名>/<文件名>"
                    f"（不带协议、路径、空白）；这几项不对：{'、'.join(bad)}。"
                )
    local_apis = manifest.get("本地接口")
    if local_apis is not None:
        if not isinstance(local_apis, list) or not all(isinstance(item, str) for item in local_apis):
            problems.append("清单里的「本地接口」应该是一个由 /api/<分组>/<动作> 组成的数组；没有就整项不写。")
        else:
            bad = [item for item in local_apis if LOCAL_API_URL.match(item) is None]
            if bad:
                problems.append(
                    "清单里的「本地接口」只认工作台的同源本地路径，写成 /api/<分组>/<动作>"
                    f"（不带协议、域名、..、空白）；这几项不对：{'、'.join(bad)}。"
                )
    if isinstance(manifest["编号"], str) and type(version) is int and version >= 1:
        wanted = f"{manifest['编号']}-v{version}"
        if name != wanted:
            problems.append(f"交付物的目录名要与清单对得上：目录叫「{name}」，清单说的却是「{wanted}」（目录名 = 编号-v版本）。")
    project = manifest.get("项目") if "项目" in manifest else None
    if "项目" in manifest and (not isinstance(project, str) or not project.strip()):
        problems.append("清单里的「项目」是可选字段；写的话要写项目编号，例如 p001。")
    return problems


def read_manifest(path: Path) -> dict[str, object]:
    """读一份交付物清单；旧的清单没有可选字段「项目」也照常读。

    读不出来、不是一份完好的 JSON 对象时抛 DeliverableError，消息是中文。
    """
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise DeliverableError(f"清单 {show(path)} 读不出来（{error.strerror or error}）。") from error
    except ValueError as error:
        raise DeliverableError(f"清单 {show(path)} 不是合法的 JSON（{error}）。") from error
    if not isinstance(loaded, dict):
        raise DeliverableError(f"清单 {show(path)} 的内容应该是一个对象。")
    return {str(key): value for key, value in loaded.items()}


def write(
    home: Path,
    skill: str,
    name: str,
    manifest: Mapping[str, object],
    html: str,
    files: Mapping[str, Path] | None = None,
) -> Path:
    """把一个交付物写到会员电脑上，返回它的目录。

    先照契约查一遍清单与页面，不过就不落盘（写进去一个缺胳膊少腿的，工作台会把它当成一个交付物列出来）。
    同一个目录已经有过东西时覆盖清单、入口页面与这次交来的随页文件——交付物是从大脑渲染出来的，大脑才是事实源。
    files 是随页的大件（内联不了的成片视频这一类）：文件名 → 这个文件此刻在会员电脑上的位置。文件名不带路径，
    页面里按文件名引用；由这里复制进交付物的目录（不整个读进内存），别自己往那个目录里放。重做一个已有的目录时，
    原先就在目录里的大件也算数。重做到一半失败（磁盘满了）可能留下新页面配旧清单、旧的大件也还在：重做一遍就一致了。
    """
    problems = check_manifest(manifest, name, skill)
    target = place(home, skill, name)
    carried = dict(files or {})
    runtime = manifest.get("运行资产")
    declared = [str(item) for item in runtime] if isinstance(runtime, list) else []
    raw_apis = manifest.get("本地接口")
    declared_apis = [str(item) for item in raw_apis] if isinstance(raw_apis, list) else []
    if not problems:
        entry = manifest["入口文件"]
        assert isinstance(entry, str)  # check_manifest 查过了
        for file_name, source in carried.items():
            if not _inside(file_name) or file_name.lower() in (entry.lower(), MANIFEST.lower()):
                problems.append(f"随页的文件「{file_name}」的名字不对：只能是不带路径的文件名，不能跟入口页面、清单重名（不分大小写）。")
            elif not source.is_file():
                problems.append(f"随页的文件「{file_name}」在这个位置找不到：{show(source)}。")
        if not problems:
            siblings = [child.name for child in target.iterdir()] if target.is_dir() else []
            problems += self_contained(html, [*siblings, *carried, entry], runtime=declared, local_apis=declared_apis)
    if problems:
        listed = "\n".join(f"  - {problem}" for problem in problems)
        raise DeliverableError(f"这个交付物不合契约，没有写进去：\n{listed}")
    try:
        target.mkdir(parents=True, exist_ok=True)
        atomic.write(target / str(manifest["入口文件"]), html.encode("utf-8"))
        for file_name, source in carried.items():
            atomic.copy(source, target / file_name)
        listing = json.dumps(dict(manifest), ensure_ascii=False, indent=2) + "\n"  # 清单最后写：有清单的目录才算一个交付物
        atomic.write(target / MANIFEST, listing.encode("utf-8"))
    except OSError as error:
        raise DeliverableError(f"交付物写不进 {show(target)}（{error.strerror or error}）。看看家目录是不是没有写入权限。") from error
    return target


# ---- 页面基本健康检查 ----
#
# 只保留真正防止生成坏页面的机械检查：文件要以 <!DOCTYPE html> 开头、声明 utf-8 编码、
# 不嵌入危险的 javascript: 伪协议或会自动跳走的 meta refresh。其它资源引用方式交给 skill 自己判断。

# 装内容的标签：图片、音视频。
MEDIA = frozenset({"img", "image", "source", "video", "audio", "track", "input"})

# 会带链接或路径的属性：用来拦截 javascript: 伪协议与相对路径穿越（..）。
RESOURCE = frozenset(
    {
        "src",
        "srcset",
        "poster",
        "data",
        "background",
        "action",
        "formaction",
        "codebase",
        "archive",
        "manifest",
        "longdesc",
        "ping",
        "href",
        "xlink:href",
    }
)

# 藏在地址里的脚本：javascript: 中间夹着空白或控制字符（java&#9;script:）也认得出来——比之前先把空白都去掉。
SCRIPT_URL = re.compile(r"^javascript:", re.IGNORECASE)

# 外部或非本地相对路径前缀：这些地址不按「本目录随页文件」做缺失或穿越检查。
NON_LOCAL_PREFIX = re.compile(r"^(?:https?:|//|/|data:|blob:|mailto:|tel:|#)", re.IGNORECASE)


def _inside(name: str) -> bool:
    """一个文件名是不是规规矩矩地待在这个目录里：不带协议、不带路径、不往上跑。
    文件名可以有汉字（会员的成片就叫「成片.mp4」），只是不能带斜杠、冒号和空白。"""
    return bool(name) and not name.startswith(".") and not re.search(r"[/\\:\s]", name)


def _has_traversal(address: str) -> bool:
    """相对路径里有没有向上穿越（.. 或反斜杠路径）。"""
    if not address or NON_LOCAL_PREFIX.match(address):
        return False
    parts = re.split(r"[/\\]", address)
    return ".." in parts


class _Page(HTMLParser):
    """把一个页面走一遍，只做基础健康检查（utf-8、防 javascript: 伪协议、防相对路径穿越、本地媒体文件存在性）。"""

    def __init__(self, siblings: frozenset[str]) -> None:
        super().__init__(convert_charrefs=True)
        self.siblings = siblings
        self.problems: list[str] = []
        self.charset = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open(tag, attrs)

    def open(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, raw in attrs:
            self.attribute(tag, name, raw or "")

    def attribute(self, tag: str, name: str, value: str) -> None:
        text = value.strip()
        if tag == "meta" and name == "charset":
            self.charset = text.lower().replace("_", "-") == "utf-8"
        if name not in RESOURCE:
            return
        if not text.lower().startswith("data:") and SCRIPT_URL.match(re.sub(r"[\s\x00-\x20]", "", text)):
            self.problems.append(f"<{tag}> 的 {name} 是 javascript: 地址：不能嵌入 javascript: 伪协议。")
            return
        if not text:
            return
        candidates = (
            [part.strip().split()[0] for part in text.split(",") if part.strip()]
            if name == "srcset"
            else [text]
        )
        for candidate in candidates:
            if _has_traversal(candidate):
                self.problems.append(f"<{tag}> 的 {name} 带着上级目录路径穿越：{candidate}")
                return
        if tag in MEDIA and name in ("src", "srcset", "poster"):
            local_only = [one for one in candidates if not NON_LOCAL_PREFIX.match(one)]
            if local_only and not all(_inside(one) and one in self.siblings for one in local_only):
                self.problems.append(f"<{tag}> 的 {name} 引用的本地文件不在交付物目录里：{text}")


def self_contained(
    html: str,
    siblings: Sequence[str] = (),
    runtime: Sequence[str] = (),
    local_apis: Sequence[str] = (),
) -> list[str]:
    """检查交付物入口 HTML 是否满足基础可用性：返回全部问题，空列表表示合格。

    检查范围：非空且以 ``<!DOCTYPE html>`` 开头、合法可解析的 HTML、声明 ``<meta charset="utf-8">``、
    不嵌入 ``javascript:`` 伪协议、本地资源不出现 ``..`` 路径穿越、本地随页媒体文件存在于目录中。
    外部样式/脚本/资源（``<link>``、``https://``、``@import``、``url(...)``）与页面脚本内的请求不再拦截。
    ``runtime`` 与 ``local_apis`` 参数保留向后兼容。
    """
    del runtime, local_apis  # 参数保留向后兼容
    problems: list[str] = []
    if not html.strip():
        problems.append("页面内容是空的，要以 <!DOCTYPE html> 开头。")
    elif not html.lstrip().lower().startswith("<!doctype html>"):
        problems.append("页面要以 <!DOCTYPE html> 开头。")
    page = _Page(frozenset(siblings))
    try:
        page.feed(html)
        page.close()
    except Exception as error:  # noqa: BLE001 —— 页面坏成什么样都要说清楚，不能甩一段解析器的报错出去
        return [*problems, f"页面不是一份读得出来的 HTML（{type(error).__name__}: {error}）。"]
    if not page.charset:
        problems.append("页面的 <head> 里要声明 <meta charset=\"utf-8\">，不然中文会乱码。")
    return [*problems, *page.problems]
