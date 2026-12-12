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
# 写成 /api/<分组>/<动作>，不带协议、不带域名、不带 ..、不带空白；严禁任何外部请求。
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
    return problems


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


# ---- 自包含的判定：页面不依赖这个目录之外的任何东西 ----
#
# 守的是「手滑引用了外部资源」——从 CDN 拉个脚本、样式里写了个网址——不是安全沙箱：页面是 MMB 自己渲染出来的。

# 这些标签一出现就不合格：它们的作用就是把别的文件或别的页面拽进来。
NEVER = frozenset({"link", "base", "iframe", "frame", "frameset", "object", "embed", "applet"})

# 装内容的标签：图片、音视频。它们的 src / poster 可以是 data: 地址，或者同一个目录里的文件名。
MEDIA = frozenset({"img", "image", "source", "video", "audio", "track", "input"})

# 这些属性一出现就是在引用别的资源。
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

# 脚本里除 fetch 外能发请求、能加载别的脚本的东西（一律禁止）。
NON_FETCH_NETWORK = re.compile(
    r"XMLHttpRequest|\bWebSocket\b|\bEventSource\b|sendBeacon|\brequire\s*\("
    r"|\bimport\s*[(\"']|\bimport\s+(?:[\w$]+|\{[^}]*\}|\*\s+as\s+[\w$]+)\s+from\s*[\"']"
)

# 脚本里的 fetch(...) 调用：没有声明「本地接口」时一律禁止；声明了也只放行首参是已声明的同源 /api/... 纯字面量（防拼接绕过）。
FETCH_CALL = re.compile(r"\bfetch\s*\(\s*(?:(['\"])([^'\"\n]+)\1(?=\s*[,)]))?")

# 脚本里写着的外部地址（引号后面的 http://… 或 //某域名/… 直到空白或引号为止）。
SCRIPT_ADDRESS = re.compile(r"[\"'`](?:https?:)?//[\w.-]+[^\s\"'`]*")

# 藏在地址里的脚本：javascript: 中间夹着空白或控制字符（java&#9;script:）也认得出来——比之前先把空白都去掉。
SCRIPT_URL = re.compile(r"^javascript:", re.IGNORECASE)

# 样式表里的 url(…)：取括号里的地址（到引号或右括号为止）。
CSS_URL = re.compile(r"url\(\s*(['\"]?)([^'\")}]*)", re.IGNORECASE)


def _inside(name: str) -> bool:
    """一个文件名是不是规规矩矩地待在这个目录里：不带协议、不带路径、不往上跑。
    文件名可以有汉字（会员的成片就叫「成片.mp4」），只是不能带斜杠、冒号和空白。"""
    return bool(name) and not name.startswith(".") and not re.search(r"[/\\:\s]", name)


class _Page(HTMLParser):
    """把一个页面走一遍，记下它引用了目录之外的什么。"""

    def __init__(
        self,
        siblings: frozenset[str],
        runtime: frozenset[str] = frozenset(),
        local_apis: frozenset[str] = frozenset(),
    ) -> None:
        super().__init__(convert_charrefs=True)
        self.siblings = siblings
        self.runtime = runtime
        self.local_apis = local_apis
        self.problems: list[str] = []
        self.in_style = 0
        self.in_script = 0
        self.charset = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.open(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        if tag == "style" and self.in_style:
            self.in_style -= 1
        elif tag == "script" and self.in_script:
            self.in_script -= 1

    def handle_data(self, data: str) -> None:
        if self.in_style:
            self.style(data)
        elif self.in_script:
            self.script(data)

    def open(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in NEVER:
            self.problems.append(f"页面里不能有 <{tag}>：样式和脚本都要写在这个文件里，别的东西不嵌进来。")
        if tag == "style":
            self.in_style += 1
        elif tag == "script":
            self.in_script += 1
        for name, raw in attrs:
            self.attribute(tag, name, raw or "")

    def attribute(self, tag: str, name: str, value: str) -> None:
        text = value.strip()
        if tag == "meta" and name == "charset":
            self.charset = text.lower().replace("_", "-") == "utf-8"
        if tag == "meta" and name == "http-equiv" and text.lower() == "refresh":
            self.problems.append("页面里有 <meta http-equiv=\"refresh\">：它会自动跳去别的地址。")
        if name == "style":
            self.style(text)
        if name.startswith("on"):
            self.problems.append(f"<{tag}> 带着事件属性 {name}：脚本只写在 <script> 里，不挂在事件属性上。")
        if name not in RESOURCE:
            return
        if not text.lower().startswith("data:") and SCRIPT_URL.match(re.sub(r"[\s\x00-\x20]", "", text)):
            self.problems.append(f"<{tag}> 的 {name} 是 javascript: 地址：它就是在执行脚本。")
        if tag == "a" and name == "href":
            return  # 超链接点了才跳走，不算页面引用的资源
        if tag == "use" and text.startswith("#"):
            return  # 引用的是页面里已有的图形
        if tag == "script" and name == "src" and text in self.runtime:
            return  # 提词器页的运行脚本：由工作台从 skill 目录端出来的同源本地文件，清单里已声明
        if text.startswith("data:") and tag in MEDIA:
            return  # 内联在页面里的图片、字体
        if tag in MEDIA and name in ("src", "srcset", "poster") and self.kept_here(text):
            return  # 内联不了的大件，放在同一个目录里
        self.problems.append(f"<{tag}> 的 {name} 引用了页面之外的东西：{text or '（空的）'}")

    def kept_here(self, text: str) -> bool:
        """这个引用是不是指向同一个目录里确实有的文件。"""
        candidates = [part.strip().split()[0] for part in text.split(",") if part.strip()] if (" " in text or "," in text) else [text]
        return bool(candidates) and all(_inside(one) and one in self.siblings for one in candidates)

    def style(self, text: str) -> None:
        if "@import" in text:
            self.problems.append("样式里有 @import：样式要全部写在这个文件里。")
        for found in CSS_URL.finditer(text):
            address = found.group(2).strip()
            if not address.lower().startswith("data:"):
                self.problems.append(f"样式里的 url({address}) 指向别的文件：图片要内联成 data: 地址。")
        if "http://" in text or "https://" in text:
            self.problems.append("样式里写着外部地址：页面的样子不能依赖网上的东西。")

    def script(self, text: str) -> None:
        found = NON_FETCH_NETWORK.search(text)
        if found:
            self.problems.append(f"脚本里有 {found.group(0).strip()}：页面不向任何地方发请求，也不加载别的脚本。")
        for matched in FETCH_CALL.finditer(text):
            target = matched.group(2)
            if target is not None and target in self.local_apis:
                continue
            self.problems.append("脚本里有 fetch(：页面不向任何地方发请求，也不加载别的脚本。")
            break
        address = SCRIPT_ADDRESS.search(text)
        if address:
            self.problems.append(f"脚本里写着外部地址 {address.group(0)[1:]}：页面不向任何地方发请求。")


def self_contained(
    html: str,
    siblings: Sequence[str] = (),
    runtime: Sequence[str] = (),
    local_apis: Sequence[str] = (),
) -> list[str]:
    """一个入口 HTML 是不是自包含的：返回不合的地方，空列表表示合格。

    合格的意思（AGENTS.md「交付物」一节）：样式只写在 <style> 或 style 属性里，脚本只写在 <script> 里
    （不带 src，也没有事件属性和 javascript: 地址）；不引用外部资源——图片可以内联成 data: 地址，确实内联不了的大件
    （成片视频）可以放在同一个目录里、用不带路径的文件名引用；脚本不向外部发请求、不加载别的脚本。
    siblings 是这个目录里已有的文件名。

    runtime 是清单里声明过的「运行资产」（``/assets/<skill 名>/<文件名>``）：提词器页要加载本机的
    WASM 脚本与模型，几十 MB 不复制进每份交付物，由工作台从 skill 目录端出来；只有声明过的同源文件放行，
    别的 <script src> 照样不合格。

    local_apis 是清单里声明过的「本地接口」（``/api/<分组>/<动作>``）：审查页可以把会员在网页上标的
    补剪/恢复条目通过同源本机工作台接口（如 ``/api/shencha/marks``）直接回写进工程目录；只放行清单声明过的
    同源 ``/api/...`` 字面量，任何外部地址或未声明接口照旧不合格。

    这是机械检查，拦的是手滑（从 CDN 拉个脚本、样式里写了个网址），不是安全沙箱——页面是 MMB 自己的代码
    把会员和 agent 写的字转义之后渲染出来的，这才是真正的保证。
    """
    problems: list[str] = []
    if not html.lstrip().lower().startswith("<!doctype html>"):
        problems.append("页面要以 <!DOCTYPE html> 开头。")
    allowed_apis = frozenset(item for item in local_apis if LOCAL_API_URL.match(item))
    page = _Page(frozenset(siblings), frozenset(runtime), allowed_apis)
    try:
        page.feed(html)
        page.close()
    except Exception as error:  # noqa: BLE001 —— 页面坏成什么样都要说清楚，不能甩一段解析器的报错出去
        return [*problems, f"页面不是一份读得出来的 HTML（{type(error).__name__}: {error}）。"]
    if not page.charset:
        problems.append("页面的 <head> 里要声明 <meta charset=\"utf-8\">，不然中文会乱码。")
    return [*problems, *page.problems]
