"""内容记录：大脑里 `brain/shipin/` 下的「我的内容记录」——每条制作/发布的视频一文件。

字段照设计稿的数据模型表（docs/design/2026-12-10-mmb-v1-total-review.md）：标题、平台、
发布链接、日期、**阶段状态（主线六格，外加发布后的「已发布」）**、关联逐字稿/成片/封面/文案。
剪辑创建，发布推进到「已发布」，复盘追加数据；问问读 frontmatter 的「阶段」知道会员的每条视频
走到了哪一格（mmb/wenwen.py 已经会读，schema 的「阶段」字段名跟它对齐）。页面沿用大脑的双层约定：
frontmatter 放结构化字段，正文是当前的结论，底部是只追加的时间线。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import brain
from .links import show

# 阶段状态：主线循环的六格，外加成片发出去之后的「已发布」（发布 skill 推进到它）。
# 顺序就是一条视频往前走的方向；复盘仍排在最后，发布之后还能继续复盘。
STAGES = ("选题", "拆解", "逐字稿", "制作", "剪辑", "已发布", "复盘")

# 「发出去」这一格。发布 skill 用它，复盘用它判断阶段是否还要往前推。
PUBLISHED = "已发布"

# 数据点追加进内容记录时间线时，条目前面写「谁」。
DATA_POINT_ACTOR = "复盘"


@dataclass(frozen=True)
class DataPoint:
    """一个数据点：哪一天、从哪来、什么指标、多少、按什么口径看的。

    会员交付与授权读取两条通道共用这一个类型；来源里写的是哪张截图、哪行表格、
    官方 CLI 的哪条作品，还是浏览器只读读到的哪条作品。
    """

    date: str
    source: str
    metric: str
    value: str
    note: str

    def signature(self) -> str:
        """数据点本身的内容（不含追加日期）：判断同样的观测是不是已经在时间线里。"""
        return (
            f"数据点 {self.date}（来源：{self.source}）"
            f"{self.metric} {self.value}（口径：{self.note}）"
        )

    def observation(self) -> str:
        """不带日期的观测内容：授权读取跨日去重时，同一条观测不再重复追加。"""
        return f"（来源：{self.source}）{self.metric} {self.value}（口径：{self.note}）"

    def timeline(self, today: str) -> str:
        """写进内容记录时间线的一行。"""
        return f"{today} {DATA_POINT_ACTOR}：{self.signature()}"

# frontmatter 里关联四件套的字段名（设计稿：关联逐字稿/成片/封面/文案）。
LINK_FIELDS = ("关联逐字稿", "成片", "封面", "文案")


class ShipinError(Exception):
    """内容记录写不进去。消息是给会员和 agent 看的中文。"""


def folder(home: Path) -> Path:
    """内容记录住的目录。"""
    return brain.folder(home) / "shipin"


def page_path(home: Path, serial: str) -> Path:
    """一条内容记录的页面。"""
    return folder(home) / f"{serial}.md"


def next_serial(home: Path) -> str:
    """下一条内容记录的编号：现有最大的加一，至少从 001 起。"""
    numbers: list[int] = []
    root = folder(home)
    if root.is_dir():
        for page in root.glob("*.md"):
            if page.stem.isdigit():
                numbers.append(int(page.stem))
    return f"{max(numbers, default=0) + 1:03d}"


def create(
    home: Path,
    *,
    serial: str,
    title: str,
    platform: str,
    stage: str,
    video: str,
    script: str = "",
    link: str = "",
    cover: str = "",
    copy: str = "",
    timeline: str,
    project: str = "",
) -> Path:
    """给一条视频建内容记录（brain/shipin/<编号>.md），返回那一页的位置。

    stage 是主线六格之一或「已发布」；video/script/cover/copy 是关联四件套（相对 ~/.mmb/ 的路径），
    还没有的留空；link 是发布链接，没发留空。timeline 是时间线的第一条（谁：做了什么）。
    project 是所属项目的编号（如 p001），给了就写进 frontmatter 的「项目」。
    已经存在同一编号的页面时不覆盖——那是另一条视频了，调用方该走 update。
    """
    if stage not in STAGES:
        raise ShipinError(
            f"阶段要写六格之一或发布后的「已发布」（{'、'.join(STAGES)}），收到的是「{stage}」。"
        )
    path = page_path(home, serial)
    if path.exists():
        raise ShipinError(f"内容记录 {show(path)} 已经在了——同一编号是另一条视频，要改它用 update。")
    today = brain.today()
    fields: dict[str, str] = {
        "页面": "内容记录",
        "标题": title,
        "平台": platform,
        "发布链接": link,
        "日期": today,
        "更新": today,
        "阶段": stage,
        "关联逐字稿": script,
        "成片": video,
        "封面": cover,
        "文案": copy,
    }
    if project:
        fields["项目"] = project
    text = brain.page(
        fields,
        f"内容记录：{title}",
        f"一条制作中的视频：{today} 建档，走到「{stage}」这一格。"
        "复盘往里写数据；发布链接、封面、文案由后面的工序补上。",
        [
            ("关联", [f"逐字稿：{script}" if script else "逐字稿：（未关联）", f"成片：{video}", f"封面：{cover or '（还没有）'}", f"文案：{copy or '（还没有）'}"]),
            ("数据", ["（复盘往里写：首日、三日……）"]),
        ],
        [timeline],
    )
    brain.write(path, text)
    return path


def merge_link(old: str | None, marker: str, new: str) -> str:
    """内容记录里某一栏关联页面的值：同一个来源（marker，如 `/mmb-fengmian-douyin/`）只留最新的一条，
    别的条目原样留着，各项之间用「；」隔开。封面、文案都照这个合并不倒退。"""
    kept = [part for part in (old or "").split("；") if part.strip() and marker not in part]
    return "；".join([*kept, new])


def update(path: Path, fields: Mapping[str, str | Sequence[str]], timeline: str | Sequence[str]) -> None:
    """改一条内容记录的字段（frontmatter），并在时间线末尾追加一条或几条。别的行一个字不动。

    timeline 给一段文字时追加一条；给一串时按顺序各追加一条（复盘一次追加多个数据点）。
    字段值给一串字符串时写成 frontmatter 数组（如标签）。
    """
    entries = [timeline] if isinstance(timeline, str) else list(timeline)
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise ShipinError(f"内容记录 {show(path)} 读不出来（{error.strerror or error}）。") from error
    if brain.frontmatter_span(text.split("\n")) is None:
        raise ShipinError(f"内容记录 {show(path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
    for key, value in fields.items():
        if isinstance(value, str):
            text = brain.set_field(text, key, value)
        else:
            text = brain.set_list(text, key, list(value))
    text = brain.set_field(text, "更新", brain.today())
    for entry in entries:
        text = brain.append_timeline(text, entry)
    brain.write(path, text)
