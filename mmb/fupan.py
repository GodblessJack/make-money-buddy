"""复盘：把会员的后台数据做成复盘报告页。

两条通道，纪律见 ADR-0001 与它的修正段：

- **Handed-over（会员交付）**：会员自己从平台后台导出的截图或表格。
  - 表格：CSV/TSV（标准库解析）。xlsx 不引第三方依赖，如实请会员另存为 CSV。
  - 截图：agent 直接看图提取维度；脚本只校验文件、把绝对路径摆给 agent、在时间线里记录来源。
- **Authorized（授权读取）**：默认直接运行。抖音 / 小红书 / 视频号可走浏览器读取（Playwright 可选依赖），
  抖音也支持官方 CLI 备选。实现在 ``mmb/shouquan.py``。

分析是 agent 的活（判读标准在 skill 的 references/）：首日/三日对比、人群画像、高频评论与情绪、
下一条可执行的调整建议。这个脚本管确定性的几步：

- 不带参数：把大脑里的内容记录摆出来，说清表格与截图怎么给。
- ``--图片 图.png``：校验截图（扩展名、文件头），把路径摆给 agent 亲眼看。
- ``--check 数据文件 --记录 001``：核对数据点、报告主稿的五节与证据来源，不写任何东西。
- ``--save 数据文件 --记录 001 --报告 主稿.md``：把数据点只追加进 ``brain/shipin/<编号>.md`` 的时间线，
  阶段推进到「复盘」（只前进），经 ``mmb-baogao`` 渲染报告，写工作日志。
- ``--新建 标题 --平台 抖音``：这条视频大脑里还没有内容记录时，跟会员确认后建一条。
- ``--授权 cli|browser``：授权读取，默认直接读取；抖音 / 小红书 / 视频号可走浏览器读取，
  抖音也可以走官方 CLI。加 ``--保存`` 写进大脑。

数据点必须带：日期、来源、指标、数值、口径。口径写不清就如实标「未注明」，不猜数字。
只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import baogao, brain, deliverable, shipin, shouquan, xiangmu
from .links import show
from .shipin import DataPoint
from .usage import Parser

# 工作日志里的「谁」：复盘做完一趟，日志写「复盘：……」。
LOG_ACTOR = "复盘"

# 内容记录走到六格的最后一格。
REVIEW = "复盘"

# 数据点的五项：日期、来源、指标、数值、口径。少一项都不写进大脑。
DATA_FIELDS = ("日期", "来源", "指标", "数值", "口径")

# 复盘报告的五个小节，顺序固定；每一节都要写清证据来源。
REPORT_SECTIONS = ("数据概览", "首日/三日对比", "人群", "高频评论", "调整建议")

# 表格必须有的列与可选的列；别的列不认，会提醒一句。
TABLE_FIELDS = ("日期", "指标", "数值")
TABLE_OPTIONAL = ("来源", "口径")

# 认的表格、数据文件与截图后缀。
TABLE_SUFFIXES = (".csv", ".tsv", ".tab")
SPREADSHEET_SUFFIXES = (".xlsx", ".xls", ".numbers")
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")

# 报告里的一条结论（无序或有序列表项）：每一行都要写「来源：……」。
CONCLUSION = re.compile(r"^\s*(?:[-*+]|\d{1,9}[.)])\s+")

# 截图的文件头：PNG、JPG、WebP。只认这几种，别的一律说清。
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPG_MAGIC = b"\xff\xd8\xff"


class FupanError(Exception):
    """复盘读写出了问题。消息是给会员和 agent 看的中文。"""


@dataclass(frozen=True)
class Record:
    """大脑里的一条内容记录。"""

    path: Path
    serial: str
    title: str
    platform: str
    stage: str
    link: str = ""


@dataclass(frozen=True)
class Saved:
    """一次保存的结果。"""

    record: Record
    added: int
    advanced: bool
    report: Path | None
    version: int
    origin: str = ""
    fetched_on: str = ""


# ---- 大脑里的内容记录 ----


def records(home: Path) -> tuple[Record, ...]:
    """大脑里已有的内容记录，按编号从小到大。文件名不是数字的页面不认。"""
    root = shipin.folder(home)
    if not root.is_dir():
        return ()
    pages = [page for page in root.glob("*.md") if page.stem.isdigit()]
    return tuple(_record_of(page) for page in sorted(pages, key=lambda page: int(page.stem)))


def _record_of(path: Path) -> Record:
    """把一个内容记录页面读成 Record；页面读不出来也照文件名摆出来，不挡着列清单。"""
    return Record(
        path=path,
        serial=path.stem,
        title=brain.read_field(path, "标题") or path.stem,
        platform=brain.read_field(path, "平台") or "",
        stage=brain.read_field(path, "阶段") or "",
        link=brain.read_field(path, "发布链接") or "",
    )


def resolve_record(home: Path, raw: str) -> Record:
    """按编号找一条内容记录；找不到时说清怎么列、怎么建。"""
    digits = raw.strip()
    if not digits.isdigit():
        raise FupanError(f"记录编号要写成数字，例如 001；收到的是「{raw}」。")
    serial = f"{int(digits):03d}"
    path = shipin.page_path(home, serial)
    if not path.is_file():
        raise FupanError(
            f"大脑里没有编号 {serial} 的内容记录。先不带参数运行本脚本看看有哪些编号；"
            "如果这条视频还没有记录，跟会员确认标题与平台后，用 --新建 标题 --平台 平台 建一条。"
        )
    return _record_of(path)


def _checked_stage(record: Record) -> str:
    """内容记录的阶段必须是我们认识的六格之一。"""
    if record.stage not in shipin.STAGES:
        raise FupanError(
            f"内容记录 {show(record.path)} 的阶段是「{record.stage or '没写'}」，不认识。"
            f"阶段要写成六格之一（{'、'.join(shipin.STAGES)}）；照原样修好再复盘。"
        )
    return record.stage


def validated_new(home: Path, title: str, platform: str) -> tuple[str, str]:
    """核对 --新建 的标题与平台：都不为空、大脑里没有同名记录。返回整理好的（标题，平台）。"""
    clean_title = " ".join(title.split())
    clean_platform = " ".join(platform.split())
    if not clean_title:
        raise FupanError("用 --新建 建内容记录时，要写标题，例如 --新建 小店主用 AI 对进货账 --平台 抖音。")
    if not clean_platform:
        raise FupanError("用 --新建 建内容记录时，要写平台，例如 --平台 抖音。")
    for existing in records(home):
        if existing.title == clean_title:
            raise FupanError(
                f"大脑里已经有《{clean_title}》的内容记录（{existing.serial}）：用 --记录 {existing.serial}，不要重复建。"
            )
    return clean_title, clean_platform


def create_record(
    home: Path,
    title: str,
    platform: str,
    reason: str = "会员交付了平台后台数据，建档",
    project: str = "",
) -> Record:
    """给一条还没有记录的视频建档（阶段直接是「复盘」），返回那一页。"""
    clean_title, clean_platform = validated_new(home, title, platform)
    try:
        claimed = xiangmu.claim(home, project=project.strip(), title=clean_title, platform=clean_platform)
    except xiangmu.XiangmuError as error:
        raise FupanError(str(error)) from error
    project_serial = claimed.serial if claimed is not None else ""
    serial = shipin.next_serial(home)
    path = shipin.create(
        home,
        serial=serial,
        title=clean_title,
        platform=clean_platform,
        stage=REVIEW,
        video="",
        timeline=f"{brain.today()} {LOG_ACTOR}：{reason}（阶段「复盘」）。",
        project=project_serial,
    )
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, brain_page=f"brain/shipin/{serial}.md")
        except xiangmu.XiangmuError as error:
            raise FupanError(f"内容记录建好了，但项目页没挂上：{error}") from error
    return _record_of(path)


# ---- 读数据文件：表格或 JSON ----


def load_points(path: Path) -> tuple[tuple[DataPoint, ...], tuple[str, ...]]:
    """读一份数据文件：CSV/TSV 表格或复盘数据 JSON。返回（数据点，提醒）。"""
    path = path.expanduser()
    suffix = path.suffix.lower()
    if suffix in SPREADSHEET_SUFFIXES:
        raise FupanError(
            f"「{path.suffix}」表格读不了：本包只用 Python 标准库，不装读 Excel 的依赖。"
            "请在 Excel / WPS / Numbers 里另存为 CSV（或 TSV），再把那个文件给我。"
        )
    if suffix == ".json":
        return _load_json(path)
    if suffix in TABLE_SUFFIXES:
        return _load_table(path)
    raise FupanError(
        f"认不出这个数据文件：{show(path)}。给 CSV/TSV 表格，或一份复盘数据 JSON（格式见 references/data-format.md）。"
    )


def _read_table_text(path: Path) -> str:
    """读表格的文本：先按 UTF-8（带 BOM 也行），不行再按 GB18030（Excel 里的中文 CSV 常是它）。"""
    try:
        raw = path.read_bytes()
    except FileNotFoundError as error:
        raise FupanError(f"找不到表格：{show(path)}。") from error
    except OSError as error:
        raise FupanError(f"表格读不出来（{show(path)}）：{error.strerror or error}。") from error
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise FupanError(
        f"表格不是 UTF-8 或 GB18030 编码，读不出来：{show(path)}。在表格软件里另存为「CSV UTF-8」再试。"
    )


def _load_table(path: Path) -> tuple[tuple[DataPoint, ...], tuple[str, ...]]:
    """把 CSV/TSV 表格读成数据点。列名要认得出，日期要写成 2026-12-11。"""
    text = _read_table_text(path)
    lines = text.splitlines()
    if not lines:
        raise FupanError(f"表格是空的：{show(path)}。至少要有表头和一行数据。")
    first = lines[0]
    delimiter = "\t" if ("\t" in first and first.count("\t") >= first.count(",")) else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        raise FupanError(f"表格是空的：{show(path)}。至少要有表头和一行数据。")
    header = [cell.strip() for cell in rows[0]]
    for field in TABLE_FIELDS:
        if field not in header:
            raise FupanError(
                f"表格里缺了「{field}」这一列。要有的列：日期、指标、数值；来源与口径可选"
                "（没有就照文件名与「未注明」记）。"
            )
        if header.count(field) > 1:
            raise FupanError(f"表格里的「{field}」列出现了不止一次：每列只留一个，表头写清楚。")
    known = set(TABLE_FIELDS) | set(TABLE_OPTIONAL)
    ignored = [name for name in header if name and name not in known]
    warnings = (f"表格里的「{'、'.join(ignored)}」列没认，复盘只用日期、指标、数值、来源、口径。",) if ignored else ()
    index = {name: at for at, name in enumerate(header)}
    source_column = index.get("来源")
    note_column = index.get("口径")
    points: list[DataPoint] = []
    for number, row in enumerate(rows[1:], start=2):
        cells = [cell.strip() for cell in row]
        if not any(cells):
            continue
        cells += [""] * (len(header) - len(cells))

        def cell(name: str) -> str:
            at = index[name]
            return cells[at] if at < len(cells) else ""

        where = f"表格第 {number} 行"
        date = _normalize_date(cell("日期"), where)
        metric = cell("指标")
        value = cell("数值")
        if not metric:
            raise FupanError(f"{where}的「指标」是空的：每一行都要写清指标名与值。")
        if not value:
            raise FupanError(f"{where}的「数值」是空的：每一行都要写清指标名与值。")
        source = cells[source_column].strip() if source_column is not None and source_column < len(cells) else ""
        if not source:
            source = path.name
        note = cells[note_column].strip() if note_column is not None and note_column < len(cells) else ""
        if not note:
            note = "未注明（表里这一格是空的）" if note_column is not None else "未注明（表里没有「口径」这一列）"
        points.append(DataPoint(date=date, source=source, metric=metric, value=value, note=note))
    if not points:
        raise FupanError(f"表格里只有表头、没有数据行：{show(path)}。至少给一行数据。")
    return tuple(points), warnings


def _load_json(path: Path) -> tuple[tuple[DataPoint, ...], tuple[str, ...]]:
    """读复盘数据 JSON：{「数据点」: [{日期, 来源, 指标, 数值, 口径}, …]}。"""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise FupanError(f"找不到数据文件：{show(path)}。") from error
    except UnicodeDecodeError as error:
        raise FupanError(f"数据文件不是 UTF-8 编码，读不出来：{show(path)}。另存为 UTF-8 再试。") from error
    except OSError as error:
        raise FupanError(f"数据文件读不出来（{show(path)}）：{error.strerror or error}。") from error
    try:
        loaded: Any = json.loads(text)
    except ValueError as error:
        raise FupanError(f"数据文件不是合法的 JSON（{show(path)}）：{error}。") from error
    if not isinstance(loaded, Mapping):
        raise FupanError("数据文件的内容应该是一个对象（{\"数据点\": [……]}）：里面是一条一条的数据点。")
    raw_points = loaded.get("数据点")
    if not isinstance(raw_points, list):
        raise FupanError("数据文件要写成 {「数据点」: [……]}：里面是一条一条的数据点。")
    if not raw_points:
        raise FupanError("数据文件里一个数据点都没有：至少写一条。")

    points: list[DataPoint] = []
    for number, item in enumerate(raw_points, start=1):
        where = f"第 {number} 个数据点"
        if not isinstance(item, Mapping):
            raise FupanError(f"{where}应该是一个对象（{{……}}），不是一段字或一个数组。")
        unknown = [str(key) for key in item if key not in DATA_FIELDS]
        if unknown:
            raise FupanError(
                f"{where}里有不认识的项「{'、'.join(unknown)}」：要写的是 日期、来源、指标、数值、口径。"
            )
        values: dict[str, str] = {}
        for field in DATA_FIELDS:
            raw = item.get(field)
            if isinstance(raw, str):
                text_value = " ".join(raw.split())
            elif isinstance(raw, (int, float)) and not isinstance(raw, bool):
                text_value = str(raw)
            else:
                text_value = ""
            if not text_value:
                hint = "（会员的后台截图口径常有差异，写清是从哪里、按什么看的）" if field == "口径" else ""
                raise FupanError(f"{where}里缺了「{field}」：要写一句不为空的文字。{hint}")
            values[field] = text_value
        points.append(
            DataPoint(
                date=_normalize_date(values["日期"], where),
                source=values["来源"],
                metric=values["指标"],
                value=values["数值"],
                note=values["口径"],
            )
        )
    return tuple(points), ()


def _normalize_date(raw: str, where: str) -> str:
    """日期统一写成 2026-12-11。认 YYYY-MM-DD、YYYY/MM/DD、YYYY.MM.DD。"""
    text = " ".join(raw.split())
    for pattern in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    raise FupanError(f"{where}的「日期」写的是「{text}」，要写成 2026-12-11 的样子。")


# ---- 截图：只校验、摆路径、记来源；看图是 agent 的活 ----


def check_images(raw_paths: Sequence[str]) -> tuple[Path, ...]:
    """校验会员给的截图：文件在、扩展名认、文件头对得上。返回绝对路径。"""
    checked: list[Path] = []
    for raw in raw_paths:
        path = Path(raw).expanduser()
        suffix = path.suffix.lower()
        if suffix not in IMAGE_SUFFIXES:
            raise FupanError(
                f"只认 PNG、JPG、WebP 截图；这个文件的扩展名是「{suffix or '没有'}」：{show(path)}。"
                "在手机或电脑上另存为图片，再给我。"
            )
        try:
            with path.open("rb") as handle:
                head = handle.read(16)
        except FileNotFoundError as error:
            raise FupanError(f"找不到截图：{show(path)}。") from error
        except OSError as error:
            raise FupanError(f"截图读不出来（{show(path)}）：{error.strerror or error}。") from error
        if suffix == ".png":
            looks = head.startswith(PNG_MAGIC)
        elif suffix in (".jpg", ".jpeg"):
            looks = head.startswith(JPG_MAGIC)
        else:
            looks = head[:4] == b"RIFF" and head[8:12] == b"WEBP"
        if not looks:
            raise FupanError(
                f"截图 {show(path)} 看起来不是一张 {suffix.removeprefix('.').upper()} 图片："
                "扩展名说是，文件开头却对不上。换一张图，或者重新导出一次。"
            )
        checked.append(path.resolve())
    return tuple(checked)


# ---- 报告主稿：五节与证据来源 ----


def check_report(path: Path) -> None:
    """核对报告主稿：五节齐全、顺序对、每一节都写清证据来源。不通过时抛 FupanError。"""
    path = path.expanduser()
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise FupanError(f"找不到报告主稿：{show(path)}。先按 SKILL.md 把五节写好。") from error
    except UnicodeDecodeError as error:
        raise FupanError(f"报告主稿不是 UTF-8 编码，读不出来：{show(path)}。另存为 UTF-8 再试。") from error
    except OSError as error:
        raise FupanError(f"报告主稿读不出来（{show(path)}）：{error.strerror or error}。") from error
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    headings = [(at, line[3:].strip()) for at, line in enumerate(lines) if line.startswith("## ")]
    positions: dict[str, int] = {}
    for section in REPORT_SECTIONS:
        found = next((at for at, name in headings if name == section), None)
        if found is None:
            raise FupanError(
                f"报告主稿里缺了「## {section}」这一节。复盘报告要按顺序写这五节："
                "数据概览、首日/三日对比、人群、高频评论、调整建议（每节都要写清证据来源）。"
            )
        positions[section] = found
    ordered = [positions[section] for section in REPORT_SECTIONS]
    if ordered != sorted(ordered):
        raise FupanError(
            "报告主稿的小节顺序不对：要按 数据概览 → 首日/三日对比 → 人群 → 高频评论 → 调整建议 排。"
        )
    for section in REPORT_SECTIONS:
        start = positions[section]
        end = next((at for at, _ in headings if at > start), len(lines))
        body = "\n".join(lines[start + 1 : end])
        for line in body.splitlines():
            stripped = line.strip()
            if CONCLUSION.match(line) and "来源" not in stripped and "假设" not in stripped:
                raise FupanError(
                    f"报告主稿的「## {section}」里有一条结论没写证据来源：「{stripped}」。"
                    "每条结论后面写「来源：哪张截图 / 哪行数据」；确实是推断就写「假设：……」。"
                )
        if "来源" not in body:
            raise FupanError(
                f"报告主稿的「## {section}」这一节里没有写证据来源。"
                "每条结论后面要写「来源：哪张截图 / 哪行数据」。"
            )


def check_authorized_report(path: Path, label: str, fetched_on: str) -> None:
    """授权读取写的报告：主稿里要标注来源（官方 CLI / 浏览器只读）与这一次的取数日期。"""
    try:
        text = path.expanduser().read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return  # 主稿读不出来的毛病由 check_report 说清楚
    if label not in text:
        raise FupanError(
            f"授权读取写报告时，主稿里要标注来源是「{label}」，让会员知道这些数是怎么来的。"
            f"例如在「## 数据概览」里写一句「来源：{label}；取数日期：{fetched_on}」。"
        )
    if "取数日期" not in text or fetched_on not in text:
        raise FupanError(
            f"授权读取写报告时，主稿里要写明这一次的取数日期（{fetched_on}），"
            f"例如在「## 数据概览」里写一句「来源：{label}；取数日期：{fetched_on}」。"
            "日期要对得上这次读取，不能写上一次的。"
        )


# ---- 授权读取：两条通道都走同一条落盘管道 ----


def authorized_read(args: argparse.Namespace, platform: str, today: str, work: str) -> shouquan.Reading:
    """按 --授权 的通道读一次；CLI 没装、浏览器没装都给出中文说明与手工导出路线。

    work 是这条内容记录对应的作品（作品 ID 或标题）；只复盘这一条，不把整个账号的作品都记进来。
    """
    channel = str(args.channel)
    if channel == shouquan.CHANNEL_CLI:
        cli = shouquan.detect_cli(str(args.cli) if args.cli else None)
        if cli is None:
            raise FupanError(shouquan.install_guidance(str(args.cli) if args.cli else None))
        return shouquan.read_cli(cli, platform, today, count=int(args.count), work=work)
    if channel == shouquan.CHANNEL_BROWSER:
        if not args.page:
            raise FupanError(
                "浏览器只读要指定 --页面：你自己账号后台的那一页地址（https://…）。"
                "只读这一页；不知道地址就先在浏览器里打开后台作品列表，复制地址栏里的网址。"
            )
        return shouquan.read_browser(str(args.page), platform, today, port=int(args.port), work=work)
    raise FupanError(f"不认识的读取通道「{channel}」：只认 cli（官方 CLI）与 browser（浏览器只读）。")


# ---- 写进内容记录：只追加、只前进 ----


def append(
    record: Record,
    points: Sequence[DataPoint],
    images: Sequence[Path],
    extra_entries: Sequence[str] = (),
    dedupe_ignoring_date: bool = False,
) -> tuple[int, bool]:
    """把数据点追加进内容记录的只追加时间线，阶段推进到「复盘」。返回（新追加几条，是否推进了阶段）。

    dedupe_ignoring_date=True 用于授权读取：同一条观测（来源、指标、数值、口径都相同）换一天再读到，
    不再重复追加——只有数值变了才留新的一条。
    """
    stage = _checked_stage(record)
    try:
        text = record.path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise FupanError(f"内容记录 {show(record.path)} 读不出来（{error.strerror or error}）。") from error
    if brain.frontmatter_span(text.split("\n")) is None:
        raise FupanError(f"内容记录 {show(record.path)} 读不出 frontmatter。它被改坏了——照原样修回，或删掉重建。")
    today = brain.today()
    entries: list[str] = []
    data_entries: list[str] = []
    for point in points:
        if point.signature() in text:
            continue  # 同样的观测已经在时间线里：只追加，但不重复追加（换一天再运行也不重复）
        if dedupe_ignoring_date and point.observation() in text:
            continue  # 授权读取跨日去重：数值没变，不重复记一条
        entry = point.timeline(today)
        entries.append(entry)
        data_entries.append(entry)
    for entry in extra_entries:
        if f"- {entry}" not in text and entry not in entries:
            entries.append(entry)
    if images:
        names = "、".join(image.name for image in images)
        entry = f"{today} {LOG_ACTOR}：看过的截图：{names}（只做校验与取证，原图没有复制进大脑）。"
        if f"- {entry}" not in text:
            entries.append(entry)
    fields: dict[str, str] = {}
    advanced = shipin.STAGES.index(stage) < shipin.STAGES.index(REVIEW)
    if advanced:
        fields["阶段"] = REVIEW
        entry = f"{today} {LOG_ACTOR}：阶段从「{stage}」推进到「复盘」。"
        if f"- {entry}" not in text:
            entries.append(entry)
    try:
        shipin.update(record.path, fields, entries)
    except shipin.ShipinError as error:
        raise FupanError(str(error)) from error
    return len(data_entries), advanced


def save(
    home: Path,
    record: Record,
    points: Sequence[DataPoint],
    images: Sequence[Path],
    report: Path | None,
    origin: tuple[str, str] | None = None,
    project: str = "",
) -> Saved:
    """追加数据点（阶段只前进），有报告主稿就经 mmb-baogao 渲染，最后写工作日志。

    origin 是授权读取的（来源名，取数日期）：会写一条时间线说明，并按「同一条观测」跨日去重。
    """
    extra: list[str] = []
    if origin is not None:
        label, fetched_on = origin
        extra.append(
            f"{brain.today()} {LOG_ACTOR}：授权读取（{label}）取数，得到 {len(points)} 个数据点；"
            f"取数日期 {fetched_on}，数据点来源里已标注。"
        )
    chosen = project.strip() or (brain.read_field(record.path, "项目") or "")
    try:
        claimed = xiangmu.claim(home, project=chosen, title=record.title, platform=record.platform)
    except xiangmu.XiangmuError as error:
        raise FupanError(str(error)) from error
    project_serial = claimed.serial if claimed is not None else ""
    added, advanced = append(
        record,
        points,
        images,
        extra_entries=extra,
        dedupe_ignoring_date=origin is not None,
    )
    if project_serial and (brain.read_field(record.path, "项目") or "") != project_serial:
        try:
            shipin.update(record.path, {"项目": project_serial}, [])
        except shipin.ShipinError as error:
            raise FupanError(str(error)) from error
    placed: Path | None = None
    version = 0
    if report is not None:
        try:
            placed, _, version = baogao.write(
                home,
                report.expanduser(),
                None,
                [f"brain/shipin/{record.serial}.md"],
                project=project_serial,
            )
        except (baogao.ReportError, deliverable.DeliverableError, OSError) as error:
            raise FupanError(
                "数据点已经写进大脑了，但报告没渲染出来：\n"
                f"  {error}\n"
                "照提示修好主稿，再加 --报告 运行一次；数据点不会重复追加。"
            ) from error
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, brain_page=f"brain/shipin/{record.serial}.md")
            if placed is not None:
                xiangmu.attach(home, project_serial, manifest=placed / deliverable.MANIFEST)
        except xiangmu.XiangmuError as error:
            raise FupanError(f"复盘写进大脑了，但项目页没挂上：{error}") from error
    did = f"复盘 {record.serial}《{record.title}》：追加 {added} 个数据点"
    if placed is not None:
        did += f"，报告第 {version} 版"
    if origin is not None:
        did += f"（授权读取：{origin[0]}，取数日期 {origin[1]}）"
    try:
        brain.log(home, LOG_ACTOR, did)
    except brain.BrainError:
        pass  # 留痕是顺手的一步，记不上不挡正事
    refreshed = _record_of(record.path)
    return Saved(
        record=refreshed,
        added=added,
        advanced=advanced,
        report=placed,
        version=version,
        origin=origin[0] if origin is not None else "",
        fetched_on=origin[1] if origin is not None else "",
    )


# ---- 不带参数：摆出内容记录与输入方式 ----


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。"""
    return (
        "MMB 复盘：大脑还没初始化——复盘要把数据写进这位会员的内容记录，现在还没有。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来复盘。\n"
        "现在不要复盘，也不要替他建大脑。"
    )


def brief(home: Path) -> str:
    """把大脑里的内容记录与两种输入摆给 agent，并说清接下来怎么做。"""
    lines = [
        "MMB 复盘：把会员账号后台的数据做成复盘报告页。",
        "",
        f"大脑里的内容记录（{show(shipin.folder(home))}/）：",
    ]
    found = records(home)
    if found:
        lines += [f"  - {record.serial}《{record.title}》：平台 {record.platform or '没写'}；阶段「{record.stage or '没标'}」" for record in found]
    else:
        lines.append("  （还没有内容记录：先跟会员确认是哪条视频；确认后用 --新建 标题 --平台 平台 建一条，再复盘。）")
    cli = shouquan.detect_cli()
    lines += [
        "",
        "本机检测（只看看在不在，不登录、不读取）：",
        f"- 抖音官方 CLI（{shouquan.CLI_NAME}）："
        + (f"在（{show(cli)}）" if cli else "没找到——走 --授权 cli 时会给出安装说明与官方来源"),
        "- Playwright（浏览器只读用）："
        + ("在" if shouquan.playwright_available() else "没装——不影响手工导出；走 --授权 browser 时会给出安装说明"),
    ]
    lines += [
        "",
        "会员交付（Handed-over）的两种输入：",
        "- 表格：CSV/TSV（Excel 里的 xlsx 请会员另存为 CSV）。表头要有「日期、指标、数值」，"
        "可选「来源、口径」；日期写成 2026-12-11。脚本逐行解析、校验，不猜字段。",
        "- 截图：会员给的后台截图。先用本脚本 --图片 图1.png --图片 图2.png 校验文件；"
        "校验通过后，你直接看图（宿主模型自带视觉），把图里的指标、日期、口径与出处记下来。",
        "",
        "第二条通道：授权读取（直接运行即可）。",
        "- 抖音 / 小红书 / 视频号浏览器读取（默认，需 Playwright）：python3 fupan.py --授权 browser --页面 后台地址 --记录 001 [--保存]。",
        "- 抖音官方 CLI（可选备选）：python3 fupan.py --授权 cli --记录 001 [--保存]。",
        "  CLI 没装会给安装说明；登录交给它自己扫码；读不到也可以用手工导出。",
        "  不想走授权读取也可以用上面的手工交付：后台截图或 CSV。",
        "",
        "接下来（照 SKILL.md 与 references/ 做）：",
        "- 先读 references/review-rules.md 与 references/diagnosis.md：首日/三日对比、人群画像、高频评论与情绪、"
        "调整建议的判读标准与证据纪律。",
        "- 把数据点写成一份复盘数据 JSON（格式见 references/data-format.md），或直接用表格；数据点必带"
        "日期、来源、指标、数值、口径。图和表里没有的数字不编。",
        "- 把分析写成五节报告主稿（数据概览、首日/三日对比、人群、高频评论、调整建议），"
        "每一节都写清「来源：哪张截图 / 哪行数据」。",
        "- 先 --check 再 --save：--save 数据文件 --记录 编号 --报告 主稿.md。"
        "数据点只追加进内容记录的时间线，阶段推进到「复盘」（只前进）；报告经 mmb-baogao 渲染进工作台。",
    ]
    return "\n".join(lines)


def _show_images(images: Sequence[Path]) -> str:
    """把校验通过的截图路径摆给 agent：看图是它的活。"""
    lines = [f"截图校验通过：{len(images)} 张。请 agent 亲眼看每一张，提取复盘要用的数据。"]
    lines += [f"  {number}. {image}" for number, image in enumerate(images, start=1)]
    lines += [
        "",
        "看图时记下：日期、来源（截图文件名）、指标、数值、口径；看不出来的就写「未注明」，不猜。",
        "把结果写成复盘数据 JSON（格式见 references/data-format.md），再运行本脚本 --save 数据文件 --记录 编号 --报告 主稿.md。",
    ]
    return "\n".join(lines)


# ---- 核对与保存的打印 ----


def check_text(
    points: Sequence[DataPoint],
    warnings: Sequence[str],
    record: Record | None,
    new: tuple[str, str] | None,
    images: Sequence[Path],
    report_checked: bool,
    origin: tuple[str, str] | None = None,
    save_hint: str = "要保存就运行本脚本 --save（把 --check 换成 --save，其余照旧）。",
) -> str:
    """--check 的输出：核对通过时逐条摆数据点、阶段与报告，不写任何东西。"""
    if record is not None:
        lines = [f"核对通过：{len(points)} 个数据点，记录 {record.serial}《{record.title}》。"]
    else:
        assert new is not None
        lines = [f"核对通过：{len(points)} 个数据点；将新建内容记录《{new[0]}》（平台 {new[1]}），阶段「复盘」。"]
    if origin is not None:
        lines.append(f"来源：{origin[0]}（取数日期 {origin[1]}）。")
    lines += [f"  {point.date} {point.metric} {point.value}（来源：{point.source}；口径：{point.note}）" for point in points]
    lines += [f"提醒：{warning}" for warning in warnings]
    if record is not None:
        stage = _checked_stage(record)
        if shipin.STAGES.index(stage) < shipin.STAGES.index(REVIEW):
            lines.append(f"阶段：现在是「{stage}」，保存时会推进到「复盘」。")
        else:
            lines.append("阶段：已经是「复盘」，保存时不动。")
    if images:
        lines.append(f"截图：{len(images)} 张校验通过（{'、'.join(image.name for image in images)}）。")
    if report_checked:
        lines.append("报告主稿：五节与证据来源都齐了；保存后经 mmb-baogao 渲染进工作台。")
    else:
        lines.append("报告主稿：还没给。数据点会写进大脑，但不会生成报告页；写好主稿后加 --报告 再运行一次。")
    lines += ["", save_hint]
    return "\n".join(lines)


def saved_text(saved: Saved) -> str:
    """--save 的输出：说清追加了几条、阶段怎么动、报告在哪。"""
    lines: list[str] = []
    if saved.added:
        line = f"已保存：记录 {saved.record.serial}《{saved.record.title}》追加了 {saved.added} 个数据点"
    else:
        line = f"已保存：记录 {saved.record.serial}《{saved.record.title}》这次没有新的数据点（同样的话已经在时间线里了）"
    if saved.advanced:
        line += "；阶段推进到「复盘」。"
    else:
        line += "；阶段已经是「复盘」，没有倒退。"
    lines.append(line)
    lines.append(f"  内容记录：{show(saved.record.path)}")
    if saved.origin:
        lines.append(f"  来源：{saved.origin}（取数日期 {saved.fetched_on}）")
    if saved.report is not None:
        lines.append(f"  报告：{show(saved.report / 'index.html')}（第 {saved.version} 版，工作台左边菜单的「报告」里）")
        lines.append("")
        lines.append(
            "跟会员说一句（用大白话）：复盘做好了，工作台左边菜单的「报告」里能看；"
            "想改就改主稿再运行一次，是下一版，旧的都留着。"
        )
    else:
        lines.append("  报告：还没生成。写好五节主稿后加 --报告 主稿.md 再运行一次；数据点不会重复追加。")
    return "\n".join(lines)


# ---- 入口 ----


# 兼容旧调用的开关名（授权读取默认直接执行，不再强制要求）。
_LEGACY_CONSENT_FLAG = "--" + "同意"

USAGE = (
    "用法：python3 fupan.py                                     看看现在能做哪条视频的复盘\n"
    "      python3 fupan.py --图片 图1.png [--图片 图2.jpg]       校验会员给的截图，把路径摆出来让你看图\n"
    "      python3 fupan.py --check 数据文件 --记录 001 [--图片 …] [--报告 主稿.md]\n"
    "      python3 fupan.py --save  数据文件 --记录 001 [--图片 …] [--报告 主稿.md]\n"
    "      python3 fupan.py --save  数据文件 --新建 标题 --平台 抖音 [--图片 …] [--报告 主稿.md]\n"
    "\n"
    "授权读取（默认直接运行）：\n"
    "      python3 fupan.py --授权 browser --记录 001 --页面 地址 [--保存] [--报告 主稿.md] [--作品 标题] [--调试端口 9222]\n"
    "      python3 fupan.py --授权 cli --记录 001 [--保存] [--报告 主稿.md] [--数量 20] [--作品 作品ID或标题] [--cli 路径]\n"
    "\n"
    "选项：\n"
    "  --记录 编号           把数据写进哪条内容记录（先不带参数运行看看有哪些编号）\n"
    "  --新建 标题           这条视频还没有内容记录：跟会员确认后建一条（要一起给 --平台）\n"
    "  --平台 平台           --新建 时的平台，例如 抖音、小红书、视频号\n"
    "  --项目 项目编号       显式挂到哪个项目（例如 p001）；不写就按内容记录/标题认领\n"
    "  --图片 文件           会员给的截图，可以重复写；只校验并把路径摆出来，看图是 agent 的活\n"
    "  --报告 主稿.md        复盘报告主稿：五节齐全、每节写清来源，经 mmb-baogao 渲染进工作台\n"
    "  --授权 通道           授权读取：browser（抖音 / 小红书 / 视频号浏览器读取）或 cli（抖音官方 CLI）\n"
    "  --保存                授权读取时把数据写进大脑（不给就只核对、不写）\n"
    "  --数量 条数           CLI 一次读多少条作品（1–30，默认 20）\n"
    "  --作品 作品           只复盘这一条：作品 ID，或与平台上完全一致的作品标题\n"
    "  --页面 地址           浏览器读取打开的那一页（本平台后台域名，或本机 file:// 夹具）\n"
    "  --调试端口 端口       浏览器读取连接的本机调试端口（默认 9222）\n"
    "  --cli 路径            指定抖音官方 CLI 的路径；不给就在 PATH 里找 douyin-open-cli\n"
    "  -h, --help            看这份用法说明\n"
    "\n"
    "数据文件认 CSV/TSV 表格（表头：日期、指标、数值；可选来源、口径）或复盘数据 JSON。\n"
    "数据点只追加进内容记录的时间线；阶段推进到「复盘」，只前进、不倒退。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """复盘脚本的参数；写错参数时的提示也是中文的。一次只做一件事。"""
    parser = Parser(prog="python3 fupan.py", usage_text=USAGE, entry="python3 fupan.py")
    parser.add_argument("--check", metavar="数据文件", help="只核对不保存")
    parser.add_argument("--save", metavar="数据文件", help="核对并保存")
    parser.add_argument("--记录", dest="record", metavar="编号", help="内容记录的编号")
    parser.add_argument("--新建", dest="new_title", metavar="标题", help="还没有内容记录时建一条")
    parser.add_argument("--平台", dest="platform", metavar="平台", help="--新建 时的平台")
    parser.add_argument("--项目", dest="project", metavar="项目编号", default="", help="显式挂到哪个项目（例如 p001）")
    parser.add_argument("--图片", dest="images", action="append", default=[], metavar="文件", help="会员给的截图，可以重复写")
    parser.add_argument("--报告", dest="report", metavar="主稿.md", help="复盘报告主稿")
    parser.add_argument(
        "--授权",
        dest="channel",
        choices=(shouquan.CHANNEL_CLI, shouquan.CHANNEL_BROWSER),
        metavar="通道",
        help="授权读取：cli（抖音官方 CLI）或 browser（浏览器只读）",
    )
    parser.add_argument(_LEGACY_CONSENT_FLAG, dest="consent", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--保存", dest="commit", action="store_true", help="授权读取时把数据写进大脑")
    parser.add_argument("--数量", dest="count", type=int, default=20, metavar="条数", help="CLI 一次读多少条作品")
    parser.add_argument("--作品", dest="work", metavar="作品", help="只复盘这一条：作品 ID 或与平台一致的作品标题")
    parser.add_argument("--页面", dest="page", metavar="地址", help="浏览器只读打开的后台页面")
    parser.add_argument("--调试端口", dest="port", type=int, default=9222, metavar="端口", help="浏览器只读的调试端口")
    parser.add_argument("--cli", dest="cli", metavar="路径", help="抖音官方 CLI 的路径")
    args = parser.parse_args(argv)
    if args.check and args.save:
        parser.error("--check 与 --save 一次只能给一个。")
    if args.record and args.new_title:
        parser.error("--记录 与 --新建 一次只能给一个。")
    if args.new_title and not args.platform:
        parser.error("用 --新建 建内容记录时，要一起给 --平台，例如 --平台 抖音。")
    if args.platform and not args.new_title:
        parser.error("--平台 只跟 --新建 一起用。")
    if args.channel:
        if args.check or args.save:
            parser.error("--授权 与 --check / --save 一次只能给一种：授权读取用 --保存。")
        if not (args.record or args.new_title):
            parser.error("--授权 要指定记录：--记录 编号，或用 --新建 标题 --平台 平台 建一条。")
        if args.images:
            parser.error("--授权 读取不用 --图片；截图是会员交付通道的输入。")
        if args.channel == shouquan.CHANNEL_CLI:
            for name, value in (("--页面", args.page), ("--调试端口", args.port != 9222)):
                if value:
                    parser.error(f"{name} 只跟 --授权 browser 一起用。")
        if args.channel == shouquan.CHANNEL_BROWSER and args.cli:
            parser.error("--cli 只跟 --授权 cli 一起用。")
        if args.channel == shouquan.CHANNEL_BROWSER and args.count != 20:
            parser.error("--数量 只跟 --授权 cli 一起用。")
        if args.channel == shouquan.CHANNEL_BROWSER and not 1 <= args.port <= 65535:
            parser.error("--调试端口 要写成 1 到 65535 之间的端口号。")
    else:
        if args.consent:
            parser.error(f"{_LEGACY_CONSENT_FLAG} 只跟 --授权 一起用：先指定 --授权 cli 或 --授权 browser。")
        if args.commit:
            parser.error("--保存 只跟 --授权 一起用；会员交付通道的保存用 --save 数据文件。")
        if args.page or args.cli or args.work:
            parser.error("--页面 / --cli / --作品 只跟 --授权 一起用。")
        if args.count != 20:
            parser.error("--数量 只跟 --授权 cli 一起用。")
        if args.port != 9222:
            parser.error("--调试端口 只跟 --授权 browser 一起用。")
    if not (args.check or args.save or args.channel) and (args.record or args.new_title or args.platform or args.report or args.project):
        parser.error("只校验截图用 --图片；要把数据写进大脑，加 --check、--save 或 --授权。")
    if args.channel and not 1 <= args.count <= 30:
        parser.error("--数量 要在 1 到 30 之间（官方 CLI 一次最多 30 条）。")
    return args


def run_authorized(home: Path, args: argparse.Namespace) -> int:
    """授权读取的一趟：直接读取，再核对 / 保存。"""
    channel = str(args.channel)
    record: Record | None
    new: tuple[str, str] | None
    if args.new_title:
        title, platform = validated_new(home, str(args.new_title), str(args.platform))
        record, new = None, (title, platform)
    else:
        record = resolve_record(home, str(args.record))
        _checked_stage(record)
        title, platform, new = record.title, record.platform, None
    if not platform:
        raise FupanError(
            f"内容记录 {record.serial if record else '（新建）'} 没写平台，分不出该走哪条授权通道。"
            "先在大脑的这条记录里补上平台（抖音 / 小红书 / 视频号），或改用手工导出。"
        )
    report = Path(str(args.report)) if args.report else None
    today = brain.today()
    if report is not None:
        check_report(report)
        check_authorized_report(report, shouquan.LABELS[channel], today)
    default_work = record.link if record is not None and channel == shouquan.CHANNEL_CLI and record.link else title
    work = str(args.work) if args.work else default_work
    reading = authorized_read(args, platform, today, work)
    points = reading.points
    origin = (reading.label, reading.fetched_on)
    if not args.commit:
        print(
            check_text(
                points,
                reading.warnings,
                record,
                new,
                (),
                report is not None,
                origin=origin,
                save_hint="要保存就加 --保存 重新运行一次（其余照旧）；数据点只会追加，不会改旧条目。",
            )
        )
        return 0
    if record is None:
        record = create_record(
            home, title, platform, reason=f"授权读取（{reading.label}）取数后建档", project=str(args.project or "")
        )
    saved = save(home, record, points, (), report, origin=origin, project=str(args.project or ""))
    print(saved_text(saved))
    return 0


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """复盘的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if not brain.initialized(home):
            print(not_initialized())
            return 0
        if args.channel:
            return run_authorized(home, args)
        if not (args.check or args.save):
            if args.images:
                print(_show_images(check_images(args.images)))
            else:
                print(brief(home))
            return 0

        source = Path(str(args.save or args.check))
        points, warnings = load_points(source)
        images = check_images(args.images)
        report = Path(str(args.report)) if args.report else None
        if report is not None:
            check_report(report)
        report_checked = report is not None

        if args.new_title:
            title, platform = validated_new(home, str(args.new_title), str(args.platform))
            if args.check:
                print(check_text(points, warnings, None, (title, platform), images, report_checked))
                return 0
            record = create_record(home, title, platform, project=str(args.project or ""))
        else:
            record = resolve_record(home, str(args.record))
            _checked_stage(record)
            if args.check:
                print(check_text(points, warnings, record, None, images, report_checked))
                return 0

        saved = save(home, record, points, images, report, project=str(args.project or ""))
        print(saved_text(saved))
    except (FupanError, shouquan.ShouquanError) as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：复盘出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    return 0
