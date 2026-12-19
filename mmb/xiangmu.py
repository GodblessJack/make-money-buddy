"""项目：大脑里 `brain/xiangmu/` 的「一个项目 = 一条要发的作品」——从选题做到复盘。

一个项目一页 `brain/xiangmu/<编号>.md`，编号 `p001` 起递增（`p` + 至少 3 位数字）。
项目页 frontmatter 记 `页面 / 编号 / 标题 / 阶段 / 平台 / 创建 / 更新 / 选题 / 标签 / 关联`，
正文是阶段清单（每阶段状态与产物链接）与只追加时间线。阶段沿用内容记录 `shipin.STAGES`：
选题 / 拆解 / 逐字稿 / 制作 / 剪辑 / 已发布 / 复盘。

产物（大脑页、交付物清单 manifest）用 frontmatter / 清单里的可选字段 `项目: p001` 挂到项目：
`new` 新建项目，`find` 列项目，`page` 读项目页，`ensure_for_topic` 按选题找或建项目，
`attach` 把产物挂到项目，`聚合` 按 `项目` 字段汇总项目下各阶段产物，`未归类` 列没挂项目的产物，
`补账` 给老数据按选题编号或标题补挂（对不上的留在未归类，不硬凑）。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import atomic, brain, shipin
from . import deliverable as deliverable_lib
from .links import show

# 大脑里的域目录名（相对 ~/.mmb/brain/）。
DOMAIN = "xiangmu"

# 项目页的「页面」字段。
KIND = "项目"

# 项目页的阶段顺序跟内容记录一致。
STAGES = shipin.STAGES

# 项目编号：p + 至少三位数字，例如 p001；读到 p1 这类写法时按数字归一成 p001。
SERIAL_PATTERN = re.compile(r"^[pP]?(\d+)$")

# 项目文件名的严格写法：p + 至少三位数字。
PAGE_PATTERN = re.compile(r"^p(\d{3,})$")

# 日志与时间线里的「谁」。
LOG_ACTOR = "项目"

# 大脑里算「产物」的域（没有项目的全局资产不列进未归类：关于我、素材库、知道的事、工作台日志、项目页）。
PRODUCT_DOMAINS = ("xuanti", "duibiao", "zhuizigao", "shipin")

# 项目状态推进：哪些选题状态算「已经采纳」。
ADOPTED_TOPIC_STATES = ("采纳", "已拍")

# 状态各阶段的固定说明。
STAGE_STATUS_DONE = "已完成"
STAGE_STATUS_NOW = "进行中"
STAGE_STATUS_WAIT = "未开始"

# 各类交付物按阶段归拢：先看清单里写明的「阶段」，再按类型与 skill 认。
KIND_STAGES: dict[str, str] = {
    "选题页": "选题",
    "逐字稿": "逐字稿",
    "审查页": "剪辑",
    "封面页": "制作",
    "文案页": "制作",
    "提词器页": "制作",
    "配音页": "制作",
    "海报页": "制作",
    "贴片页": "制作",
    "动画页": "制作",
    "拆解报告": "拆解",
    "复盘报告": "复盘",
}

SKILL_STAGES: dict[str, str] = {
    "mmb-xuanti": "选题",
    "mmb-chaijie": "拆解",
    "mmb-zhuizigao": "逐字稿",
    "mmb-jianji-koubo": "剪辑",
    "mmb-fengmian": "制作",
    # 旧交付物仍可能带着 deprecated 时代的 skill 名；保留映射，历史项目才不会丢封面。
    "mmb-fengmian-douyin": "制作",
    "mmb-fengmian-xiaohongshu": "制作",
    "mmb-fengmian-shipinhao": "制作",
    "mmb-fabuwenan": "制作",
    "mmb-ticiqi": "制作",
    "mmb-peiyin": "制作",
    "mmb-haibao": "制作",
    "mmb-fupan": "复盘",
}

# 页面「页面」字段 → 阶段（内容记录另有「阶段」字段，优先用它）。
PAGE_STAGES: dict[str, str] = {
    "选题": "选题",
    "对标视频": "拆解",
    "对标账号": "拆解",
    "逐字稿": "逐字稿",
    "录后对照": "逐字稿",
    "复盘": "复盘",
}

DOMAIN_STAGES: dict[str, str] = {
    "xuanti": "选题",
    "duibiao": "拆解",
    "zhuizigao": "逐字稿",
}


class XiangmuError(Exception):
    """项目读写出了问题。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Project:
    """大脑里的一页项目。"""

    path: Path
    serial: str
    title: str
    stage: str
    platform: str = ""
    created: str = ""
    updated: str = ""
    topic: str = ""
    tags: tuple[str, ...] = ()
    links: tuple[str, ...] = ()
    timeline: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        """按大脑 frontmatter 的中文键摆出来（也给不认识 dataclass 的调用方用）。"""
        return {
            "页面": KIND,
            "编号": self.serial,
            "标题": self.title,
            "阶段": self.stage,
            "平台": self.platform,
            "创建": self.created,
            "更新": self.updated,
            "选题": self.topic,
            "标签": self.tags,
            "关联": self.links,
            "时间线": self.timeline,
            "路径": str(self.path),
        }

    def __getitem__(self, key: str) -> object:
        values = self.as_dict()
        if key in values:
            return values[key]
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default: object = None) -> object:
        try:
            return self[key]
        except KeyError:
            return default

    def __contains__(self, key: object) -> bool:
        return isinstance(key, str) and (key in self.as_dict() or hasattr(self, key))

    @property
    def 编号(self) -> str:
        return self.serial

    @property
    def 标题(self) -> str:
        return self.title

    @property
    def 阶段(self) -> str:
        return self.stage

    @property
    def 平台(self) -> str:
        return self.platform

    @property
    def 创建(self) -> str:
        return self.created

    @property
    def 更新(self) -> str:
        return self.updated

    @property
    def 选题(self) -> str:
        return self.topic

    @property
    def 标签(self) -> tuple[str, ...]:
        return self.tags

    @property
    def 关联(self) -> tuple[str, ...]:
        return self.links

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def stem(self) -> str:
        return self.path.stem

    def exists(self) -> bool:
        return self.path.exists()

    def is_file(self) -> bool:
        return self.path.is_file()

    def __fspath__(self) -> str:
        return str(self.path)


@dataclass(frozen=True)
class Artifact:
    """一个挂在项目下的产物（大脑页或交付物），聚合后按阶段摆出来。"""

    stage: str
    source: str  # 「大脑」或「交付物」
    title: str
    path: str  # 相对 ~/.mmb/ 的路径
    kind: str = ""
    serial: str = ""
    date: str = ""

    def __getitem__(self, key: str) -> object:
        values = {
            "阶段": self.stage,
            "来源": self.source,
            "标题": self.title,
            "路径": self.path,
            "类型": self.kind,
            "编号": self.serial,
            "日期": self.date,
        }
        if key in values:
            return values[key]
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default: object = None) -> object:
        try:
            return self[key]
        except KeyError:
            return default

    @property
    def 阶段(self) -> str:
        return self.stage

    @property
    def 来源(self) -> str:
        return self.source

    @property
    def 标题(self) -> str:
        return self.title

    @property
    def 路径(self) -> str:
        return self.path

    @property
    def 类型(self) -> str:
        return self.kind

    @property
    def 编号(self) -> str:
        return self.serial

    @property
    def 日期(self) -> str:
        return self.date


@dataclass(frozen=True)
class Reconciliation:
    """一次补账的结果：挂上了哪些、新建了哪些项目、还剩哪些未归类。"""

    attached: tuple[str, ...] = ()
    created: tuple[str, ...] = ()
    unclassified: tuple[Artifact, ...] = ()

    def __getitem__(self, key: str) -> object:
        values = {"挂上": self.attached, "新建项目": self.created, "未归类": self.unclassified}
        if key in values:
            return values[key]
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default: object = None) -> object:
        try:
            return self[key]
        except KeyError:
            return default

    @property
    def 挂上(self) -> tuple[str, ...]:
        return self.attached

    @property
    def 新建项目(self) -> tuple[str, ...]:
        return self.created

    @property
    def 未归类(self) -> tuple[Artifact, ...]:
        return self.unclassified


@dataclass(frozen=True)
class _TopicInfo:
    """按选题找/建项目时认出来的那条选题。"""

    serial: str
    title: str
    platform: str
    page: str  # 相对 ~/.mmb/ 的路径；没有选题页时为空


# ---- 目录与编号 ----


def folder(home: Path) -> Path:
    """项目页住的目录：~/.mmb/brain/xiangmu/。"""
    return brain.folder(home) / DOMAIN


def _serial_of(number: int) -> str:
    return f"p{number:03d}"


def _normalize_serial(raw: object) -> str:
    """把项目编号归一成 p001 的样子；写错了说清楚。"""
    if isinstance(raw, Project):
        raw = raw.serial
    if isinstance(raw, int):
        text = str(raw)
    elif isinstance(raw, str):
        text = raw.strip()
    else:
        raise XiangmuError("项目编号要写成 p001 这样的样子。")
    matched = SERIAL_PATTERN.match(text)
    if matched is None:
        raise XiangmuError(f"项目编号要写成 p001 这样的样子，收到的是「{raw}」。")
    number = int(matched.group(1))
    if number < 1:
        raise XiangmuError(f"项目编号要从 p001 起，收到的是「{raw}」。")
    return _serial_of(number)


def _project_pages(home: Path) -> list[Path]:
    """大脑里已有的项目页，按编号从小到大。文件名不合 `p001` 的页面不认。"""
    root = folder(home)
    if not root.is_dir():
        return []
    pages = [path for path in root.glob("*.md") if PAGE_PATTERN.match(path.stem)]
    return sorted(pages, key=lambda path: int(path.stem[1:]))


def next_serial(home: Path) -> str:
    """下一个项目编号：现有最大的加一，至少从 p001 起。"""
    numbers = [int(path.stem[1:]) for path in _project_pages(home)]
    return _serial_of(max(numbers, default=0) + 1)


def _timeline_of(path: Path) -> tuple[str, ...]:
    """读一页底部时间线的条目（不带「- 」）。"""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return ()
    span = brain.section_span(lines, brain.TIMELINE_HEADING)
    if span is None:
        return ()
    index, end = span
    entries: list[str] = []
    for line in lines[index + 1 : end]:
        stripped = line.strip()
        if stripped.startswith("- "):
            entries.append(stripped[2:].strip())
    return tuple(entries)


# ---- 读项目 ----


def _project_from_path(path: Path) -> Project:
    title = brain.read_field(path, "标题") or path.stem
    stage = brain.read_field(path, "阶段") or STAGES[0]
    if stage not in STAGES:
        stage = STAGES[0]
    return Project(
        path=path,
        serial=path.stem,
        title=title,
        stage=stage,
        platform=brain.read_field(path, "平台") or "",
        created=brain.read_field(path, "创建") or "",
        updated=brain.read_field(path, "更新") or "",
        topic=brain.read_field(path, "选题") or "",
        tags=tuple(brain.read_list(path, "标签")),
        links=tuple(brain.read_list(path, "关联")),
        timeline=_timeline_of(path),
    )


def _read_project(home: Path, project: str | Project) -> Project:
    serial = _normalize_serial(project)
    path = folder(home) / f"{serial}.md"
    if not path.is_file():
        raise XiangmuError(f"大脑里没有编号 {serial} 的项目。先列一下大脑里有哪些项目（find）。")
    return _project_from_path(path)


def page(home: Path, project: str | Project) -> Project:
    """读一个项目页；没有这一页时说清怎么列项目。"""
    return _read_project(home, project)


def find(home: Path) -> list[Project]:
    """大脑里的全部项目，按编号从小到大。"""
    return [_project_from_path(path) for path in _project_pages(home)]


# ---- 新建 ----


def _clean_list(values: object) -> list[str]:
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, Sequence):
        raise XiangmuError("标签与关联要写成字符串组成的数组。")
    seen: dict[str, None] = {}
    for value in values:
        text = str(value).strip()
        if text:
            seen.setdefault(text, None)
    return list(seen)


def _stage_index(stage: str) -> int:
    return STAGES.index(stage) if stage in STAGES else 0


def _stage_bullets(grouped: Mapping[str, Sequence[Artifact]], current_stage: str) -> list[str]:
    """项目页的阶段清单：每个阶段的状态与产物。"""
    current = _stage_index(current_stage)
    bullets: list[str] = []
    for index, stage in enumerate(STAGES):
        if index < current:
            status = STAGE_STATUS_DONE
        elif index == current:
            status = STAGE_STATUS_NOW
        else:
            status = STAGE_STATUS_WAIT
        items = grouped.get(stage) or ()
        if items:
            parts = []
            for item in items:
                label = f"{item.kind}《{item.title}》" if item.kind else f"《{item.title}》"
                parts.append(f"{label} {item.path}")
            detail = "；".join(parts)
        else:
            detail = "（还没有产物）"
        bullets.append(f"{stage}（{status}）：产物：{detail}")
    return bullets


def new(
    home: Path,
    title: str,
    platform: str = "",
    *,
    topic: str = "",
    stage: str = STAGES[0],
    tags: object = None,
    links: object = None,
    serial: str | None = None,
) -> Project:
    """新建一个项目页（brain/xiangmu/<编号>.md），返回它的 Project。

    标题不能为空、不能跟已有项目重名；编号从 p001 起递增（也可以显式给 serial）。
    topic 是关联的选题编号（例如 001）；tags / links 写成 frontmatter 的字符串数组。
    """
    clean_title = " ".join(str(title).split())
    if not clean_title:
        raise XiangmuError("新建项目要写标题。")
    if stage not in STAGES:
        raise XiangmuError(f"项目阶段要写成内容记录的阶段之一（{'、'.join(STAGES)}），收到的是「{stage}」。")
    if serial is not None:
        serial_text = _normalize_serial(serial)
        if (folder(home) / f"{serial_text}.md").exists():
            raise XiangmuError(f"编号 {serial_text} 的项目已经在了；同一编号是另一条作品，要改它请直接打开那一页。")
    else:
        serial_text = next_serial(home)

    existing_projects = find(home)
    for project in existing_projects:
        if project.title == clean_title:
            raise XiangmuError(f"已经有一个叫《{clean_title}》的项目（{project.serial}）；要接着做它，别再新建。")
        topic_key = _topic_serial_of(topic)
        if topic_key and _topic_serial_of(project.topic) == topic_key:
            raise XiangmuError(f"选题 {topic} 已经挂在项目 {project.serial}（《{project.title}》）上了；别重复建项目。")

    clean_tags = _clean_list(tags)
    clean_links = _clean_list(links)
    today = brain.today()
    fields: dict[str, str | Sequence[str]] = {
        "页面": KIND,
        "编号": serial_text,
        "标题": clean_title,
        "阶段": stage,
        "平台": platform,
        "创建": today,
        "更新": today,
        "选题": topic,
        "标签": clean_tags,
        "关联": clean_links,
    }
    path = folder(home) / f"{serial_text}.md"
    if path.exists():
        raise XiangmuError(f"项目页 {show(path)} 已经在了，不覆盖。")
    bullets = _stage_bullets({}, stage)
    text = brain.page(
        fields,
        f"项目：{clean_title}",
        "一个项目就是一条要发的作品：从选题、拆解参考、逐字稿一路做到发布与复盘。"
        "这里记着它做到哪了，底部的时间线只追加；产物按项目与交付物清单归到这里。",
        [("阶段清单", bullets)],
        [f"{today} {LOG_ACTOR}：新建项目《{clean_title}》，阶段：{stage}。"],
    )
    try:
        brain.write(path, text)
    except brain.BrainError as error:
        raise XiangmuError(str(error)) from error
    return _project_from_path(path)


# ---- 选题 ----


def _topic_serial_of(raw: object) -> str:
    """从「001」「1」「brain/xuanti/001.md」里认出选题编号的 001 写法；认不出返回空字符串。"""
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    if "/" in text or "\\" in text or text.endswith(".md"):
        name = text.replace("\\", "/").rsplit("/", 1)[-1]
        if name.endswith(".md"):
            name = name[:-3]
        if name.isdigit():
            return f"{int(name):03d}"
        return ""
    if text.isdigit():
        return f"{int(text):03d}"
    return ""


def _topic_info(home: Path, topic: object) -> _TopicInfo:
    """把传进来的选题（编号、标题、大脑页面路径、xuanti.Topic 或映射）认成 _TopicInfo。"""
    serial = ""
    title = ""
    platform = ""
    page_rel = ""

    if isinstance(topic, Mapping):
        serial = _topic_serial_of(_string_value(topic.get("编号")) or _string_value(topic.get("serial")))
        title = _string_value(topic.get("标题")) or _string_value(topic.get("title"))
        platform = _string_value(topic.get("平台")) or _string_value(topic.get("platform"))
    elif isinstance(topic, (str, Path)):
        if isinstance(topic, Path):
            topic_text = topic.expanduser().as_posix()
            candidate: Path | None = topic.expanduser() if topic.expanduser().is_absolute() else None
        else:
            topic_text = topic.strip()
            candidate = None
        if topic_text:
            if candidate is None:
                possibilities = [
                    home / ".mmb" / topic_text if topic_text.startswith("brain/") else None,
                    brain.folder(home) / "xuanti" / topic_text if topic_text.endswith(".md") else None,
                    brain.folder(home) / topic_text if topic_text.endswith(".md") else None,
                    home / ".mmb" / topic_text if topic_text.endswith(".md") else None,
                    Path(topic_text) if topic_text.endswith(".md") else None,
                ]
                candidate = next((spot for spot in possibilities if spot is not None and spot.is_file()), None)
            if candidate is not None and candidate.is_file():
                serial = _topic_serial_of(brain.read_field(candidate, "编号") or "") or _topic_serial_of(candidate.name)
                title = brain.read_field(candidate, "标题") or candidate.stem
                platform = brain.read_field(candidate, "平台") or ""
                try:
                    page_rel = "brain/" + candidate.resolve().relative_to(brain.folder(home).resolve()).as_posix()
                except (OSError, ValueError):
                    page_rel = ""
            elif topic_text:
                serial = _topic_serial_of(topic_text)
                if serial:
                    topic_path = brain.folder(home) / "xuanti" / f"{serial}.md"
                    if topic_path.is_file():
                        title = brain.read_field(topic_path, "标题") or ""
                        platform = brain.read_field(topic_path, "平台") or ""
                        page_rel = f"brain/xuanti/{serial}.md"
                else:
                    # 也可能是选题的标题：在大脑的选题里找同名的那一页
                    root = brain.folder(home) / "xuanti"
                    if root.is_dir():
                        for spot in sorted(root.glob("*.md")):
                            if brain.read_field(spot, "标题") == topic_text and spot.stem.isdigit():
                                serial = f"{int(spot.stem):03d}"
                                title = topic_text
                                platform = brain.read_field(spot, "平台") or ""
                                page_rel = f"brain/xuanti/{spot.name}"
                                break
                    if not title:
                        title = topic_text
    else:
        serial = _topic_serial_of(getattr(topic, "serial", None))
        if not serial:
            serial = _topic_serial_of(getattr(topic, "编号", None))
        title = _string_value(getattr(topic, "title", None)) or _string_value(getattr(topic, "标题", None))
        platform = _string_value(getattr(topic, "platform", None)) or _string_value(getattr(topic, "平台", None))

    if serial:
        topic_path = brain.folder(home) / "xuanti" / f"{serial}.md"
        if topic_path.is_file():
            if not title:
                title = brain.read_field(topic_path, "标题") or ""
            if not platform:
                platform = brain.read_field(topic_path, "平台") or ""
            if not page_rel:
                page_rel = f"brain/xuanti/{serial}.md"
        elif not title:
            title = serial
    return _TopicInfo(serial=serial, title=title, platform=platform, page=page_rel)


def _string_value(value: object) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    return ""


def _match_project_by_topic(projects: Sequence[Project], serial: str) -> Project | None:
    """按选题编号找项目；找不到或有歧义时返回 None（不硬凑）。"""
    if not serial:
        return None
    matches = [p for p in projects if _topic_serial_of(p.topic) == serial]
    return matches[0] if len(matches) == 1 else None


def ensure_for_topic(
    home: Path,
    topic: object,
    *,
    title: str = "",
    platform: str = "",
) -> Project:
    """按选题找已有项目，没有就建一个。

    topic 可以是选题编号（001）、选题页路径、xuanti.Topic、或带 编号/标题 的映射；
    项目先用 `选题` 字段对编号，再用标题对；对上了就返回已有的，对不上才新建。
    """
    info = _topic_info(home, topic)
    final_title = " ".join(title.split()) or info.title.strip()
    final_platform = platform.strip() or info.platform.strip()
    if not final_title:
        final_title = info.serial
    if not final_title:
        raise XiangmuError("按选题找或建项目时，要能认出选题的编号或标题。")
    projects = find(home)
    by_topic = _match_project_by_topic(projects, info.serial)
    if by_topic is not None:
        return _ensure_topic_fields(home, by_topic, info)
    by_title = [p for p in projects if p.title == final_title]
    if len(by_title) == 1:
        return _ensure_topic_fields(home, by_title[0], info)
    links = [info.page] if info.page else []
    return new(home, final_title, final_platform, topic=info.serial, links=links)


def _projects_by_title(home: Path, projects: Sequence[Project], title: str) -> Project | None:
    """按标题找项目：先对项目页的标题，再对项目关联的选题页标题。只有唯一对得上才算。"""
    wanted = " ".join(title.split())
    if not wanted:
        return None
    matches: list[Project] = []
    for project in projects:
        if project.title == wanted:
            if project not in matches:
                matches.append(project)
            continue
        topic_serial = _topic_serial_of(project.topic)
        if topic_serial:
            topic_path = brain.folder(home) / "xuanti" / f"{topic_serial}.md"
            if topic_path.is_file() and (brain.read_field(topic_path, "标题") or "") == wanted:
                if project not in matches:
                    matches.append(project)
    return matches[0] if len(matches) == 1 else None


def claim(
    home: Path,
    *,
    project: object = "",
    topic: object = "",
    title: str = "",
    platform: str = "",
    create: bool = True,
) -> Project | None:
    """skills 写产物前认领项目：返回项目；没有可认领的线索时返回 None（产物留「未归类」）。

    优先用显式指定的项目（编号如 p001，或项目标题）；其次按选题找（有就挂上，没有就建）；
    再按标题找已有项目；都没有、又给了标题且 create=True 时按标题新建。
    显式指定的编号不存在时抛 XiangmuError，不悄悄换成别的项目。
    """
    if project not in ("", None):
        if isinstance(project, Project):
            return _read_project(home, project.serial)
        text = " ".join(str(project).split())
        if not text:
            return None
        projects = find(home)
        if SERIAL_PATTERN.match(text):
            return _read_project(home, text)
        matched = _projects_by_title(home, projects, text)
        if matched is not None:
            return matched
        raise XiangmuError(f"找不到项目「{text}」：写项目编号（例如 p001）或项目标题；不带参数运行项目相关命令能列出已有项目。")

    clean_title = " ".join(str(title).split())
    clean_platform = " ".join(str(platform).split())
    projects = find(home)
    if topic not in ("", None):
        info = _topic_info(home, topic)
        if info.serial:
            matched = _match_project_by_topic(projects, info.serial)
            if matched is not None:
                return _ensure_topic_fields(home, matched, info)
            if create:
                fallback = info.title if (info.title and info.title != info.serial) else clean_title
                return ensure_for_topic(home, topic, title=fallback, platform=clean_platform)
        elif info.title:
            matched = _projects_by_title(home, projects, info.title)
            if matched is not None:
                return matched

    if clean_title:
        matched = _projects_by_title(home, projects, clean_title)
        if matched is not None:
            return matched
        if create:
            return new(home, clean_title, clean_platform)
    return None


def _ensure_topic_fields(home: Path, project: Project, info: _TopicInfo) -> Project:
    """找到已有项目后，把它的选题编号与选题页关联补上（不改就原样返回）。"""
    need_topic = bool(info.serial) and project.topic != info.serial
    need_link = bool(info.page) and info.page not in project.links
    if not need_topic and not need_link:
        return project
    path = project.path
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise XiangmuError(f"项目页 {show(path)} 读不出来（{error.strerror or error}）。") from error
    if brain.frontmatter_span(text.split("\n")) is None:
        raise XiangmuError(f"项目页 {show(path)} 读不出 frontmatter。")
    if need_topic:
        text = brain.set_field(text, "选题", info.serial)
    if need_link:
        new_links = list(project.links)
        new_links.append(info.page)
        text = brain.set_list(text, "关联", new_links)
    text = brain.set_field(text, "更新", brain.today())
    try:
        brain.write(path, text)
    except brain.BrainError as error:
        raise XiangmuError(str(error)) from error
    return _project_from_path(path)


# ---- 挂产物 ----


Target = str | Path


def _as_targets(value: Target | Sequence[Target] | None) -> list[Target]:
    if value is None:
        return []
    if isinstance(value, (str, Path)):
        return [value]
    return list(value)


def _resolve_brain_page(home: Path, ref: Target) -> tuple[Path, str]:
    """把大脑页引用认成（绝对路径，相对 ~/.mmb/ 的 brain/... 路径）；只能指大脑目录里的 .md。"""
    root = brain.folder(home)
    try:
        root_resolved = root.resolve()
    except OSError as error:
        raise XiangmuError(f"大脑目录 {show(root)} 看不了（{error.strerror or error}）。") from error
    candidates: list[Path] = []
    text = ""
    if isinstance(ref, Path):
        expanded = ref.expanduser()
        if expanded.is_absolute():
            candidates.append(expanded)
        else:
            text = expanded.as_posix()
    else:
        text = ref.strip()
    if text:
        if text.startswith("brain/") or text.startswith("brain\\"):
            candidates.append(home / ".mmb" / text)
        else:
            candidates.append(root / text)
            candidates.append(home / ".mmb" / text)
            candidates.append(Path(text))
    found = next((spot for spot in candidates if spot.is_file()), None)
    if found is None:
        raise XiangmuError(f"大脑里找不到这一页：{ref}。要写相对 ~/.mmb/ 的路径，例如 brain/zhuizigao/001-v1.md。")
    try:
        resolved = found.resolve()
        relative = resolved.relative_to(root_resolved)
    except (OSError, ValueError) as error:
        raise XiangmuError(f"只能把大脑目录里的页面挂到项目：{ref} 不在 {show(root)} 里。") from error
    if resolved.suffix != ".md":
        raise XiangmuError(f"只能挂大脑里的 Markdown 页面：{ref}。")
    return resolved, "brain/" + relative.as_posix()


def _manifest_paths(home: Path) -> list[Path]:
    root = deliverable_lib.folder(home)
    if not root.is_dir():
        return []
    return sorted(root.glob("*/*/manifest.json"))


def _relative_of_manifest(home: Path, manifest_path: Path) -> str:
    root = deliverable_lib.folder(home)
    try:
        relative = manifest_path.resolve().relative_to(root.resolve())
        return "deliverables/" + relative.parent.as_posix()
    except (OSError, ValueError):
        return f"deliverables/{manifest_path.parent.parent.name}/{manifest_path.parent.name}"


def _resolve_manifests(home: Path, ref: Target, skill: str = "") -> list[Path]:
    """把交付物引用认成它的 manifest.json 路径（可能不止一份：按编号认时同编号的各个版本都算）。"""
    root = deliverable_lib.folder(home)
    candidates: list[Path] = []
    text = ""
    if isinstance(ref, Path):
        expanded = ref.expanduser()
        if expanded.is_absolute():
            candidates.append(expanded)
        else:
            text = expanded.as_posix()
    else:
        text = ref.strip()
    if text:
        cleaned = text.removeprefix("./")
        expanded_text = Path(cleaned).expanduser()
        if cleaned.startswith("deliverables/"):
            candidates.append(home / ".mmb" / cleaned)
        else:
            if skill:
                candidates.append(root / skill / cleaned)
            candidates.append(root / cleaned)
            candidates.append(home / ".mmb" / cleaned)
            candidates.append(Path(cleaned))
            if expanded_text.is_absolute():
                candidates.append(expanded_text)
    found_dir: Path | None = None
    found_manifest: Path | None = None
    for candidate in candidates:
        if candidate.is_dir() and (candidate / deliverable_lib.MANIFEST).is_file():
            found_dir = candidate
            break
        if candidate.is_file() and candidate.name == deliverable_lib.MANIFEST:
            found_manifest = candidate
            break
    if found_manifest is not None:
        return [found_manifest]
    if found_dir is not None:
        return [found_dir / deliverable_lib.MANIFEST]

    # 只写了目录名（001-v1）或清单里的编号（001）：在全部交付物里找
    cleaned_ref = text.removeprefix("./").rstrip("/")
    name = cleaned_ref.rsplit("/", 1)[-1] if cleaned_ref else ""
    search_skill = skill
    if not search_skill and "/" in cleaned_ref and not cleaned_ref.startswith("deliverables/"):
        first = cleaned_ref.split("/", 1)[0]
        if (root / first).is_dir():
            search_skill = first
    by_dir: list[Path] = []
    by_serial: list[Path] = []
    for manifest_path in _manifest_paths(home):
        spot = manifest_path.parent
        if search_skill and spot.parent.name != search_skill:
            continue
        if name and spot.name == name:
            by_dir.append(manifest_path)
            continue
        if name:
            try:
                data = deliverable_lib.read_manifest(manifest_path)
            except deliverable_lib.DeliverableError:
                continue
            if str(data.get("编号") or "") == name and (not search_skill or str(data.get("skill") or "") == search_skill):
                by_serial.append(manifest_path)
    for matches in (by_dir, by_serial):
        unique = list(dict.fromkeys(matches))
        if len(unique) == 1:
            return unique
        if len(unique) > 1:
            groups = {one.parent.parent.name for one in unique}
            if len(groups) == 1:
                return unique  # 同一个 skill 下同一编号的几个版本：一起挂上
            listed = "、".join(f"{one.parent.parent.name}/{one.parent.name}" for one in unique)
            raise XiangmuError(f"交付物引用「{ref}」对上了不止一份（{listed}）；写清 skill 目录名或完整路径。")
    raise XiangmuError(f"找不到交付物：{ref}。看看 ~/.mmb/deliverables/ 里它的目录名（例如 mmb-zhuizigao/001-v1）。")


def _brain_domain_of(rel: str) -> str:
    parts = rel.split("/")
    return parts[1] if len(parts) >= 3 else ""


def _brain_stage(path: Path, rel: str) -> str:
    stage = brain.read_field(path, "阶段") or ""
    if stage in STAGES:
        return stage
    page_kind = brain.read_field(path, "页面") or ""
    if page_kind in PAGE_STAGES:
        return PAGE_STAGES[page_kind]
    if "复盘" in page_kind:
        return "复盘"
    domain = _brain_domain_of(rel)
    if domain in DOMAIN_STAGES:
        return DOMAIN_STAGES[domain]
    return "制作"


def _manifest_stage(manifest: Mapping[str, object]) -> str:
    stage = manifest.get("阶段")
    if isinstance(stage, str) and stage in STAGES:
        return stage
    kind = _string_value(manifest.get("类型"))
    skill = _string_value(manifest.get("skill"))
    if skill in SKILL_STAGES:
        return SKILL_STAGES[skill]
    if kind in KIND_STAGES:
        return KIND_STAGES[kind]
    if "donghua" in skill:
        return "制作"
    if kind == "报告":
        title = _string_value(manifest.get("标题"))
        if "复盘" in title or "复盘" in skill:
            return "复盘"
        if "拆解" in title or "对标" in title:
            return "拆解"
        return "拆解"
    return "制作"


def _artifact_of_manifest(home: Path, manifest_path: Path, manifest: Mapping[str, object]) -> Artifact:
    skill = _string_value(manifest.get("skill")) or manifest_path.parent.parent.name
    name = manifest_path.parent.name
    entry = _string_value(manifest.get("入口文件")) or "index.html"
    return Artifact(
        stage=_manifest_stage(manifest),
        source="交付物",
        title=_string_value(manifest.get("标题")) or name,
        path=f"deliverables/{skill}/{name}/{entry}",
        kind=_string_value(manifest.get("类型")),
        serial=_string_value(manifest.get("编号")),
        date=_string_value(manifest.get("日期")),
    )


def _artifact_of_brain(home: Path, path: Path) -> Artifact:
    root = brain.folder(home)
    rel = "brain/" + path.relative_to(root).as_posix()
    return Artifact(
        stage=_brain_stage(path, rel),
        source="大脑",
        title=brain.read_field(path, "标题") or path.stem,
        path=rel,
        kind=brain.read_field(path, "页面") or _brain_domain_of(rel),
        serial=brain.read_field(path, "编号") or "",
        date=brain.read_field(path, "更新") or brain.read_field(path, "日期") or brain.read_field(path, "创建") or "",
    )


def _project_ref(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    if SERIAL_PATTERN.match(text):
        matched = SERIAL_PATTERN.match(text)
        assert matched is not None
        number = int(matched.group(1))
        return _serial_of(number) if number >= 1 else text
    return text


def _manifest_has_project(manifest: Mapping[str, object], serial: str) -> bool:
    return _project_ref(manifest.get("项目")) == serial


def _refresh_stage_section(home: Path, serial: str) -> Project:
    """按当前聚合结果重写项目页的阶段清单；frontmatter、会员写的别的字与时间线不动。"""
    project = _read_project(home, serial)
    grouped = 聚合(home, serial)
    path = project.path
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise XiangmuError(f"项目页 {show(path)} 读不出来（{error.strerror or error}）。") from error
    refreshed = brain.replace_section(text, "阶段清单", _stage_bullets(grouped, project.stage))
    try:
        brain.write(path, refreshed)
    except brain.BrainError as error:
        raise XiangmuError(str(error)) from error
    return _project_from_path(path)


def _advance(current: str, candidates: Sequence[str]) -> str:
    best = current if current in STAGES else STAGES[0]
    for stage in candidates:
        if stage in STAGES and STAGES.index(stage) > STAGES.index(best):
            best = stage
    return best


def attach(
    home: Path,
    project: str | Project,
    target: Target | None = None,
    *,
    brain_page: Target | Sequence[Target] | None = None,
    page: Target | Sequence[Target] | None = None,
    deliverable: Target | Sequence[Target] | None = None,
    manifest: Target | Sequence[Target] | None = None,
    skill: str = "",
    大脑页面: Target | Sequence[Target] | None = None,
    交付物: Target | Sequence[Target] | None = None,
    清单: Target | Sequence[Target] | None = None,
    **aliases: Target | Sequence[Target] | None,
) -> Project:
    """把产物挂到项目：改大脑页 frontmatter 的「项目」和/或交付物 manifest 的「项目」。

    产物可以按关键字给（brain_page / deliverable / manifest，或中文的 大脑页面 / 交付物 / 清单），
    也可以把单个产物当第三个位置参数传（自动认出是大脑页还是交付物）。可以一次挂好几个。
    已经挂在这个项目下的产物不动，所以重复调用不会重复写时间线。
    """
    current = _read_project(home, project)
    serial = current.serial
    brain_targets = _as_targets(brain_page) + _as_targets(page) + _as_targets(大脑页面)
    manifest_targets = (
        _as_targets(deliverable)
        + _as_targets(manifest)
        + _as_targets(交付物)
        + _as_targets(清单)
    )
    auto_targets: list[Target | Sequence[Target]] = []
    if target is not None:
        auto_targets.append(target)
    for name, value in aliases.items():
        if value is None:
            continue
        if name in ("brain_path", "page_path", "brain_pages", "brain", "大脑页", "大脑"):
            brain_targets.extend(_as_targets(value))
        elif name in ("deliverables", "deliverable_id", "delivery", "deliverable_path", "manifest_path", "交付物编号"):
            manifest_targets.extend(_as_targets(value))
        elif name in ("path", "产物", "product"):
            auto_targets.append(value)
        else:
            raise XiangmuError(f"不认识的参数：{name}。挂大脑页用 brain_page / 大脑页面，挂交付物用 deliverable / 交付物。")
    for auto in auto_targets:
        for one in _as_targets(auto):
            if isinstance(one, Path):
                raw_text = one.as_posix()
            else:
                raw_text = one.strip()
            is_brain = False
            if raw_text.startswith("brain/") or raw_text.startswith("brain\\"):
                is_brain = True
            elif raw_text.endswith(".md"):
                try:
                    _resolve_brain_page(home, one)
                    is_brain = True
                except XiangmuError:
                    is_brain = False
            if is_brain:
                brain_targets.append(one)
            else:
                manifest_targets.append(one)
    if not brain_targets and not manifest_targets:
        raise XiangmuError("把哪个产物挂到项目没写：给 brain_page（大脑页路径）或 deliverable（交付物）。")

    new_links = list(current.links)
    new_stage = current.stage
    summaries: list[str] = []
    new_topic = current.topic

    for ref in brain_targets:
        path, rel = _resolve_brain_page(home, ref)
        previous = brain.read_field(path, "项目") or ""
        if previous == serial:
            # 产物写的时候已经带了项目：照样把它记进项目页的关联与阶段，但不重复改产物那一页
            stage = _brain_stage(path, rel)
            new_stage = _advance(new_stage, [stage])
            if rel not in new_links:
                new_links.append(rel)
                summaries.append(rel)
            if not new_topic and _brain_domain_of(rel) == "xuanti":
                topic_serial = _topic_serial_of(path.stem)
                if topic_serial:
                    new_topic = topic_serial
            continue
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as error:
            raise XiangmuError(f"大脑页 {show(path)} 读不出来（{error.strerror or error}）。") from error
        if brain.frontmatter_span(text.split("\n")) is None:
            raise XiangmuError(f"大脑页 {show(path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
        text = brain.set_field(text, "项目", serial)
        if brain.read_field(path, "更新") is not None:
            text = brain.set_field(text, "更新", brain.today())
        text = brain.append_timeline(text, f"{brain.today()} {LOG_ACTOR}：挂到项目 {serial}《{current.title}》。")
        try:
            brain.write(path, text)
        except brain.BrainError as error:
            raise XiangmuError(str(error)) from error
        stage = _brain_stage(path, rel)
        new_stage = _advance(new_stage, [stage])
        if rel not in new_links:
            new_links.append(rel)
        if not new_topic and _brain_domain_of(rel) == "xuanti":
            topic_serial = _topic_serial_of(path.stem)
            if topic_serial:
                new_topic = topic_serial
        summaries.append(rel)

    for ref in manifest_targets:
        for manifest_path in _resolve_manifests(home, ref, skill):
            try:
                manifest_data = deliverable_lib.read_manifest(manifest_path)
            except deliverable_lib.DeliverableError as error:
                raise XiangmuError(str(error)) from error
            previous = _project_ref(manifest_data.get("项目"))
            if previous == serial:
                stage = _manifest_stage(manifest_data)
                new_stage = _advance(new_stage, [stage])
                rel = _relative_of_manifest(home, manifest_path)
                if rel not in new_links:
                    new_links.append(rel)
                    summaries.append(rel)
                continue
            updated: dict[str, object] = dict(manifest_data)
            updated["项目"] = serial
            try:
                atomic.write(
                    manifest_path,
                    (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
            except OSError as error:
                raise XiangmuError(f"清单 {show(manifest_path)} 写不进去（{error.strerror or error}）。") from error
            stage = _manifest_stage(updated)
            new_stage = _advance(new_stage, [stage])
            rel = _relative_of_manifest(home, manifest_path)
            if rel not in new_links:
                new_links.append(rel)
            summaries.append(rel)

    stage_changed = new_stage != current.stage
    links_changed = new_links != list(current.links)
    topic_changed = bool(new_topic) and new_topic != current.topic
    if not summaries and not stage_changed and not links_changed and not topic_changed:
        return current

    project_path = current.path
    try:
        text = project_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise XiangmuError(f"项目页 {show(project_path)} 读不出来（{error.strerror or error}）。") from error
    if brain.frontmatter_span(text.split("\n")) is None:
        raise XiangmuError(f"项目页 {show(project_path)} 读不出 frontmatter。")
    text = brain.set_field(text, "更新", brain.today())
    if stage_changed:
        text = brain.set_field(text, "阶段", new_stage)
    if topic_changed:
        text = brain.set_field(text, "选题", new_topic)
    if links_changed:
        text = brain.set_list(text, "关联", new_links)
    entry = ""
    if summaries:
        entry = f"{brain.today()} {LOG_ACTOR}：挂到项目 {serial}：" + "、".join(summaries) + "。"
    elif stage_changed:
        entry = f"{brain.today()} {LOG_ACTOR}：阶段推进为「{new_stage}」（来自 {serial} 下已有的产物）。"
    if entry:
        text = brain.append_timeline(text, entry)
    try:
        brain.write(project_path, text)
    except brain.BrainError as error:
        raise XiangmuError(str(error)) from error
    return _refresh_stage_section(home, serial)


def set_stage(home: Path, project: str | Project, stage: str, *, note: str = "") -> Project:
    """推进或修改项目页的阶段，并在时间线追加一条；阶段清单随之刷新。"""
    if stage not in STAGES:
        raise XiangmuError(f"项目阶段要写成内容记录的阶段之一（{'、'.join(STAGES)}），收到的是「{stage}」。")
    current = _read_project(home, project)
    text = current.path.read_text(encoding="utf-8-sig", errors="replace")
    if brain.frontmatter_span(text.split("\n")) is None:
        raise XiangmuError(f"项目页 {show(current.path)} 读不出 frontmatter。")
    changed = stage != current.stage
    text = brain.set_field(text, "阶段", stage)
    text = brain.set_field(text, "更新", brain.today())
    suffix = f"（{note.strip()}）" if note.strip() else ""
    if changed or note.strip():
        text = brain.append_timeline(text, f"{brain.today()} {LOG_ACTOR}：阶段改为「{stage}」{suffix}。")
    try:
        brain.write(current.path, text)
    except brain.BrainError as error:
        raise XiangmuError(str(error)) from error
    return _refresh_stage_section(home, current.serial)


# ---- 聚合、未归类、补账 ----


def 聚合(home: Path, project: str | Project) -> dict[str, list[Artifact]]:
    """按「项目」字段扫大脑页与 deliverables/ 的 manifest，汇总成 阶段 → 产物列表。

    返回的字典按内容记录的阶段顺序排好，每个阶段都在（没有产物时是空列表）。
    """
    current = _read_project(home, project)
    serial = current.serial
    grouped: dict[str, list[Artifact]] = {stage: [] for stage in STAGES}

    root = brain.folder(home)
    if root.is_dir():
        for path in sorted(root.rglob("*.md")):
            try:
                relative = path.relative_to(root)
            except ValueError:
                continue
            parts = relative.parts
            if not parts or parts[0] == DOMAIN:
                continue
            if any(part.startswith(".") for part in parts):
                continue
            if _project_ref(brain.read_field(path, "项目")) != serial:
                continue
            artifact = _artifact_of_brain(home, path)
            grouped[artifact.stage].append(artifact)

    for manifest_path in _manifest_paths(home):
        try:
            manifest = deliverable_lib.read_manifest(manifest_path)
        except deliverable_lib.DeliverableError:
            continue
        if not _manifest_has_project(manifest, serial):
            continue
        artifact = _artifact_of_manifest(home, manifest_path, manifest)
        grouped[artifact.stage].append(artifact)

    for stage in STAGES:
        grouped[stage].sort(key=lambda item: item.path)
    return grouped


def 未归类(home: Path) -> list[Artifact]:
    """没有挂到任何项目的产物清单：大脑里的产物页与 deliverables/ 的 manifest。"""
    loose: list[Artifact] = []
    root = brain.folder(home)
    if root.is_dir():
        for domain in PRODUCT_DOMAINS:
            folder = root / domain
            if not folder.is_dir():
                continue
            for path in sorted(folder.rglob("*.md")):
                if _project_ref(brain.read_field(path, "项目")):
                    continue
                loose.append(_artifact_of_brain(home, path))
    for manifest_path in _manifest_paths(home):
        try:
            manifest = deliverable_lib.read_manifest(manifest_path)
        except deliverable_lib.DeliverableError:
            continue
        if _project_ref(manifest.get("项目")):
            continue
        loose.append(_artifact_of_manifest(home, manifest_path, manifest))
    loose.sort(key=lambda item: (_stage_index(item.stage), item.source, item.path))
    return loose


@dataclass(frozen=True)
class _TopicPage:
    path: Path
    serial: str
    title: str
    status: str
    platform: str


def _topic_pages(home: Path) -> list[_TopicPage]:
    root = brain.folder(home) / "xuanti"
    if not root.is_dir():
        return []
    found: list[_TopicPage] = []
    for path in sorted(root.glob("*.md"), key=lambda spot: int(spot.stem) if spot.stem.isdigit() else 10**9):
        if not path.stem.isdigit():
            continue
        title = brain.read_field(path, "标题") or path.stem
        found.append(
            _TopicPage(
                path=path,
                serial=f"{int(path.stem):03d}",
                title=title,
                status=brain.read_field(path, "状态") or "",
                platform=brain.read_field(path, "平台") or "",
            )
        )
    return found


def _product_brain_pages(home: Path) -> list[tuple[str, Path]]:
    root = brain.folder(home)
    pages: list[tuple[str, Path]] = []
    if not root.is_dir():
        return pages
    for domain in PRODUCT_DOMAINS:
        folder = root / domain
        if not folder.is_dir():
            continue
        for path in sorted(folder.rglob("*.md")):
            rel = "brain/" + path.relative_to(root).as_posix()
            pages.append((rel, path))
    pages.sort(key=lambda item: item[0])
    return pages


def _brain_page_topic_serial(path: Path, rel: str) -> str:
    """一页产物指向哪条选题：取自「关联选题」「选题」，或选题页自己的文件名。"""
    domain = _brain_domain_of(rel)
    if domain == "xuanti":
        serial = _topic_serial_of(path.stem)
        if serial:
            return serial
    for field in ("关联选题", "选题"):
        raw = brain.read_field(path, field) or ""
        for part in re.split(r"[；;]", raw):
            serial = _topic_serial_of(part)
            if serial:
                return serial
    return ""


def _brain_page_titles(path: Path) -> list[str]:
    titles: list[str] = []
    for field in ("标题", "选题"):
        value = (brain.read_field(path, field) or "").strip()
        if value and value not in titles:
            titles.append(value)
    return titles


def _match_brain_page(home: Path, path: Path, rel: str, projects: Sequence[Project]) -> Project | None:
    serial = _brain_page_topic_serial(path, rel)
    if serial:
        matched = _match_project_by_topic(projects, serial)
        if matched is not None:
            return matched
    titles = _brain_page_titles(path)
    matches: list[Project] = []
    for project in projects:
        if any(title == project.title for title in titles):
            if project not in matches:
                matches.append(project)
    return matches[0] if len(matches) == 1 else None


def _brain_pages_of_manifest(home: Path, manifest: Mapping[str, object]) -> list[Path]:
    raw = manifest.get("大脑页面")
    if not isinstance(raw, list):
        return []
    pages: list[Path] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            continue
        relative = item.strip()
        if relative.startswith("brain/"):
            spot = home / ".mmb" / relative
        else:
            spot = brain.folder(home) / relative
        if spot.is_file() and spot.suffix == ".md":
            pages.append(spot)
    return pages


def _match_manifest(
    home: Path,
    manifest: Mapping[str, object],
    manifest_path: Path,
    projects: Sequence[Project],
) -> Project | None:
    by_serial = {project.serial: project for project in projects}
    found: list[Project] = []
    for brain_path in _brain_pages_of_manifest(home, manifest):
        linked = _project_ref(brain.read_field(brain_path, "项目"))
        if linked in by_serial and by_serial[linked] not in found:
            found.append(by_serial[linked])
    if len(found) == 1:
        return found[0]
    if len(found) > 1:
        return None
    serial_refs: list[str] = []
    raw_topic = manifest.get("选题")
    if isinstance(raw_topic, str):
        serial_refs.append(_topic_serial_of(raw_topic))
    for brain_path in _brain_pages_of_manifest(home, manifest):
        rel = "brain/" + brain_path.relative_to(brain.folder(home)).as_posix()
        serial_refs.append(_brain_page_topic_serial(brain_path, rel))
    for serial in serial_refs:
        if not serial:
            continue
        matched = _match_project_by_topic(projects, serial)
        if matched is not None:
            return matched
    titles: list[str] = []
    title = _string_value(manifest.get("标题"))
    if title:
        titles.append(title)
    for brain_path in _brain_pages_of_manifest(home, manifest):
        for one in _brain_page_titles(brain_path):
            if one not in titles:
                titles.append(one)
    matches: list[Project] = []
    for project in projects:
        if any(one == project.title for one in titles):
            if project not in matches:
                matches.append(project)
    return matches[0] if len(matches) == 1 else None


def 补账(home: Path) -> Reconciliation:
    """给已有产物按选题编号或标题补挂项目；对不上的留在「未归类」，不硬凑。

    步骤：已经采纳/已拍的选题先保证有项目并把选题页挂上；大脑里的产物页按选题编号/标题找项目
    （引用了某条选题但还没有项目时顺手建一个）；交付物清单先看它关联的大脑页挂在哪、再看选题编号/标题。
    重复运行是幂等的：已经挂上的不动，不重复建项目、不重复写时间线。
    """
    created: list[str] = []
    attached: list[str] = []

    def record_create(project: Project) -> None:
        if project.serial not in created:
            created.append(project.serial)

    def record_attach(rel: str) -> None:
        if rel not in attached:
            attached.append(rel)

    # 1. 已采纳/已拍的选题：确保有项目，并把选题页挂上去
    for topic in _topic_pages(home):
        if topic.status not in ADOPTED_TOPIC_STATES:
            continue
        projects = find(home)
        project = _match_project_by_topic(projects, topic.serial)
        if project is None:
            before = {one.serial for one in projects}
            project = ensure_for_topic(home, topic.serial, title=topic.title, platform=topic.platform)
            if project.serial not in before:
                record_create(project)
        topic_rel = f"brain/xuanti/{topic.serial}.md"
        if brain.read_field(topic.path, "项目") != project.serial:
            attach(home, project.serial, brain_page=topic_rel)
            record_attach(topic_rel)

    # 2. 已经有项目、但还关联着选题页的：把选题页也挂上
    for project in list(find(home)):
        serial = _topic_serial_of(project.topic)
        if not serial:
            continue
        topic_path = brain.folder(home) / "xuanti" / f"{serial}.md"
        if topic_path.is_file() and brain.read_field(topic_path, "项目") != project.serial:
            rel = f"brain/xuanti/{serial}.md"
            attach(home, project.serial, brain_page=rel)
            record_attach(rel)

    # 3. 大脑里的产物页：按选题编号 / 标题找项目
    for rel, path in _product_brain_pages(home):
        if _project_ref(brain.read_field(path, "项目")):
            continue
        projects = find(home)
        project = _match_brain_page(home, path, rel, projects)
        if project is None:
            is_unadopted_topic = (
                _brain_domain_of(rel) == "xuanti"
                and (brain.read_field(path, "状态") or "") not in ADOPTED_TOPIC_STATES
            )
            topic_serial = _brain_page_topic_serial(path, rel)
            candidate_topic = brain.folder(home) / "xuanti" / f"{topic_serial}.md" if topic_serial else None
            if not is_unadopted_topic and candidate_topic is not None and candidate_topic.is_file():
                before = {one.serial for one in projects}
                project = ensure_for_topic(
                    home,
                    topic_serial,
                    title=brain.read_field(candidate_topic, "标题") or "",
                    platform=brain.read_field(candidate_topic, "平台") or "",
                )
                if project.serial not in before:
                    record_create(project)
                topic_rel = f"brain/xuanti/{topic_serial}.md"
                if brain.read_field(candidate_topic, "项目") != project.serial:
                    attach(home, project.serial, brain_page=topic_rel)
                    record_attach(topic_rel)
        if project is not None:
            attach(home, project.serial, brain_page=rel)
            record_attach(rel)

    # 4. 交付物清单：先看关联的大脑页挂在哪，再按选题编号 / 标题找项目
    for manifest_path in _manifest_paths(home):
        try:
            manifest = deliverable_lib.read_manifest(manifest_path)
        except deliverable_lib.DeliverableError:
            continue
        if _project_ref(manifest.get("项目")):
            continue
        project = _match_manifest(home, manifest, manifest_path, find(home))
        if project is None:
            continue
        attach(home, project.serial, manifest=manifest_path)
        record_attach(_relative_of_manifest(home, manifest_path))

    return Reconciliation(attached=tuple(attached), created=tuple(created), unclassified=tuple(未归类(home)))
