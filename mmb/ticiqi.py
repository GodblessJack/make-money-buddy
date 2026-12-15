"""提词器：把大脑里的逐字稿导入工作台里的「提词器页」，照着稿子跟读录制。

写稿与改稿是逐字稿 skill 的事；这个脚本管确定性的那几步：

- 不带参数：把大脑里有哪些逐字稿、哪一稿已定稿、提词器的运行资产全不全摆给 agent 看。
- ``--import [稿号]``：从 ``~/.mmb/brain/zhuizigao/`` 取一版正文（默认定稿；没有定稿就取最新的），
  生成工作台里的「提词器页」交付物，并在工作日志留一条。
- ``--assets``：只检查本地语音资产，不生成页面。

提词器页只在工作台里用：本地语音（Vosk）是几十 MB 的 WASM / 模型文件，
不复制进每一份交付物，而是由工作台的 ``/assets/mmb-ticiqi/`` 从 skill 目录端出来；麦克风
也要求 127.0.0.1 这个安全上下文。语音在本机处理。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from . import brain, deliverable, theme, zhuizigao
from .links import show
from .usage import entry_command

# 这个 skill 的名字；交付物按它分目录，工作台按它端运行资产。
SKILL = "mmb-ticiqi"

# 交付物的类型：工作台左菜单里的分组名。
KIND = "提词器页"

# 运行资产由工作台从 skill 目录端出来，页面按这个前缀引用。
RUNTIME_PREFIX = f"/assets/{SKILL}/"

# 运行资产的全部文件：脚本与语音模型。清单的「运行资产」照着它写，交付物判定照它放行。
RUNTIME_FILES = (
    "netguard.js",
    "vosk.js",
    "vosk-model.tar.gz",
)

# 页面模板在 skill 目录里的位置。
PAGE_DIR = Path("assets") / "page"
RUNTIME_DIR = Path("assets") / "runtime"

# 定稿的写法与逐字稿 skill 一致。
STAGE_FINAL = zhuizigao.STAGE_FINAL

# 提词器页的编号就是逐字稿的稿号；目录名是 <稿号>-v<提词器版本>。
PAGE_NAME = re.compile(r"^(\d+)-v(\d+)$")

# 大字标题别把整页撑破：超过就截短。
TITLE_LIMIT = 80


class TiciqiError(Exception):
    """这一趟提词器做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 大脑里的逐字稿：选哪一版导进提词器 ----


@dataclass(frozen=True)
class Source:
    """一版可以导进提词器的逐字稿：稿号、版本、标题、阶段、页面位置与正文。"""

    serial: str
    version: int
    title: str
    stage: str
    path: Path
    text: str

    @property
    def label(self) -> str:
        stage = self.stage or "没标阶段"
        return f"{self.serial}《{self.title}》第 {self.version} 版（{stage}）"


def all_sources(root: Path) -> list[Source]:
    """大脑里每一版逐字稿，都读成 Source（正文读不出来时跳过，留给会员自己看）。"""
    found: list[Source] = []
    for serial, versions in zhuizigao.versions(root).items():
        for version, path in versions:
            title = brain.read_field(path, "标题") or path.stem
            stage = brain.read_field(path, "阶段") or ""
            try:
                text = body_at(path)
            except TiciqiError:
                continue
            found.append(Source(serial, version, title, stage, path, text))
    return found


def latest_of(all_versions: Sequence[Source], serial: str) -> Source | None:
    """某一稿最新的一版；没有这一稿返回 None。"""
    same = [source for source in all_versions if source.serial == serial]
    return max(same, key=lambda source: source.version) if same else None


def choose(all_versions: Sequence[Source], asked: str) -> Source:
    """挑要导入的那一版：给了稿号就是那一稿最新的一版；没给就优先已定稿，没有定稿再取最新的一版。

    「优先已定稿」看的是全部版本，不只是每一稿的最新版：会员可能定稿后又存了新草稿，
    这时提词器仍应该拿他认可过的那一版。
    """
    if asked:
        serial = f"{int(asked):03d}"
        same = [source for source in all_versions if source.serial == serial]
        if not same:
            raise TiciqiError(
                f"大脑里没有稿号 {serial} 的逐字稿。先运行 /mmb-zhuizigao 写一版；"
                "不给稿号运行本脚本时，会列出大脑里已有的稿子。"
            )
        finals = [source for source in same if source.stage == STAGE_FINAL]
        return max(finals or same, key=lambda source: source.version)
    if not all_versions:
        raise TiciqiError("大脑里还没有逐字稿。先运行 /mmb-zhuizigao 写一版，再回来运行本脚本 --import。")
    finals = [source for source in all_versions if source.stage == STAGE_FINAL]
    pool = finals or all_versions
    return max(pool, key=lambda source: (int(source.serial), source.version))


def body_at(path: Path) -> str:
    """一页逐字稿里的正文：``## 正文`` 这一节；``### 小节名`` 变成一行小标题，其余原样。"""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError as error:
        raise TiciqiError(f"逐字稿页面 {show(path)} 读不出来（{error.strerror or error}）。") from error
    span = brain.section_span(lines, "## 正文")
    if span is None:
        raise TiciqiError(f"逐字稿页面 {show(path)} 里找不到「## 正文」这一节；这一页可能被改坏了，先修好再导入。")
    first, last = span
    rows: list[str] = []
    for line in lines[first + 1 : last]:
        stripped = line.rstrip()
        if stripped.startswith("### "):
            rows.append(stripped[4:].strip())
        else:
            rows.append(stripped)
    text = "\n".join(rows).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    if not zhuizigao.spoken_length(text):
        raise TiciqiError(f"逐字稿页面 {show(path)} 的正文是空的（或没有能念的字）；先在逐字稿 skill 里把正文写出来。")
    return text


# ---- 运行资产：在不在、有多大 ----


def missing_runtime(skill: Path) -> list[str]:
    """skill 目录里缺了哪些运行资产；空列表表示齐了。"""
    folder = skill / RUNTIME_DIR
    return [name for name in RUNTIME_FILES if not (folder / name).is_file()]


def runtime_size(skill: Path) -> int:
    """运行资产一共多少字节（缺的不算）。"""
    folder = skill / RUNTIME_DIR
    total = 0
    for name in RUNTIME_FILES:
        try:
            total += (folder / name).stat().st_size
        except OSError:
            continue
    return total


def megabytes(size: int) -> str:
    return f"{size / (1024 * 1024):.1f} MB"


def asset_lines(skill: Path) -> list[str]:
    """运行资产的状态：齐不齐、一共多大、缺了哪个。"""
    missing = missing_runtime(skill)
    lines = [f"提词器的运行资产：{len(RUNTIME_FILES) - len(missing)}/{len(RUNTIME_FILES)} 个，共 {megabytes(runtime_size(skill))}（随 MMB 发布包，本地运行）。"]
    if missing:
        lines.append(f"  缺了：{'、'.join(missing)}。语音会不可用，页面仍能匀速滚动。")
    lines.append("  语音：Vosk 中文 small 0.22。")
    return lines


# ---- 提词器页：一个交付物，编号跟逐字稿的稿号一致 ----


def existing_versions(home: Path, serial: str) -> list[int]:
    """这个稿号已经有哪几版提词器页（目录名就是稿号-v版本）。"""
    folder = deliverable.folder(home) / SKILL
    versions: list[int] = []
    if folder.is_dir():
        for child in folder.iterdir():
            matched = PAGE_NAME.match(child.name)
            if matched and child.is_dir() and matched.group(1) == serial:
                versions.append(int(matched.group(2)))
    return sorted(versions)


def next_version(home: Path, serial: str) -> int:
    return max(existing_versions(home, serial), default=0) + 1


def page_files(skill: Path) -> tuple[str, str, str]:
    """页面模板的三样：HTML、样式、脚本。缺了说清是哪个文件。"""
    pieces: list[str] = []
    for name in ("index.html", "styles.css", "app.js"):
        path = skill / PAGE_DIR / name
        try:
            pieces.append(path.read_text(encoding="utf-8"))
        except OSError as error:
            raise TiciqiError(
                f"提词器页的模板 {show(path)} 读不出来（{error.strerror or error}）。"
                "这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。"
            ) from error
    return pieces[0], pieces[1], pieces[2]


def script_tags(skill: Path) -> str:
    """页面要加载的同源运行脚本；资产不全时一个都不挂，让页面退回匀速滚动。"""
    if missing_runtime(skill):
        return ""
    return "\n".join(
        [
            f'<script src="{RUNTIME_PREFIX}netguard.js"></script>',
            f'<script src="{RUNTIME_PREFIX}vosk.js"></script>',
        ]
    )


def boot_script(source: Source, page_version: int, skill: Path) -> str:
    """把导入的这一版稿子交给页面里的 app.js。"""
    missing = missing_runtime(skill)
    data = {
        "id": f"{source.serial}-v{page_version}",
        "text": source.text,
        "title": source.title,
        "serial": source.serial,
        "scriptVersion": source.version,
        "stage": source.stage or "没标阶段",
        "source": f"导入自{source.serial}《{source.title[:TITLE_LIMIT]}》第 {source.version} 版 · {source.stage or '没标阶段'}",
        "missing": missing,
    }
    packed = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return f"window.MMB_TELEPROMPTER = {packed};"


def render(skill: Path, source: Source, page_version: int) -> str:
    """把模板和这一版稿子合成一页自包含的 HTML（运行脚本是同源的本地资产，由清单声明）。"""
    template, style, app = page_files(skill)
    title = f"提词器：{source.title[:TITLE_LIMIT]}（第 {source.version} 版）"
    html = template.replace("{{TITLE}}", escape(title, quote=True))
    html = html.replace("{{LOGO}}", theme.logo_data_uri())
    html = html.replace("{{STYLE}}", theme.css(True) + "\n" + style)
    html = html.replace("{{RUNTIME}}", script_tags(skill))
    html = html.replace("{{BOOT}}", boot_script(source, page_version, skill))
    html = html.replace("{{APP}}", app)
    return html


def manifest_for(source: Source, page_version: int, skill: Path) -> dict[str, object]:
    """提词器页的清单：除了交付物的八个字段，另记「运行资产」与「摘要」。"""
    return {
        "标题": f"提词器：{source.title[:TITLE_LIMIT]}",
        "类型": KIND,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": page_version,
        "编号": source.serial,
        "大脑页面": [f"brain/{brain.SCRIPT_DOMAIN}/{source.path.name}"],
        "摘要": f"导入《{source.title[:TITLE_LIMIT]}》第 {source.version} 版（{source.stage or '没标阶段'}）",
        "运行资产": [f"{RUNTIME_PREFIX}{name}" for name in RUNTIME_FILES],
    }


def import_script(home: Path, skill: Path, asked: str) -> str:
    """把选定的一版逐字稿做成提词器页：交付物一页、工作日志一条。"""
    source = choose(all_sources(brain.folder(home)), asked)
    page_version = next_version(home, source.serial)
    html = render(skill, source, page_version)
    manifest = manifest_for(source, page_version, skill)
    name = f"{source.serial}-v{page_version}"
    try:
        placed = deliverable.write(home, SKILL, name, manifest, html)
    except deliverable.DeliverableError as error:
        raise TiciqiError(
            f"提词器页没写进去：\n{error}\n这是 MMB 自己的毛病：运行诊断（/mmb-zhenduan）查清卡在哪。"
        ) from error
    except OSError as error:
        raise TiciqiError(f"提词器页没写进 {show(deliverable.place(home, SKILL, name))}：{error}。看看家目录是不是有写入权限。") from error
    unlogged = ""
    try:
        brain.log(home, "提词器", f"把《{source.title}》第 {source.version} 版导入提词器页（第 {page_version} 版）")
    except brain.BrainError as error:
        unlogged = f"工作日志没记上（{error}），不影响这一页；问问看不到「最近做了提词器页」这一条。\n"
    missing = missing_runtime(skill)
    head = [
        f"已生成提词器页：《{source.title}》第 {source.version} 版（{source.stage or '没标阶段'}）→ 提词器第 {page_version} 版。",
        f"  页面：{show(placed / 'index.html')}",
        f"  来源：{show(source.path)}",
        "",
        f"打开它：在 MMB 的目录里运行 {entry_command('workbench')}，在工作台左边点「提词器页」。",
        "  提词器页只在工作台里用：本地语音资产由工作台从 127.0.0.1 端出来，麦克风也需要这个安全上下文；直接双击网页文件打不开语音。",
    ]
    if missing:
        head.append(f"  注意：运行资产缺了 {'、'.join(missing)}——这一页只能匀速滚动，补全资产后重新生成。")
    tail = [
        "",
        "跟会员说一句（用大白话）：提词器页做好了，在工作台左边「提词器页」里；点「开始跟读」、允许麦克风，说「开始」就跟着你的语速滚。"
        "想换一版稿子，回到对话里说，再运行 --import。",
    ]
    if unlogged:
        tail.insert(0, unlogged)
    return "\n".join([*head, *asset_lines(skill), *tail])


def brief(home: Path, skill: Path) -> str:
    """不带参数：把大脑里的稿子与提词器资产摆给 agent，并说清下一步。"""
    root = brain.folder(home)
    sources = all_sources(root)
    parts = [
        "MMB 提词器：把大脑里的一版逐字稿导入工作台里的「提词器页」，照着它跟读录制。",
        "",
    ]
    parts += asset_lines(skill)
    parts += ["", f"大脑里的逐字稿（{show(root / brain.SCRIPT_DOMAIN)}/，每一稿列最新的一版）："]
    if sources:
        for serial in sorted({source.serial for source in sources}, key=int):
            latest = latest_of(sources, serial)
            if latest is None:
                continue
            finals = [source for source in sources if source.serial == serial and source.stage == STAGE_FINAL]
            mark = "；有定稿" if finals else ""
            parts.append(f"  - {latest.label}{mark}")
    else:
        parts.append("  （还没有逐字稿）")
    parts += [
        "",
        "接下来（照 SKILL.md 做）：",
        "- 会员说了用哪一稿（稿号），运行本脚本 --import <稿号>；没说就运行 --import，默认优先已定稿，没有定稿再取最新的一版。",
        f"- 生成以后让会员运行 {entry_command('workbench')}，在工作台左边点「提词器页」。",
        "- 会员要改稿：不在这里改，回到 /mmb-zhuizigao 改出下一版，再回来 --import。",
    ]
    return "\n".join(parts)


def not_initialized() -> str:
    return (
        "MMB 提词器：大脑还没初始化——提词器要用会员自己写好的逐字稿，现在还没有。\n"
        "照实跟会员说：先运行 /mmb-caifang 做初始化，再用 /mmb-zhuizigao 写一版稿子，然后回来做提词器。\n"
        "现在不要生成提词器页，也不要替他建大脑。"
    )


# ---- 命令行 ----


USAGE = (
    "用法：python3 ticiqi.py                  看看大脑里有哪些逐字稿、运行资产全不全\n"
    "      python3 ticiqi.py --import         导入一版逐字稿（默认已定稿；没有定稿就取最新）\n"
    "      python3 ticiqi.py --import 稿号    导入指定稿号的最新一版（例如 001）\n"
    "      python3 ticiqi.py --assets         只检查本地语音资产，不生成页面\n"
    "\n"
    f"提词器页只在工作台里用：运行 {entry_command('workbench')} 打开。\n"
    "\n"
    "选项：\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    from .usage import Parser

    parser = Parser(prog="python3 ticiqi.py", usage_text=USAGE, entry="python3 ticiqi.py")
    parser.add_argument("--import", dest="import_", nargs="?", const="", metavar="稿号", help="导入一版逐字稿")
    parser.add_argument("--assets", action="store_true", help="只检查运行资产")
    args = parser.parse_args(list(argv))
    return args


def run(repo: Path, skill: Path, home: Path, argv: Sequence[str]) -> int:
    """提词器的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if args.assets:
            said = "\n".join(asset_lines(skill))
        elif not brain.initialized(home):
            said = not_initialized()
        elif args.import_ is not None:
            asked = str(args.import_).strip()
            if asked and not asked.isdigit():
                raise TiciqiError("稿号应该是数字，例如 001——它是大脑里这一稿的编号，不给稿号运行时列在「大脑里的逐字稿」里。")
            said = import_script(home, skill, asked)
        else:
            said = brief(home, skill)
    except TiciqiError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：提词器出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
