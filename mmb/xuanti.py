"""选题：结合会员的账号定位、对标档案与历史产出，把「下一条拍什么」整理成一张选题列表。

想选题本身是 agent 照 SKILL.md 与 references/ 里的规则做的——读大脑里拆过的对标视频、
自己做过的内容与账号定位，给出几条候选（标题、角度、理由、参考的对标）。这个脚本管确定性的那几步：

- 不带参数：把账号定位、对标档案、内容记录与已有选题摆给 agent，并说清接下来怎么做。
- ``--check 选题文件``：只核对不保存——标题、角度、对标、理由、状态都要有，状态是四格之一，
  参考的对标要在大脑里真的存在；顺带说清每条会关联到哪份拆解报告。
- ``--save 选题文件``：写进大脑 ``brain/xuanti/<编号>.md``（frontmatter 带状态），
  渲染「选题页」交付物（表格页：筛选、排序、搜索，点行进关联的拆解报告，勾选后导出可复制的指令），
  在工作日志留一条。同一个选题（同一个编号，或同一个标题）再保存时更新同一页，不另起页。
- ``--set-status 003=已拍``：会员把页面导出的指令粘回对话后，agent 用它回写状态；
  只改 frontmatter 的「状态」、正文的「当前状态」与时间线，再重新生成选题页。

状态四格：待定 → 采纳 → 已拍，或 待定 / 采纳 → 否决。页面不持有状态；状态只写在大脑页面里。
只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from . import brain, deliverable, theme, xiangmu
from .links import show
from .usage import Parser, entry_command

# 这个 skill 的名字；交付物按它分目录。
SKILL = "mmb-xuanti"

# 交付物清单里的「类型」：工作台按它把这一页分到「选题页」菜单。
KIND = "选题页"

# 选题在大脑里的目录（相对 ~/.mmb/brain/）。
DOMAIN = "xuanti"

# 选题的四种状态：跟规格书、设计稿的数据模型一致。
STATES = ("待定", "采纳", "已拍", "否决")

# 选题页固定一个编号；每保存或回写一次状态，版本加一，旧的一版一个字节不动。
SERIAL = "001"

# 工作日志里的「谁」：选题做完一趟，日志写「选题：……」。
LOG_ACTOR = "选题"

# 一条选题里各项的长度上限：超出的是 agent 写顺手了，拒绝并说清楚。
TITLE_LIMIT = 80
ANGLE_LIMIT = 300
REASON_LIMIT = 1200
TRACK_LIMIT = 80

# 不带参数时，内容记录与已有选题各摆这么多条（脑子里的记录多了，只看最近的）。
RECORDS_MAX = 12


class XuantiError(Exception):
    """选题读写出了问题。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Reference:
    """一条被参考的对标视频：大脑里的页面、标题、作者、平台与它拆解出来的报告。"""

    page: str  # 相对 ~/.mmb/ 的路径，例如 brain/duibiao/视频-douyin-7123.md
    title: str
    author: str
    platform_name: str
    content_id: str
    report: str  # 相对 ~/.mmb/ 的路径；还没出报告时是空字符串

    @property
    def file_name(self) -> str:
        """大脑页面的文件名，例如 视频-douyin-7123.md。"""
        return self.page.rsplit("/", 1)[-1]


@dataclass(frozen=True)
class Draft:
    """选题文件里的一条候选；校验通过、还没写进大脑。"""

    title: str
    angle: str
    reason: str
    status: str
    track: str
    references: tuple[Reference, ...]
    serial: str | None  # 写了「编号」就是改那一页；不写就是新建或按标题认领

    @property
    def reference_field(self) -> str:
        """写进 frontmatter 的「参考对标」：各条对标视频页面的路径，用「；」隔开。"""
        return "；".join(reference.page for reference in self.references)

    @property
    def report_field(self) -> str:
        """写进 frontmatter 的「关联报告」：各份拆解报告的路径，用「；」隔开。"""
        return "；".join(_unique([reference.report for reference in self.references if reference.report]))


@dataclass(frozen=True)
class Topic:
    """大脑里已经存着的一条选题（选题页就是照它们渲染出来的）。"""

    path: Path
    serial: str
    title: str
    angle: str
    reason: str
    status: str
    track: str
    references: tuple[Reference, ...]
    reports: tuple[str, ...]
    date: str
    updated: str


@dataclass(frozen=True)
class Saved:
    """一次保存或回写状态的结果。"""

    topics: tuple[Path, ...]
    page: Path
    version: int


# ---- 大脑里的选题页 ----


def folder(home: Path) -> Path:
    """选题住的目录：~/.mmb/brain/xuanti/。"""
    return brain.folder(home) / DOMAIN


def topic_pages(home: Path) -> list[Path]:
    """大脑里已有的选题页，按编号从小到大。文件名不是数字的页面不认（那是会员自己放的别的文件）。"""
    root = folder(home)
    if not root.is_dir():
        return []
    pages = [path for path in root.glob("*.md") if path.stem.isdigit()]
    return sorted(pages, key=lambda path: int(path.stem))


def next_serial(home: Path) -> str:
    """下一条选题的编号：现有最大的加一，至少从 001 起。"""
    numbers = [int(path.stem) for path in topic_pages(home)]
    return _serial_of(max(numbers, default=0) + 1)


def _serial_of(number: int) -> str:
    """编号一律写成三位数：1 → 001，工作台的指令与页面里都照它认。"""
    return f"{number:03d}"


def _split_field(value: str | None) -> tuple[str, ...]:
    """frontmatter 里用「；」隔开的路径。"""
    return tuple(part.strip() for part in (value or "").split("；") if part.strip())


def _duibiao_videos(home: Path) -> tuple[Reference, ...]:
    """大脑里的对标视频页面（拆解写的那批），新的在前。"""
    root = brain.folder(home) / "duibiao"
    if not root.is_dir():
        return ()
    pages = sorted(root.glob("视频-*.md"), key=lambda path: path.stat().st_mtime, reverse=True)
    return tuple(_reference_of(home, path) for path in pages)


def _reference_of(home: Path, path: Path) -> Reference:
    """把一个对标视频页面读成 Reference；页面读不出来也照文件名摆出来，不挡着选题。"""
    rel = f"brain/duibiao/{path.name}"
    return Reference(
        page=rel,
        title=brain.read_field(path, "标题") or path.stem,
        author=brain.read_field(path, "作者") or "",
        platform_name=brain.read_field(path, "平台名") or brain.read_field(path, "平台") or "内容平台",
        content_id=brain.read_field(path, "作品ID") or "",
        report=brain.read_field(path, "报告") or "",
    )


def _reference_from_path(home: Path, rel: str) -> Reference:
    """从 frontmatter 里记的路径还原一条参考；页面不在了就照文件名摆出来。"""
    path = home / ".mmb" / rel
    if path.is_file():
        return _reference_of(home, path)
    name = rel.rsplit("/", 1)[-1]
    return Reference(page=rel, title=name, author="", platform_name="内容平台", content_id="", report="")


def _resolve_reference(home: Path, raw: str, where: str) -> Reference:
    """把选题文件里的「对标」认成大脑里的一条对标视频：文件名、整条路径、作品 ID 或标题都行。"""
    text = " ".join(raw.split())
    if not text:
        raise XuantiError(f"{where}里的「对标」有一项是空的：要写大脑里拆过的对标视频。")
    videos = _duibiao_videos(home)
    if not videos:
        raise XuantiError(
            f"{where}里的「对标」指向了 {text}，但大脑里还没有拆解过的对标视频。"
            "先运行 /mmb-chaijie 拆一条，或者让会员给一条想学的链接；选题要参考真的拆过的视频。"
        )
    name = text.removeprefix("brain/duibiao/").removeprefix("duibiao/")
    matches = [
        video
        for video in videos
        if text == video.page or name == video.file_name or name == video.title or text == video.title
        or (video.content_id and text == video.content_id)
    ]
    if not matches:
        raise XuantiError(
            f"{where}里的「对标」找不到：{text}。"
            "写大脑里的对标视频文件名（不带参数运行本脚本会列出来）、作品 ID，或者它的标题。"
        )
    if len(matches) > 1:
        raise XuantiError(
            f"{where}里的「对标」{text} 对上了不止一条对标视频；改写文件名，例如 {matches[0].file_name}。"
        )
    return matches[0]


def load_drafts(path: Path, home: Path) -> tuple[Draft, ...]:
    """读选题文件并校验：标题、角度、对标、理由、状态都要有，状态是四格之一。"""
    path = path.expanduser()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise XuantiError(f"找不到选题文件：{show(path)}。") from error
    except UnicodeDecodeError as error:
        raise XuantiError(f"选题文件不是 UTF-8 编码，读不出来：{show(path)}。另存为 UTF-8 再试。") from error
    except OSError as error:
        raise XuantiError(f"选题文件读不出来（{show(path)}）：{error.strerror or error}。") from error
    try:
        loaded: Any = json.loads(text)
    except ValueError as error:
        raise XuantiError(f"选题文件不是合法的 JSON（{show(path)}）：{error}。") from error

    if isinstance(loaded, Mapping):
        raw_topics = loaded.get("选题")
        if not isinstance(raw_topics, list):
            raise XuantiError("选题文件要写成 {「选题」: [……]}：里面是一条一条的选题。")
    elif isinstance(loaded, list):
        raw_topics = loaded
    else:
        raise XuantiError("选题文件的内容应该是一个对象（{\"选题\": [……]}）或一个数组。")
    if not raw_topics:
        raise XuantiError("选题文件里一条选题都没有：至少写一条。")

    drafts: list[Draft] = []
    titles: dict[str, int] = {}
    serials: dict[str, int] = {}
    for number, item in enumerate(raw_topics, start=1):
        where = f"第 {number} 条选题"
        data = _object(item, where)
        title = _text(data, "标题", where, TITLE_LIMIT)
        if title in titles:
            raise XuantiError(f"{where}与第 {titles[title]} 条的标题一样（《{title}》）：同一个文件里不要写两遍同一个选题。")
        titles[title] = number
        angle = _text(data, "角度", where, ANGLE_LIMIT)
        reason = _text(data, "理由", where, REASON_LIMIT)
        track = _optional(data, "赛道", TRACK_LIMIT)
        status = _text(data, "状态", where, 20)
        if status not in STATES:
            raise XuantiError(f"{where}的「状态」只有四种：{'、'.join(STATES)}；收到的是「{status}」。")
        raw_refs = data.get("对标")
        if isinstance(raw_refs, str):
            raw_refs = [raw_refs]
        if not isinstance(raw_refs, list) or not raw_refs:
            raise XuantiError(f"{where}里缺了「对标」：要写至少一条大脑里拆过的对标视频。")
        references: list[Reference] = []
        for raw in raw_refs:
            if not isinstance(raw, str):
                raise XuantiError(f"{where}的「对标」要写对标视频的文件名、路径、作品 ID 或标题。")
            references.append(_resolve_reference(home, raw, where))
        serial_text = _optional(data, "编号", 20)
        serial: str | None = _serial(serial_text, where) if serial_text else None
        if serial is not None:
            if serial in serials:
                raise XuantiError(f"{where}与第 {serials[serial]} 条写的编号都是 {serial}：一个编号只能对应一条选题。")
            serials[serial] = number
        drafts.append(
            Draft(
                title=title,
                angle=angle,
                reason=reason,
                status=status,
                track=track,
                references=tuple(references),
                serial=serial,
            )
        )
    return tuple(drafts)


def _object(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise XuantiError(f"{where}应该是一个对象（{{……}}），不是一段字或一个数组。")
    return value


def _text(data: Mapping[str, object], key: str, where: str, limit: int) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise XuantiError(f"{where}里缺了「{key}」：要写一句不为空的文字。")
    text = " ".join(value.split())
    if len(text) > limit:
        raise XuantiError(f"{where}的「{key}」太长了（{len(text)} 字，上限 {limit}）：写短一点。")
    return text


def _optional(data: Mapping[str, object], key: str, limit: int) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise XuantiError(f"「{key}」要写一段文字。")
    text = " ".join(value.split())
    if len(text) > limit:
        raise XuantiError(f"「{key}」太长了（{len(text)} 字，上限 {limit}）：写短一点。")
    return text


def _serial(value: str, where: str) -> str:
    digits = value.strip()
    if not digits.isdigit():
        raise XuantiError(f"{where}的「编号」要写成数字，例如 1 或 003。")
    return _serial_of(int(digits))


def _unique(items: Sequence[str]) -> tuple[str, ...]:
    seen: dict[str, None] = {}
    for item in items:
        seen.setdefault(item, None)
    return tuple(seen)


# ---- 写大脑页面 ----


def _reference_label(reference: Reference) -> str:
    """一条参考对标的短标签：《标题》（平台，@作者）。"""
    label = f"《{reference.title}》（{reference.platform_name}"
    if reference.author:
        label += f"，@{reference.author}"
    return label + "）"


def _page_sections(draft: Draft) -> list[tuple[str, list[str]]]:
    """一页选题的当前结论：角度、理由、参考对标、当前状态。"""
    sources = []
    for reference in draft.references:
        line = f"{_reference_label(reference)}：{reference.page}"
        if reference.report:
            line += f"；报告：{reference.report}"
        sources.append(line)
    return [
        ("角度", [draft.angle]),
        ("理由", [draft.reason]),
        ("参考对标", sources),
        ("状态", [f"当前状态：{draft.status}"]),
    ]


def _new_page(home: Path, serial: str, draft: Draft) -> Path:
    path = folder(home) / f"{serial}.md"
    fields = {
        "页面": "选题",
        "编号": serial,
        "标题": draft.title,
        "角度": draft.angle,
        "理由": draft.reason,
        "状态": draft.status,
        "赛道": draft.track,
        "参考对标": draft.reference_field,
        "关联报告": draft.report_field,
        "日期": brain.today(),
        "更新": brain.today(),
    }
    text = brain.page(
        fields,
        f"选题：{draft.title}",
        "一条候选选题：角度、理由、参考的对标与当前状态都在下面。这里是它的当前结论，底部时间线只追加。",
        _page_sections(draft),
        [f"{brain.today()} {LOG_ACTOR}：列入选题《{draft.title}》，状态{draft.status}。"],
    )
    brain.write(path, text)
    return path


def _replace_section(text: str, heading: str, bullets: Sequence[str]) -> str:
    """把某个小节的当前结论换成新的；别的小节、会员手写的内容一个字节不动。"""
    lines = text.split("\n")
    block = [heading, "", *[f"- {bullet}" for bullet in bullets], ""]
    span = brain.section_span(lines, heading)
    if span is None:
        timeline = brain.section_span(lines, brain.TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        return "\n".join([*lines[:at], *block, *lines[at:]]).rstrip() + "\n"
    index, end = span
    return "\n".join([*lines[:index], *block, *lines[end:]]).rstrip() + "\n"


def _update_page(home: Path, path: Path, draft: Draft) -> None:
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise XuantiError(f"选题页面 {show(path)} 读不出来（{error.strerror or error}）。") from error
    if brain.frontmatter_span(text.split("\n")) is None:
        raise XuantiError(f"选题页面 {show(path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
    for key, value in (
        ("标题", draft.title),
        ("角度", draft.angle),
        ("理由", draft.reason),
        ("状态", draft.status),
        ("赛道", draft.track),
        ("参考对标", draft.reference_field),
        ("关联报告", draft.report_field),
        ("更新", brain.today()),
    ):
        text = brain.set_field(text, key, value)
    if brain.read_field(path, "日期") is None:
        text = brain.set_field(text, "日期", brain.today())
    for heading, bullets in _page_sections(draft):
        text = _replace_section(text, f"## {heading}", bullets)
    text = brain.append_timeline(
        text,
        f"{brain.today()} {LOG_ACTOR}：更新了选题《{draft.title}》，状态{draft.status}。",
    )
    brain.write(path, text)


def _locate(home: Path, draft: Draft) -> Path | None:
    """这条选题要更新哪一页：写了编号就认编号；没写就按标题认领已有的一页。"""
    root = folder(home)
    if draft.serial is not None:
        path = root / f"{draft.serial}.md"
        return path if path.is_file() else None
    matches = [path for path in topic_pages(home) if brain.read_field(path, "标题") == draft.title]
    if len(matches) > 1:
        raise XuantiError(
            f"大脑里有不止一条叫《{draft.title}》的选题；在选题文件里写「编号」指定改哪一条。"
        )
    return matches[0] if matches else None


def _page_manifest(topics: Sequence[Topic], version: int) -> dict[str, object]:
    """选题页这一版的清单。大脑页面列全部选题页；工作台按「类型」把它分到「选题页」菜单。"""
    return {
        "标题": f"选题列表（{len(topics)} 条）",
        "类型": KIND,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": SERIAL,
        "大脑页面": [f"brain/{DOMAIN}/{topic.serial}.md" for topic in topics],
        "摘要": _summary(topics),
    }


def _publish(home: Path, topics: Sequence[Topic], version: int) -> Path:
    """渲染并写出这一版选题页；返回交付物目录。"""
    return deliverable.write(home, SKILL, f"{SERIAL}-v{version}", _page_manifest(topics, version), render(topics, version))


def _attach_adopted(home: Path, pages: Sequence[tuple[Path, str]]) -> None:
    """状态是「采纳」或「已拍」的选题：保证有项目，并把选题页挂到项目上。"""
    for path, state in pages:
        if state not in xiangmu.ADOPTED_TOPIC_STATES:
            continue
        title = brain.read_field(path, "标题") or path.stem
        platform = brain.read_field(path, "平台") or ""
        try:
            project = xiangmu.ensure_for_topic(home, path.stem, title=title, platform=platform)
            rel = f"brain/{DOMAIN}/{path.name}"
            if brain.read_field(path, "项目") != project.serial:
                xiangmu.attach(home, project.serial, brain_page=rel)
        except xiangmu.XiangmuError as error:
            raise XuantiError(f"选题状态写好了，但项目没挂上：{error}") from error


def save(home: Path, drafts: Sequence[Draft]) -> Saved:
    """把选题写进大脑，再渲染一版选题页。先校验、再动笔；页面没出成也不丢大脑里的结论。"""
    if not brain.initialized(home):
        raise XuantiError(not_initialized())
    root = folder(home)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise XuantiError(f"选题目录建不出来（{show(root)}）：{error.strerror or error}。") from error

    # 先把「每条落在哪一页」都算清楚，再动笔：不写一半才发现有一条不合法。
    planned: list[tuple[Path, Draft, bool]] = []
    current = int(next_serial(home))
    taken: set[str] = {path.stem for path in topic_pages(home)}
    for draft in drafts:
        existing = _locate(home, draft)
        if existing is not None:
            current_status = brain.read_field(existing, "状态") or "待定"
            if draft.status != current_status:
                raise XuantiError(
                    f"《{draft.title}》已经有状态「{current_status}」：--save 不改已有选题的状态。\n"
                    f"要改状态，用 --set-status {existing.stem}={draft.status}（会员从选题页导出的指令就是这样）。"
                )
            planned.append((existing, draft, False))
            continue
        if draft.serial is not None:
            serial = draft.serial
        else:
            while _serial_of(current) in taken:
                current += 1
            serial = _serial_of(current)
            current += 1
        taken.add(serial)
        planned.append((root / f"{serial}.md", draft, True))

    for path, draft, is_new in planned:
        if is_new:
            _new_page(home, path.stem, draft)
        else:
            _update_page(home, path, draft)
    _attach_adopted(home, [(path, draft.status) for path, draft, _ in planned])

    topics = load_topics(home)
    version = next_version(home)
    try:
        placed = _publish(home, topics, version)
    except (deliverable.DeliverableError, OSError) as error:
        raise XuantiError(
            "大脑里的选题已经写好了，但给工作台看的选题页没生成出来。\n"
            f"  {error}\n"
            "排除以后重新运行一次 --save，选题页会出下一版；大脑里的结论不会丢。"
        ) from error
    try:
        brain.log(home, LOG_ACTOR, f"整理了 {len(topics)} 条选题，选题页第 {version} 版")
    except brain.BrainError:
        pass  # 留痕是顺手的一步，记不上不挡正事
    return Saved(topics=tuple(topic.path for topic in topics), page=placed / "index.html", version=version)


def set_status(home: Path, assignments: Sequence[tuple[str, str]]) -> Saved:
    """回写状态：只改 frontmatter 的「状态」、正文的「当前状态」与时间线，再重新生成选题页。"""
    if not assignments:
        raise XuantiError("回写状态要写成「编号=状态」，例如 --set-status 003=已拍。")
    root = folder(home)
    updates: list[tuple[Path, str, str]] = []
    for serial, state in assignments:
        path = root / f"{serial}.md"
        if not path.is_file():
            raise XuantiError(f"大脑里没有编号 {serial} 的选题：先不带参数运行本脚本看看有哪些编号。")
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as error:
            raise XuantiError(f"选题页面 {show(path)} 读不出来（{error.strerror or error}）。") from error
        if brain.frontmatter_span(text.split("\n")) is None:
            raise XuantiError(f"选题页面 {show(path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
        updates.append((path, serial, state))

    for path, serial, state in updates:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        text = brain.set_field(text, "状态", state)
        text = brain.set_field(text, "更新", brain.today())
        text = _replace_section(text, "## 状态", [f"当前状态：{state}"])
        text = brain.append_timeline(text, f"{brain.today()} {LOG_ACTOR}：把 {serial} 的状态改为{state}。")
        brain.write(path, text)
    _attach_adopted(home, [(path, state) for path, _, state in updates])

    topics = load_topics(home)
    version = next_version(home)
    try:
        placed = _publish(home, topics, version)
    except (deliverable.DeliverableError, OSError) as error:
        raise XuantiError(
            "状态已经写进大脑了，但选题页没重新生成出来。\n"
            f"  {error}\n"
            "排除以后再运行一次 --set-status，选题页会出下一版。"
        ) from error
    summary = "、".join(f"{serial}→{state}" for serial, state in assignments)
    try:
        brain.log(home, LOG_ACTOR, f"回写选题状态：{summary}，选题页第 {version} 版")
    except brain.BrainError:
        pass
    return Saved(topics=tuple(topic.path for topic in topics), page=placed / "index.html", version=version)


def load_topics(home: Path) -> tuple[Topic, ...]:
    """读大脑里的全部选题，按编号排序。读不出 frontmatter 的页面跳过，不挡着别的。"""
    topics: list[Topic] = []
    for path in topic_pages(home):
        title = brain.read_field(path, "标题")
        if title is None:
            continue
        references = tuple(
            _reference_from_path(home, rel) for rel in _split_field(brain.read_field(path, "参考对标"))
        )
        reports = _split_field(brain.read_field(path, "关联报告"))
        topics.append(
            Topic(
                path=path,
                serial=path.stem,
                title=title,
                angle=brain.read_field(path, "角度") or "",
                reason=brain.read_field(path, "理由") or "",
                status=brain.read_field(path, "状态") or "待定",
                track=brain.read_field(path, "赛道") or "",
                references=references,
                reports=reports,
                date=brain.read_field(path, "日期") or "",
                updated=brain.read_field(path, "更新") or "",
            )
        )
    return tuple(topics)


# ---- 交付物：选题页 ----


def next_version(home: Path) -> int:
    """选题页下一次存成第几版：同一份列表每保存或回写一次状态加一。"""
    root = deliverable.folder(home) / SKILL
    versions: list[int] = []
    if root.is_dir():
        for manifest_path in root.glob(f"{SERIAL}-v*/manifest.json"):
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get("版本"), int):
                versions.append(data["版本"])
    return max(versions, default=0) + 1


def _counts(topics: Sequence[Topic]) -> dict[str, int]:
    """各状态各几条。"""
    return {state: sum(1 for topic in topics if topic.status == state) for state in STATES}


def _summary(topics: Sequence[Topic]) -> str:
    counts = _counts(topics)
    return f"{len(topics)} 条选题：" + "、".join(f"{state} {counts[state]}" for state in STATES)


def _report_url(rel: str) -> str:
    """把大脑里记的交付物路径变成工作台的 /d/ 地址。"""
    if rel.startswith("deliverables/"):
        return "/d/" + rel[len("deliverables/") :]
    return ""


STYLE = """
body{background-color:var(--paper);color:var(--ink);font:15px/1.7 var(--body)}
main{max-width:1240px;margin:0 auto;padding:30px 28px 64px}
header{margin-bottom:18px}
.eyebrow{margin:0;color:var(--moss);font-family:var(--mono);font-size:11px;letter-spacing:.12em}
h1{margin:6px 0 8px;font-size:clamp(32px,3.6vw,44px);line-height:1.08}
.sub{margin:0;color:var(--muted);max-width:62em}
.bar{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin:18px 0 14px;padding:13px 15px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
.bar label{display:flex;gap:7px;align-items:center;font-size:13.5px;color:var(--muted);font-weight:600}
input[type=search],select,textarea{font:inherit;font-size:14px;color:var(--ink);background:var(--paper);border:1.5px solid var(--line-strong);border-radius:10px;padding:7px 11px}
input[type=search]{min-width:260px}
input[type=search]:focus,select:focus,textarea:focus{outline:2px solid var(--jade);outline-offset:1px;border-color:transparent}
#count{margin-left:auto;color:var(--muted);font-size:13px;font-family:var(--mono)}
.table-wrap{overflow:auto;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{padding:11px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
thead th{position:sticky;top:0;background:var(--ink);color:var(--cream);font-family:var(--mono);font-size:11px;letter-spacing:.07em;text-transform:uppercase;white-space:nowrap;z-index:1;border-bottom:2px solid var(--gold)}
th[data-sort]{cursor:pointer;user-select:none}
th[data-sort]::after{content:" ↕";color:rgba(244,239,223,.5)}
th[data-sort][data-dir=asc]::after{content:" ↑";color:var(--gold)}
th[data-sort][data-dir=desc]::after{content:" ↓";color:var(--gold)}
tbody tr{cursor:pointer}
tbody tr:hover{background:rgba(232,176,46,.09)}
tbody tr:last-child td{border-bottom:0}
.pick{width:36px;text-align:center}
.num{font-family:var(--mono);font-size:12.5px;font-variant-numeric:tabular-nums;color:var(--muted);white-space:nowrap}
.title{font-weight:700}
.angle{font-size:13.5px}
.reason{margin-top:3px;color:var(--muted);font-size:12.5px}
.src{margin:2px 0;font-size:13px}
a.report{color:var(--jade);text-decoration:none;margin-left:6px;white-space:nowrap;font-weight:600}
a.report:hover{text-decoration:underline}
a.report.disabled{color:var(--muted);pointer-events:none;text-decoration:none}
.badge{display:inline-block;border:1px solid currentColor;border-radius:999px;padding:1px 9px;font-family:var(--mono);font-size:11.5px;white-space:nowrap}
.s-draft{color:#8A6500;background:rgba(232,176,46,.16)}
.s-adopt{color:#1C5C56;background:rgba(43,122,114,.12)}
.s-shot{color:var(--moss-deep);background:rgba(78,106,28,.12)}
.s-reject{color:#963A16;background:rgba(212,90,44,.12)}
.actions{display:flex;flex-wrap:wrap;gap:9px;align-items:center;margin:16px 0;padding:13px 15px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
.actions .picked{margin-right:auto;color:var(--muted);font-size:14px}
.actions .picked b{font-family:var(--display);font-size:20px;color:var(--ink);margin:0 2px}
button{font:inherit;font-size:13.5px;line-height:1.4;padding:7px 13px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink);box-shadow:1.5px 1.5px 0 rgba(23,34,15,.14);cursor:pointer;transition:transform .14s ease,box-shadow .14s ease,background .14s ease}
button:hover{border-color:var(--ink);background:var(--faint);transform:translate(-1px,-1px);box-shadow:3px 3px 0 rgba(23,34,15,.16)}
button:disabled{opacity:.45;cursor:default;transform:none;box-shadow:none}
.out{margin:0 0 18px;padding:13px 15px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard)}
.out textarea{width:100%;min-height:52px;resize:vertical;font-family:var(--mono);font-size:13px}
.out .line{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-top:9px}
.hint{color:var(--muted);font-size:13px}
.empty{padding:30px;text-align:center;color:var(--muted);border:1.5px dashed var(--line-strong);border-radius:var(--radius);background:rgba(251,248,237,.55)}
.foot{margin-top:26px;padding-top:13px;border-top:1.5px dashed var(--line-strong);color:var(--muted);font-size:12.5px}
@media (max-width:760px){main{padding:20px 14px 48px}.bar #count{margin-left:0}input[type=search]{min-width:180px}.angle{min-width:190px}}
"""

SCRIPT_JS = """
(function () {
  var table = document.getElementById("topics");
  if (!table) { return; }
  var body = table.tBodies[0];
  var rows = Array.prototype.slice.call(body.rows);
  var search = document.getElementById("search");
  var filter = document.getElementById("status-filter");
  var count = document.getElementById("count");
  var picked = document.getElementById("picked");
  var out = document.getElementById("out");
  var instruction = document.getElementById("instruction");
  var hint = document.getElementById("hint");
  var copyButton = document.getElementById("copy-instruction");
  var order = {"待定":0,"采纳":1,"已拍":2,"否决":3};
  var live = location.protocol === "http:" || location.protocol === "https:";

  function read(row, name) { return row.getAttribute(name) || ""; }
  function apply() {
    var query = (search.value || "").toLowerCase().replace(/^\\s+|\\s+$/g, "");
    var state = filter.value;
    var shown = 0;
    rows.forEach(function (row) {
      var text = read(row, "data-search").toLowerCase();
      var ok = (!state || read(row, "data-status") === state) && (!query || text.indexOf(query) >= 0);
      row.hidden = !ok;
      if (ok) { shown += 1; }
      else {
        var hiddenBox = row.querySelector("input.pick-one");
        if (hiddenBox) { hiddenBox.checked = false; }
      }
    });
    count.textContent = "显示 " + shown + " / " + rows.length + " 条";
    refresh();
  }
  function selected() {
    var list = [];
    rows.forEach(function (row) {
      var box = row.querySelector("input.pick-one");
      if (box && box.checked && !row.hidden) { list.push(read(row, "data-serial")); }
    });
    return list;
  }
  function refresh() {
    var list = selected();
    picked.textContent = String(list.length);
    instruction.disabled = !list.length;
  }
  function legacyCopy(value) {
    try {
      instruction.value = value;
      instruction.disabled = false;
      instruction.select();
      var done = document.execCommand("copy");
      window.getSelection().removeAllRanges();
      return done;
    } catch (error) {
      return false;
    }
  }
  function copied() {
    var old = copyButton.textContent;
    copyButton.textContent = "已复制";
    copyButton.disabled = true;
    setTimeout(function () { copyButton.textContent = old; copyButton.disabled = false; }, 1400);
  }
  function copyInstruction() {
    var value = instruction.value || "";
    if (!value) { return; }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(value).then(copied, function () {
        if (legacyCopy(value)) { copied(); } else { hint.textContent = "复制不了：手动选中上面的指令再复制。"; }
      });
      return;
    }
    if (legacyCopy(value)) { copied(); } else { hint.textContent = "复制不了：手动选中上面的指令再复制。"; }
  }
  function exportFor(state) {
    var list = selected();
    if (!list.length) {
      hint.textContent = "先在左边勾选要领状态的选题。";
      out.hidden = false;
      instruction.value = "";
      instruction.disabled = true;
      return;
    }
    list.sort();
    instruction.disabled = false;
    instruction.value = "把 " + list.join("、") + " 设为" + state;
    out.hidden = false;
    hint.textContent = "复制这句粘回对话，我会把状态写回大脑，再重新生成这一版。";
    copyInstruction();
  }
  function sortBy(head) {
    var key = head.getAttribute("data-sort");
    var asc = head.getAttribute("data-dir") !== "asc";
    Array.prototype.forEach.call(document.querySelectorAll("th[data-sort]"), function (one) {
      if (one !== head) { one.removeAttribute("data-dir"); }
    });
    head.setAttribute("data-dir", asc ? "asc" : "desc");
    rows.sort(function (a, b) {
      var x, y;
      if (key === "status") {
        x = order[read(a, "data-status")] || 99;
        y = order[read(b, "data-status")] || 99;
      } else if (key === "serial") {
        x = parseInt(read(a, "data-serial"), 10) || 0;
        y = parseInt(read(b, "data-serial"), 10) || 0;
      } else {
        x = read(a, "data-" + key).toLowerCase();
        y = read(b, "data-" + key).toLowerCase();
      }
      if (x === y) { return 0; }
      var result = x > y ? 1 : -1;
      return asc ? result : -result;
    });
    rows.forEach(function (row) { body.appendChild(row); });
  }

  search.addEventListener("input", apply);
  filter.addEventListener("change", apply);
  document.getElementById("all").addEventListener("change", function (event) {
    rows.forEach(function (row) {
      if (!row.hidden) { row.querySelector("input.pick-one").checked = event.target.checked; }
    });
    refresh();
  });
  body.addEventListener("change", function (event) {
    if (event.target && event.target.classList && event.target.classList.contains("pick-one")) { refresh(); }
  });
  Array.prototype.forEach.call(document.querySelectorAll("button[data-action]"), function (button) {
    button.addEventListener("click", function () { exportFor(button.getAttribute("data-action")); });
  });
  copyButton.addEventListener("click", copyInstruction);
  Array.prototype.forEach.call(document.querySelectorAll("th[data-sort]"), function (head) {
    head.addEventListener("click", function () { sortBy(head); apply(); });
  });
  body.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    if (target.closest("input,button,a,label")) { return; }
    var row = target.closest("tr[data-report]");
    if (!row) { return; }
    var url = read(row, "data-report");
    if (!live) {
      hint.textContent = "要打开拆解报告，请在工作台里点这一行；直接双击打开时打不开别的交付物。";
      out.hidden = false;
      return;
    }
    window.open(url, "_blank", "noopener");
  });
  Array.prototype.forEach.call(document.querySelectorAll("a[data-report]"), function (link) {
    if (!live) { link.classList.add("disabled"); link.removeAttribute("href"); }
  });
  apply();
  refresh();
})();
"""


def _status_class(status: str) -> str:
    return {"待定": "s-draft", "采纳": "s-adopt", "已拍": "s-shot", "否决": "s-reject"}.get(status, "s-draft")


def _source_markup(reference: Reference) -> str:
    url = _report_url(reference.report)
    link = ""
    if url:
        link = (
            f'<a class="report" href="{escape(url, quote=True)}" target="_blank" rel="noopener" '
            f'data-report="{escape(url, quote=True)}">拆解报告</a>'
        )
    return f'<div class="src">{escape(_reference_label(reference))}{link}</div>'


def render(topics: Sequence[Topic], version: int) -> str:
    """把全部选题渲染成一页自包含的 HTML：表格、筛选、排序、搜索、勾选导出指令。"""
    today = brain.today()
    counts = _counts(topics)

    def e(value: str) -> str:
        return escape(value, quote=True)

    out = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<title>选题列表（第 {version} 版）</title>",
        f"<style>{theme.css(True)}{STYLE}</style>",
        "</head>",
        "<body>",
        '<header class="dlv-bar">'
        f'<div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">'
        "<b>Make Money Buddy</b><em>选题</em></div>"
        '<div class="spacer"></div>'
        f'<span class="meta">第 {version} 版 · {today}</span>'
        "</header>",
        "<main>",
        "<header>",
        f'<p class="eyebrow">选题 · 第 {version} 版 · {today}</p>',
        "<h1>选题列表</h1>",
        f'<p class="sub">共 {len(topics)} 条：'
        + "、".join(f"{state} {counts[state]}" for state in STATES)
        + "。点一行能打开关联的拆解报告（在新标签里打开）；勾选几条后导出指令，粘回对话，我会把状态写回大脑，再重新生成这一版。"
        "这里不记状态——状态只写在大脑里。</p>",
        "</header>",
        '<div class="bar">',
        '<label>状态 <select id="status-filter"><option value="">全部</option>'
        + "".join(f'<option value="{state}">{state}</option>' for state in STATES)
        + "</select></label>",
        '<label>搜索 <input id="search" type="search" placeholder="标题、角度、理由、对标……"></label>',
        '<span id="count"></span>',
        "</div>",
    ]
    if topics:
        out += [
            '<div class="table-wrap">',
            '<table id="topics">',
            "<thead><tr>",
            '<th class="pick"><input type="checkbox" id="all" aria-label="全选"></th>',
            '<th data-sort="serial">编号</th>',
            '<th data-sort="title">标题</th>',
            '<th data-sort="status">状态</th>',
            "<th>角度与理由</th>",
            '<th data-sort="source">来源对标</th>',
            '<th data-sort="date">日期</th>',
            "</tr></thead>",
            "<tbody>",
        ]
        for topic in topics:
            report_url = next(
                (_report_url(reference.report) for reference in topic.references if reference.report),
                "",
            )
            if not report_url and topic.reports:
                report_url = _report_url(topic.reports[0])
            sources = "".join(_source_markup(reference) for reference in topic.references) or "（没有参考对标）"
            source_text = " ".join(
                [topic.serial, topic.status, topic.title, topic.angle, topic.reason, topic.track]
                + [reference.title for reference in topic.references]
                + [reference.file_name for reference in topic.references]
            )
            out += [
                (
                    f'<tr data-serial="{e(topic.serial)}" data-title="{e(topic.title)}" '
                    f'data-status="{e(topic.status)}" data-date="{e(topic.date)}" '
                    f'data-source="{e(" ".join(reference.title for reference in topic.references))}" '
                    f'data-search="{e(source_text)}"'
                    + (f' data-report="{e(report_url)}"' if report_url else "")
                    + ">"
                ),
                f'<td class="pick"><input type="checkbox" class="pick-one" value="{e(topic.serial)}" aria-label="选择 {e(topic.serial)}"></td>',
                f'<td class="num">{e(topic.serial)}</td>',
                f'<td><span class="title">{e(topic.title)}</span></td>',
                f'<td><span class="badge {_status_class(topic.status)}">{e(topic.status)}</span></td>',
                f'<td><div class="angle">{e(topic.angle)}</div><div class="reason">理由：{e(topic.reason)}</div></td>',
                f"<td>{sources}</td>",
                f'<td class="num">{e(topic.date)}</td>',
                "</tr>",
            ]
        out += ["</tbody>", "</table>", "</div>"]
    else:
        out.append('<p class="empty">大脑里还没有选题。回到对话里说一句「帮我出几条选题」，AI 会照账号、对标与历史产出列出来。</p>')
    out += [
        '<div class="actions">',
        '<span class="picked">选中：<b id="picked">0</b> 条</span>',
        '<button type="button" data-action="采纳">导出「采纳」指令</button>',
        '<button type="button" data-action="已拍">导出「已拍」指令</button>',
        '<button type="button" data-action="否决">导出「否决」指令</button>',
        "</div>",
        '<div class="out" id="out" hidden>',
        '<textarea id="instruction" readonly rows="2" aria-label="给 AI 的指令"></textarea>',
        '<div class="line"><button type="button" id="copy-instruction">复制指令</button>'
        '<span class="hint" id="hint">例如：把 003 设为已拍 / 把 002 设为否决。</span></div>',
        "</div>",
        '<footer class="foot">',
        "这一版已经存在你的电脑上。状态改完，重开这一版就是最新的；"
        "各版都在工作台左边菜单的列表里（同一个编号下，新的在前）。",
        "</footer>",
        "</main>",
        f"<script>{SCRIPT_JS}</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(out) + "\n"


# ---- 不带参数：把出选题要用的材料摆出来 ----


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。"""
    return (
        "MMB 选题：大脑还没初始化——出选题要用到这位会员的账号定位与对标档案，现在还没有。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来出选题。\n"
        "现在不要出选题，也不要替他建大脑。"
    )


def _duibiao_lines(home: Path) -> list[str]:
    lines: list[str] = []
    for reference in _duibiao_videos(home):
        line = f"  - {reference.file_name}：{_reference_label(reference)}；报告 {reference.report or '（还没出）'}"
        lines.append(line)
    return lines


def _record_lines(home: Path) -> list[str]:
    root = brain.folder(home) / "shipin"
    if not root.is_dir():
        return []
    lines: list[str] = []
    pages = [page for page in sorted(root.glob("*.md"), reverse=True) if page.stem.isdigit()][:RECORDS_MAX]
    for page in pages:
        lines.append(
            f"  - {page.stem}《{brain.read_field(page, '标题') or page.stem}》：阶段 {brain.read_field(page, '阶段') or '没标'}"
        )
    return lines


def _topic_lines(home: Path) -> list[str]:
    lines: list[str] = []
    for topic in load_topics(home):
        references = "、".join(reference.file_name for reference in topic.references) or "（没有）"
        lines.append(f"  - {topic.serial}《{topic.title}》：状态 {topic.status}；参考对标 {references}；更新 {topic.updated or topic.date}")
    return lines


def brief(home: Path) -> str:
    """把大脑里跟选题有关的东西摆给 agent，并告诉他接下来怎么做。"""
    root = brain.folder(home)
    account = root / brain.ACCOUNT_PAGE
    parts = [
        "MMB 选题：出下一条拍什么之前，先把大脑里的材料摆出来。这些都是会员自己的资料，只在他的电脑上。",
        "",
        f"账号档案（{show(account)}）：",
        f"  定位：{brain.read_field(account, '定位') or '（还没写定位）'}",
        f"  品牌名：{brain.read_field(account, '品牌名') or '（还没写品牌名）'}",
        f"  平台：{brain.read_field(account, '平台') or '（还没写平台）'}",
        "",
        f"对标档案（{show(brain.folder(home) / 'duibiao')}/ 的拆解视频；选题要参考真的拆过的视频）：",
    ]
    parts += _duibiao_lines(home) or [
        "  （还没有拆解过的对标视频：先运行 /mmb-chaijie 拆一条，或者让会员给一条想学的链接。"
        "选题的「对标」要指向大脑里的对标视频。）"
    ]
    parts += ["", f"内容记录（{show(brain.folder(home) / 'shipin')}/；避免重复，从做过的里面找规律）："]
    parts += _record_lines(home) or ["  （大脑里还没有内容记录）"]
    parts += ["", f"已有的选题（{show(folder(home))}/；同一个编号或同一个标题再保存会更新同一页，不另起页）："]
    parts += _topic_lines(home) or ["  （还没有选题）"]
    parts += [
        "",
        "接下来（照 SKILL.md 与 references/topic-rules.md 做）：",
        "- 先读本 skill 目录里的 references/topic-rules.md：找对标的思路、选题的评分尺子与纪律。",
        "- 从对标拆解的「可复刻」、账号定位、历史内容与会员的痛点里，给出 3 到 5 条候选；"
        "每条都要有标题、角度、理由、参考的对标视频与状态（新出的写「待定」）。",
        "- 把候选写成一个 UTF-8 的 JSON 文件（格式见 SKILL.md），先运行本脚本 --check <选题文件>；"
        "它核对标题、角度、对标、理由、状态，并说清每条会关联哪份拆解报告。改到没问题，再 --save。",
        "- 会员在选题页里勾选后导出的指令（例如「把 003 设为已拍」）粘回来：照里面的编号与状态，"
        "运行本脚本 --set-status 003=已拍。",
    ]
    return "\n".join(parts)


# ---- 入口 ----


USAGE = (
    "用法：python3 xuanti.py                       开始出选题：把账号定位、对标档案、内容记录与已有选题摆出来\n"
    "      python3 xuanti.py --check 选题文件       只核对不保存：标题、角度、对标、理由、状态\n"
    "      python3 xuanti.py --save 选题文件        核对并保存：写大脑、出选题页、留工作日志\n"
    "      python3 xuanti.py --set-status 编号=状态  回写状态：把会员从选题页导出的指令落到大脑\n"
    "\n"
    "选项：\n"
    "  --set-status 编号=状态    可以重复写，例如 --set-status 003=已拍 --set-status 005=否决\n"
    "  -h, --help                看这份用法说明\n"
    "\n"
    "状态只有四种：待定、采纳、已拍、否决。选题文件是一份 UTF-8 的 JSON，格式见 SKILL.md。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """选题脚本的参数；写错参数时的提示也是中文的。一次只做一件事。"""
    parser = Parser(prog="python3 xuanti.py", usage_text=USAGE, entry="python3 xuanti.py")
    parser.add_argument("--check", metavar="选题文件", help="只核对不保存")
    parser.add_argument("--save", metavar="选题文件", help="核对并保存")
    parser.add_argument("--set-status", dest="assignments", action="append", metavar="编号=状态", default=None)
    args = parser.parse_args(argv)
    chosen = sum(1 for value in (args.check, args.save, args.assignments) if value)
    if chosen > 1:
        parser.error("--check、--save、--set-status 一次只能给一个。")
    return args


def _assignments(values: Sequence[str]) -> tuple[tuple[str, str], ...]:
    if not values:
        raise XuantiError("回写状态要写成「编号=状态」，例如 --set-status 003=已拍。")
    found: list[tuple[str, str]] = []
    for raw in values:
        left, separator, right = raw.partition("=")
        if not separator:
            raise XuantiError(f"回写状态要写成「编号=状态」，例如 --set-status 003=已拍；收到的是「{raw}」。")
        serial = left.strip()
        if not serial.isdigit():
            raise XuantiError(f"回写状态的编号要写成数字，例如 003；收到的是「{serial}」。")
        state = right.strip()
        if state not in STATES:
            raise XuantiError(f"状态只有四种：{'、'.join(STATES)}；收到的是「{state}」。")
        found.append((_serial_of(int(serial)), state))
    return tuple(found)


def check(home: Path, file: Path) -> str:
    """只核对：读选题文件，逐条说清状态与关联的报告，不写任何东西。"""
    drafts = load_drafts(file, home)
    lines = [f"核对通过：{len(drafts)} 条选题。这些都还没有写进大脑（--check 只核对）。"]
    for index, draft in enumerate(drafts, start=1):
        reports = [reference.report for reference in draft.references if reference.report]
        titles = "、".join(f"《{reference.title}》" for reference in draft.references)
        lines.append(
            f"  {index}. 《{draft.title}》· {draft.status} · 参考 {len(draft.references)} 条对标（{titles}）"
            + (f" · 报告 {'、'.join(reports)}" if reports else " · 这些对标还没有拆解报告")
        )
    if not 3 <= len(drafts) <= 5:
        lines += [
            "",
            f"提示：这一轮 {len(drafts)} 条。新出一轮建议 3 到 5 条候选；只改已有的一条时可以少于 3 条，"
            "一条都不改、只回写状态请用 --set-status。",
        ]
    lines += [
        "",
        "要保存就运行本脚本 --save <选题文件>：写进大脑的 brain/xuanti/，并生成工作台里的「选题页」。",
    ]
    return "\n".join(lines)


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """选题的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if not brain.initialized(home):
            print(not_initialized())
            return 0
        if args.save:
            saved = save(home, load_drafts(Path(str(args.save)), home))
            print(f"已保存 {len(saved.topics)} 条选题；选题页第 {saved.version} 版。")
            print(f"  选题页：{show(saved.page)}（运行 {entry_command('workbench')} 打开工作台，左边菜单的「选题页」里就是）")
            print(f"  大脑：{show(folder(home))}/（一条选题一页，frontmatter 里带状态）")
            print()
            print(
                "跟会员说一句（用大白话）：选题列好了，工作台左边菜单的「选题页」里能按状态筛、按标题搜、点表头排序；"
                "点一行能打开那条选题参考的拆解报告。勾选几条再导出指令，把指令粘回对话，我就能把状态写回去。"
            )
        elif args.check:
            print(check(home, Path(str(args.check))))
        elif args.assignments:
            saved = set_status(home, _assignments(args.assignments))
            print(f"状态已经回写；选题页第 {saved.version} 版。")
            print(f"  选题页：{show(saved.page)}")
            print("跟会员说一句（用大白话）：状态改好了，重开工作台的「选题页」就是新的。")
        else:
            print(brief(home))
    except XuantiError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：选题出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    return 0
