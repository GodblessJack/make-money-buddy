"""逐字稿：给一个选题，把大脑里的定位、口吻、对标档案与专名表摆给 agent 去写稿；稿子写好后算时长、查提示、存进大脑、生成交付物。

写稿本身是 agent 照 SKILL.md 做的。这个脚本管确定性的那几步：

- 不带参数：把写稿要用的东西摆出来（画像、人设、账号档案、我的生意/品味、自己爆款、对标档案、已写过的稿与防重复、时长怎么算）。
- ``--check 稿子文件``：只核对不保存——按口播字数和语速算预计总时长，查未完成占位（正稿硬门禁）、违禁词、专名、换气、引文和几道能机械查的闸门。
- ``--save 稿子文件``：核对之后存进大脑（``brain/zhuizigao/<稿号>-v<版本>.md``）、生成交付物、在工作日志留一条。
- ``--approve 稿号``：会员认可了，把这一稿最新的一版标成已定稿。
- ``--record-actual 稿号 文本文件``：录后对照回流——把会员实际念出来的口播文字原样存进大脑，附统计供下次参考。

会员的稿子保存在他自己的电脑上。只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path

from . import brain, deliverable, theme, xiangmu
from .links import show
from .text import flatten

# 这个 skill 的名字；交付物按它分目录。
SKILL = "mmb-zhuizigao"

# 工作台同源本地回写接口：逐字稿页改完点「保存为新一版」直接发到这里。
LOCAL_APIS: tuple[str, ...] = ("/api/zhuizigao/save",)

# 违禁词提示表：skill 目录里的 banned-words.md（通用的风险说法；会员自己的禁用词在账号档案里）。
WORDS_FILE = "banned-words.md"

# 大脑里逐字稿页面的名字：<稿号>-v<版本>.md
PAGE_NAME = re.compile(r"^(\d+)-v(\d+)\.md$")

# 逐字稿页面的阶段：写出来是草稿，会员说可以了才是已定稿（问问读它知道这条稿走到哪了）。
STAGE_DRAFT = "草稿"
STAGE_FINAL = "已定稿"

# 正常说话的语速：每分钟 240 个口播字（每秒 4 个字）。账号档案的 frontmatter 里写了「语速」就用会员的。
DEFAULT_RATE = 240.0
RATE_RANGE = (60.0, 600.0)  # 每分钟 1 个字到 10 个字：出了这个范围多半是写错了

# 成片的倍速：账号档案的「默认倍速」（比如默认加快到 1.1 倍）；没写就是原速。
DEFAULT_SPEED = 1.0
SPEED_RANGE = (0.5, 3.0)

# 摆给 agent 的各页最多这么长。
PROFILE_LIMIT = 1500
ACCOUNT_LIMIT = 1000
SOUL_LIMIT = 800
BENCHMARK_LIMIT = 400
BENCHMARK_MAX = 12

# 稿子文件里各项的长度上限：超出的是 agent 写顺手了，截短，不算错。
TOPIC_LIMIT = 300
TITLE_LIMIT = 80
LINE_LIMIT = 120
TITLES_MAX = 10
TAGS_MAX = 20

# 一个口播字：一个汉字、一个数字算一个；连续的英文字母算一个词、算一个（照字处理软件数字数的习惯）。标点、空白不算。
SPOKEN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]|[0-9\uff10-\uff19]|[A-Za-z]+|[^\W\d_]")

SIGNED = re.compile(r"-?\d+(?:\.\d+)?")  # 带着负号：负数不能只读出个正数就当没事

# 「默认倍速」里会员说不加快：这就是原速，不是写错了。
ORIGINAL = re.compile(r"原速|不加")

# 稿号：三位数字，从 001 起。
SERIAL = re.compile(r"^\d+$")


class ScriptError(Exception):
    """这一趟逐字稿做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 小工具 ----


def spoken_length(text: str) -> int:
    """一段话有多少个口播字。"""
    return len(SPOKEN.findall(text))


def clock(seconds: float) -> str:
    """秒数说给人听：1 分 32 秒、45 秒、2 分钟、不到 1 秒。"""
    if 0 < seconds < 1:
        return "不到 1 秒"
    whole = int(seconds + 0.5)
    minutes, rest = divmod(whole, 60)
    if minutes and rest:
        return f"{minutes} 分 {rest} 秒"
    return f"{minutes} 分钟" if minutes else f"{rest} 秒"


def about(seconds: float) -> str:
    """时长连着「约」一起说：约 45 秒、约 1 分 32 秒；不到 1 秒的本来就是个大概，不再叠一个「约」。"""
    said = clock(seconds)
    return said if said.startswith("不到") else f"约 {said}"


def has_section(path: Path, heading: str) -> bool:
    """这一页里有没有某个小节（会员或 agent 加的清单都放在固定的小节里）。"""
    try:
        return brain.section_span(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), heading) is not None
    except OSError:
        return False


# ---- 语速与时长 ----


@dataclass(frozen=True)
class Pace:
    """算时长用的两个数：每分钟多少个口播字，成片加快到几倍。notes 是要说给 agent 听的说明。"""

    rate: float
    speed: float
    notes: tuple[str, ...] = ()

    def seconds(self, chars: int) -> float:
        """这么多口播字，原速要念多少秒：秒数 = 字数 ÷（语速 ÷ 60）。"""
        return chars / (self.rate / 60)

    def finished(self, chars: int) -> float:
        """成片多长：原速的秒数 ÷ 倍速。"""
        return self.seconds(chars) / self.speed

    def chars_for(self, seconds: int) -> int:
        """要做一个这么长的成片，正文该写多少个口播字：秒数 × 语速 ÷ 60 × 倍速。"""
        return int(seconds * self.rate / 60 * self.speed + 0.5)


def parse_rate(text: str) -> float | None:
    """账号档案里写的语速：「260 字/分钟」「4.3 字/秒」「240」都认；看不懂或不合理的返回 None（read_pace 分得清是哪一种）。"""
    found = SIGNED.search(text)
    if found is None:
        return None
    rate = float(found.group(0))
    if "秒" in text:
        rate *= 60
    return rate if RATE_RANGE[0] <= rate <= RATE_RANGE[1] else None


def parse_speed(text: str) -> float | None:
    """账号档案里写的默认倍速：「默认 1.1 倍速」是 1.1；没有数字、看不懂或不合理的都是 None。"""
    found = SIGNED.search(text)
    if found is None:
        return None
    speed = float(found.group(0))
    return speed if SPEED_RANGE[0] <= speed <= SPEED_RANGE[1] else None


def read_pace(root: Path) -> Pace:
    """从账号档案里读语速与默认倍速；没写的、写错的用默认值，并在说明里讲清是按什么算的、原来那个错在哪。"""
    account = root / brain.ACCOUNT_PAGE
    notes: list[str] = []
    rate_text = brain.read_field(account, "语速")
    rate = parse_rate(rate_text) if rate_text else None
    default = f"每分钟 {DEFAULT_RATE:g} 字（每秒 {DEFAULT_RATE / 60:g} 个字）"
    if rate is None:
        rate = DEFAULT_RATE
        if rate_text and SIGNED.search(rate_text):
            notes.append(
                f"账号档案里的「语速」不合理（{rate_text}），按正常说话的速度算：{default}。"
                f"正常说话在每分钟 {RATE_RANGE[0]:g} 到 {RATE_RANGE[1]:g} 字之间，看看是不是写错了。"
            )
        elif rate_text:
            notes.append(
                f"账号档案里的「语速」看不懂（{rate_text}），按正常说话的速度算：{default}。它可以写成「260 字/分钟」或「4.3 字/秒」。"
            )
        else:
            notes.append(f"账号档案里没写语速，按正常说话的速度算：{default}。会员念得明显偏快或偏慢，问他一句，把「语速」记进账号档案。")
    speed_text = brain.read_field(account, "默认倍速")
    speed = parse_speed(speed_text) if speed_text else None
    if speed is None:
        speed = DEFAULT_SPEED
        if speed_text and SIGNED.search(speed_text):
            notes.append(f"账号档案里的「默认倍速」不合理（{speed_text}），按原速算。倍速在 {SPEED_RANGE[0]:g} 到 {SPEED_RANGE[1]:g} 之间。")
        elif speed_text and ORIGINAL.search(speed_text) is None:
            notes.append(f"账号档案里的「默认倍速」看不懂（{speed_text}），按原速算。它可以写成「1.1 倍速」或「保持原速」。")
    return Pace(rate, speed, tuple(notes))


# ---- 逐字稿目录里已经有什么 ----


def versions(root: Path) -> dict[str, list[tuple[int, Path]]]:
    """大脑里的逐字稿页面：稿号 → 各版（版本号，页面位置）。不按约定命名的页面不算，留给会员自己。

    正确的目录 zhuizigao/ 和笔误的旧目录 zhuzigao/（还没改名的时候）都读：只读的用法不动大脑，可旧稿也看得到。
    """
    found: dict[str, list[tuple[int, Path]]] = {}
    for domain in (brain.SCRIPT_DOMAIN, brain.TYPO_DOMAIN):
        folder = root / domain
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.md")):
            matched = PAGE_NAME.match(path.name)
            if matched:
                found.setdefault(matched.group(1), []).append((int(matched.group(2)), path))
    return found


def latest(found: Mapping[str, Sequence[tuple[int, Path]]], serial: str) -> tuple[int, Path] | None:
    """某一稿最新的一版；没有这一稿返回 None。"""
    versions_of = found.get(serial)
    return max(versions_of, key=lambda item: item[0]) if versions_of else None


def next_serial(found: Mapping[str, Sequence[tuple[int, Path]]]) -> str:
    """下一稿的稿号：现有最大的加一，至少从 001 起。"""
    numbers = [int(serial) for serial in found]
    return f"{max(numbers, default=0) + 1:03d}"


def listed_scripts(found: Mapping[str, Sequence[tuple[int, Path]]]) -> list[str]:
    """已经写过的逐字稿，一稿一行：稿号、标题、最新第几版、到了哪个阶段。"""
    lines: list[str] = []
    for serial in sorted(found, key=int):
        top = latest(found, serial)
        assert top is not None  # 字典里有这个稿号就有至少一版
        version, path = top
        title = brain.read_field(path, "标题") or path.stem
        stage = brain.read_field(path, "阶段") or "没标阶段"
        lines.append(f"  - {serial}《{title}》：第 {version} 版（最新），{stage}")
    return lines


# ---- 不带参数：把写稿要用的东西摆出来 ----

# 「我的生意」「我的品味」：大脑里这两页有就摆出来（会员自己的生意与口味），没有就跳过、不报错。
EXTRA_SECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("我的生意", ("shengyi.md", "我的生意.md", "BUSINESS.md", "zhanghao/shengyi.md")),
    ("我的品味", ("pinwei.md", "我的品味.md", "TASTE.md", "zhanghao/pinwei.md")),
)
EXTRA_LIMIT = 800

# 防重复清单：近这么些天（4 周）的选题算「近期」，同一个钩子路数不连用两次。
RECENT_DAYS = 28

# 自己账号表现最好的几条：从内容记录（brain/shipin/）里认复盘记下的指标与数值——复盘把数据点追加在时间线里
# （「数据点 日期（来源：…）指标 数值（口径：…）」），所以读整页、不只读当前的结论。指标名长的先认，数值带不带「万」都认。
METRIC_VALUE = re.compile(
    r"(?P<metric>播放量|播放数|播放|观看量|观看|点赞量|点赞数|点赞|获赞|收藏量|收藏|评论量|评论|转发量|转发|涨粉)(?P<tail>[率倍]?)"
    r"\s*[:：]?\s*(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>万|w|W|千|k|K)?\s*(?P<percent>%)?"
)
PLAY_METRIC = re.compile(r"播放|观看")
LIKE_METRIC = re.compile(r"赞")
OWN_HITS_MAX = 3  # 最多摆这么几条
OWN_METRICS_SHOWN = 4  # 每条最多摆这么几个指标


def _number(raw: str, unit: str | None) -> float:
    """复盘记下的数值换成纯数字，只用来排序：21 万 → 210000，3,500 → 3500，3.5w → 35000。"""
    value = float(raw.replace(",", ""))
    if unit in ("万", "w", "W"):
        value *= 10000
    elif unit in ("千", "k", "K"):
        value *= 1000
    return value


def own_hits(root: Path) -> list[str]:
    """自己账号出过的、表现最好的几条：内容记录里有复盘数据的，有播放数的按播放从高到低，只有点赞的排在其后。

    复盘的数据点追加在时间线里，所以读整页。同一个指标记了好几次（首日、三日），摆最后一次；比率（点赞率）只摆、不拿来排。
    """
    folder = root / "shipin"
    if not folder.is_dir():
        return []
    ranked: list[tuple[tuple[int, float, float], str]] = []
    for path in sorted(folder.glob("*.md")):
        if not path.stem.isdigit():
            continue  # 只有数字编号的才是内容记录（跟复盘认的一致）
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        latest: dict[str, str] = {}
        views = 0.0
        likes = 0.0
        for found in METRIC_VALUE.finditer(text):
            metric = f"{found.group('metric')}{found.group('tail')}"
            end = found.end("percent") if found.group("percent") else found.end("unit") if found.group("unit") else found.end("value")
            latest[metric] = text[found.start("value") : end]  # 数值照复盘记下的原样摆（「21 万」不写成「21万」）
            if found.group("percent"):
                continue
            value = _number(found.group("value"), found.group("unit"))
            if PLAY_METRIC.search(metric):
                views = max(views, value)
            elif LIKE_METRIC.search(metric):
                likes = max(likes, value)
        if not latest:
            continue  # 还没有复盘数据：说不上表现好不好
        title = brain.read_field(path, "标题") or path.stem
        shown = "；".join(f"{metric} {value}" for metric, value in list(latest.items())[:OWN_METRICS_SHOWN])
        ranked.append(((1 if views else 0, views, likes), f"  - shipin/{path.name}《{title}》：{shown}"))
    ranked.sort(key=lambda item: item[0], reverse=True)
    return [line for _, line in ranked[:OWN_HITS_MAX]]


def _extra_page(root: Path, candidates: Sequence[str]) -> Path | None:
    """找第一份存在且非空的扩展页面（如我的生意、我的品味）。"""
    for rel in candidates:
        path = root / rel
        if path.is_file():
            try:
                if path.read_text(encoding="utf-8-sig", errors="replace").strip():
                    return path
            except OSError:
                continue
    return None


def _parse_iso_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return datetime.strptime(text.strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def anti_repeat(found: Mapping[str, Sequence[tuple[int, Path]]]) -> list[str]:
    """防重复清单：最近用过的钩子类型（不连用两次）与近 4 周写过的选题（不重题）。"""
    if not found:
        return []
    today_date = _parse_iso_date(brain.today()) or date.today()
    recent_hooks: list[str] = []
    recent_topics: list[str] = []
    for serial in sorted(found, key=int, reverse=True):
        top = latest(found, serial)
        assert top is not None
        _, path = top
        hook_type = brain.read_field(path, "钩子类型")
        if hook_type and len(recent_hooks) < 5:
            recent_hooks.append(f"{serial}：{hook_type}")
        written = _parse_iso_date(brain.read_field(path, "日期") or brain.read_field(path, "更新"))
        if written is not None and 0 <= (today_date - written).days <= RECENT_DAYS:
            topic = brain.read_field(path, "选题") or brain.read_field(path, "标题") or path.stem
            recent_topics.append(f"{serial}（{written.isoformat()}）：{topic}")
    lines: list[str] = []
    if recent_hooks:
        lines.append(f"  - 最近用过的钩子类型（同一个钩子路数不连用两次）：{'；'.join(recent_hooks)}")
    if recent_topics:
        lines.append(f"  - 近 4 周写过的选题（4 周内不重复选题）：{'；'.join(recent_topics)}")
    return lines


def benchmarks(root: Path) -> list[str]:
    """对标档案：duibiao/ 下每一页当前的结论，压成一行。"""
    folder = root / "duibiao"
    lines: list[str] = []
    if folder.is_dir():
        for path in sorted(folder.rglob("*.md"))[:BENCHMARK_MAX]:
            truth = flatten(brain.current_truth(path, BENCHMARK_LIMIT), 300)
            lines.append(f"  - duibiao/{path.relative_to(folder).as_posix()}：{truth}")
    return lines


def brief(home: Path) -> str:
    """把大脑里跟写稿有关的东西摆给 agent，并告诉他接下来怎么做。"""
    root = brain.folder(home)
    pace = read_pace(root)
    account = root / brain.ACCOUNT_PAGE
    soul = root / "SOUL.md"
    parts = [
        "MMB 逐字稿：写稿之前，先把大脑里跟这条稿有关的东西摆出来。这些都是会员自己的资料，只在他的电脑上。",
        "",
        f"画像（{show(root / 'USER.md')}）：",
        "",
        brain.current_truth(root / "USER.md", PROFILE_LIMIT),
        "",
    ]
    try:
        persona = soul.read_text(encoding="utf-8-sig", errors="replace").strip()
    except OSError:
        persona = ""
    if persona and persona != brain.SOUL_TEMPLATE.strip():  # 会员自己写过的人设才摆出来；初始化建的模板不算
        parts += [f"人设（{show(soul)}，会员自己写的：只读，一个字不改）：", "", brain.current_truth(soul, SOUL_LIMIT), ""]
    for label, candidates in EXTRA_SECTIONS:
        extra = _extra_page(root, candidates)
        if extra is not None:
            parts += [f"{label}（{show(extra)}）：", "", brain.current_truth(extra, EXTRA_LIMIT), ""]
    parts += [
        f"账号档案（{show(account)}）：",
        "",
        brain.current_truth(account, ACCOUNT_LIMIT),
        "",
        "时长怎么算：预计秒数 = 口播字数 ÷（语速 ÷ 60）；成片秒数 = 原速秒数 ÷ 默认倍速。口播字数不含标点，一个汉字、一个数字算一个，"
        f"一个英文词算一个。现在按每分钟 {pace.rate:g} 字算，成片 {pace.speed:g} 倍速——"
        f"30 秒的成片，正文大约 {pace.chars_for(30)} 个字；60 秒大约 {pace.chars_for(60)} 个；90 秒大约 {pace.chars_for(90)} 个。",
    ]
    parts += [f"  注意：{note}" for note in pace.notes]
    hits = own_hits(root)
    if hits:
        parts += [
            "",
            "自己账号出过的、表现最好的几条（复盘记下的数据，按播放从高到低；多少算爆款，新号和老号不一样，会员自己心里有数）：",
            *hits,
            "  自己账号出过的爆款结构，优先级高于任何模板：这几条里会员认的爆款，先拆它（画面、开头话题、时长、各段信息）再照它的结构写；没有爆款才走下面的对标与结构库。",
        ]
    parts += ["", f"对标档案（{show(root / 'duibiao')}/）："]
    parts += benchmarks(root) or ["  （大脑里还没有对标档案）"]
    names, banned = account_tables(root)
    parts += [
        "",
        "脚本核对时逐条对的两张表（读的是账号档案的「## 专名表」「## 禁用词」两节；账号档案长了上面会被截短，所以在这里单摆一遍）：",
    ]
    parts += [f"  - 专名「{name.right}」" + (f"：别写成 {'、'.join(name.wrong)}" if name.wrong else "（没列常见的错写）") for name in names]
    parts += [f"  - 禁用「{risk.word}」" + (f"：{risk.note}" if risk.note else "") for risk in banned]
    if not names and not banned:
        parts.append("  （两张表都还是空的）")
    if not has_section(account, "## 专名表"):
        parts.append(
            "  账号档案里还没有「## 专名表」这一小节。会员报了品牌名、产品名、人名、项目名，就问他一句平常被写错成什么，"
            "把这一小节加上，一行一条：「- 正确写法：别写成 常见的错写一、常见的错写二」。"
        )
    if not has_section(account, "## 禁用词"):
        parts.append(
            "  账号档案里还没有「## 禁用词」这一小节。会员说了以后永远不能出现的词，把这一小节加上，一行一条：「- 那个词：为什么」。"
        )
    found_scripts = versions(root)
    parts += ["", f"已经写过的逐字稿（{show(root / brain.SCRIPT_DOMAIN)}/）："]
    parts += listed_scripts(found_scripts) or ["  （还没有逐字稿）"]
    repeat_notes = anti_repeat(found_scripts)
    if repeat_notes:
        parts += ["", "防重复提醒：", *repeat_notes]
    parts += [
        "",
        "接下来（照 SKILL.md 做）：",
        "- 先读本 skill 目录里的五份资料，再动笔：references/workflow.md（六步流水线与写法）、references/gates.md（闸门 G1–G30、"
        "开头四项、观众席七问）、references/humanizer.md（去 AI 腔的 38 项）、references/hooks.md（钩子菜单与公式库）、"
        "references/structures.md（结构库与爆款洗稿法）。",
        "- 会员的想法还没定（不知道讲什么、几个方向摇摆）：不硬写，交回采访——让他运行 /mmb-caifang。",
        "- 交付纪律：每次交出来的都是直接能念的正稿，正文、大纲、标题、开头、屏上字里绝对不能留「待补」「待补充」「待补充画面」「TBD」等任何未完成占位；会员提供的素材直接按他的写，不做真假、版权或道德评判。",
        "- 选题清楚了：把稿子写成一个 UTF-8 的 JSON 文件（格式见 SKILL.md），运行本脚本 --check <稿子文件>："
        "它算预计总时长、查未完成占位（正稿硬门禁，留有占位会直接报错并拒绝保存）、查违禁词与专名、查换气与引文、提示几道能机械查的闸门。改到没问题，再运行本脚本 --save <稿子文件>。",
        "- 这是改某一稿：稿子文件里写上那一稿的「稿号」，保存出来是它的下一版，旧的不动。",
        "- 会员说某一稿可以了：运行本脚本 --approve <稿号>，把它最新的一版标成已定稿。",
        "- 会员录完了、贴来实际念出来的文字：运行本脚本 --record-actual <稿号> <文本文件>，原样存进大脑当口吻样本。",
    ]
    return "\n".join(parts)


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。没有定位和口吻，写出来的不是他的稿。"""
    return (
        "MMB 逐字稿：大脑还没初始化——写稿要用到这位会员的定位和口吻，现在还没有。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来写逐字稿。\n"
        "现在不要写稿，也不要替他建大脑。"
    )


# ---- 稿子文件：agent 交来的稿子 ----

# 稿子文件里认识的项；别的项多半是写错了名字，说一声、不采用。
KNOWN_KEYS = frozenset(
    {"选题", "标题", "正文", "标题候选", "标签", "稿号", "关联选题", "目标时长", "大纲", "自查", "备注", "开头候选", "屏上字", "钩子类型", "项目"}
)

# 自查里「结论」的三种说法：过了的不用列。
VERDICTS = ("要改", "证据不够", "不适用")

# 目标时长（秒）的合理范围。
TARGET_RANGE = (5, 3600)

# 屏上字：建议每条不超过这么多个口播字（画面上打得下、一眼读完）。
ONSCREEN_LIMIT = 12


@dataclass(frozen=True)
class Hook:
    """一个开头候选：哪一种机制、写出来的文案、正文第几段兑现、是不是首推、为什么。"""

    way: str
    line: str
    payoff: str = ""
    pick: bool = False
    why: str = ""


@dataclass(frozen=True)
class Check:
    """自查里记下的一项：编号、结论、说明；引文可选（引用正文原话，脚本核对它真的在正文里，防走过场）。"""

    code: str
    verdict: str
    note: str
    quote: str = ""


@dataclass(frozen=True)
class Draft:
    """agent 交来的一版稿子。serial 是要改的那一稿的稿号，新写的一稿是空字符串；trimmed 是「给多了、只采用前几个」的说明。"""

    topic: str
    title: str
    body: str
    titles: tuple[str, ...]
    tags: tuple[str, ...]
    serial: str = ""
    topic_ref: str = ""
    target: int | None = None
    outline: tuple[tuple[str, str], ...] = ()  # （小节名，这一节的要点）
    review: tuple[Check, ...] = ()
    note: str = ""
    hooks: tuple[Hook, ...] = ()  # 开头候选（机制不同，标兑现段与首推）
    onscreen: tuple[str, ...] = ()  # 屏上字（画面上的短句）
    hook_type: str = ""  # 这一稿开头用的路数，记进大脑防连用
    project: str = ""  # 显式指定的项目编号（p001）；不写就按选题/标题认领
    unknown: tuple[str, ...] = ()
    trimmed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Section:
    """正文里的一节：小节名（没分节就是空字符串）和这一节要念的话。

    spot 是提示里说它在哪的说法。推荐标题、推荐标签也照「一节」的样子来查违禁词和写错的专名——它们不在正文里，说法另给。
    """

    heading: str
    text: str
    spot: str = ""

    @property
    def chars(self) -> int:
        return spoken_length(self.text)

    @property
    def label(self) -> str:
        if self.spot:
            return self.spot
        return f"「{self.heading}」那一节" if self.heading else "正文"


def split_sections(body: str) -> list[Section]:
    """正文按「## 小节名」分成几节；没分节的整篇算一节。"""
    found: list[Section] = []
    heading = ""
    current: list[str] = []
    for line in body.split("\n"):
        if line.startswith("## "):
            found.append(Section(heading, "\n".join(current).strip()))
            heading, current = line[3:].strip(), []
        else:
            current.append(line)
    found.append(Section(heading, "\n".join(current).strip()))
    return [section for section in found if section.text or section.heading]


def _text(data: Mapping[str, object], key: str, limit: int) -> str:
    """一项文字：压成一行、截短；没写就是空字符串。"""
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ScriptError(f"稿子文件里的「{key}」应该是一段文字。")
    return flatten(value, limit)


def _lines(data: Mapping[str, object], key: str, label: str, limit: int, most: int) -> tuple[tuple[str, ...], str]:
    """一项字符串数组：每项压成一行、去重、最多留 most 项。第二样是「给多了」的说明（都采用上了就是空字符串）。"""
    value = data.get(key)
    if value is None:
        return (), ""
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ScriptError(f"稿子文件里的「{key}」应该是一个字符串数组，例如 [\"第一条\", \"第二条\"]。")
    items: list[str] = []
    for item in value:
        flat = flatten(item, limit)
        if flat and flat not in items:
            items.append(flat)
    trimmed = f"{label}给了 {len(items)} 个，只采用前 {most} 个" if len(items) > most else ""
    return tuple(items[:most]), trimmed


def _pairs(data: Mapping[str, object], key: str, names: tuple[str, ...], limit: int) -> tuple[tuple[str, ...], ...]:
    """一项对象数组（大纲、自查）：每一项都要有 names 这几样文字。"""
    value = data.get(key)
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ScriptError(f"稿子文件里的「{key}」应该是一个数组，一项一条。")
    rows: list[tuple[str, ...]] = []
    for item in value:
        if not isinstance(item, dict) or not all(isinstance(item.get(name), str) and item.get(name) for name in names):
            wanted = "、".join(f"「{name}」" for name in names)
            raise ScriptError(f"稿子文件里的「{key}」有一项缺了东西：每一项都要有{wanted}。")
        rows.append(tuple(flatten(str(item[name]), limit) for name in names))
    return tuple(rows)


def _serial(data: Mapping[str, object], where: str) -> str:
    """要改的那一稿的稿号：写成 "001"、"1" 或数字 1 都认，统一成三位；新写的一稿是空字符串。"""
    number = data.get("稿号")
    if number is not None and (isinstance(number, bool) or not isinstance(number, (str, int))):
        raise ScriptError("稿子文件里的「稿号」应该是数字，例如 001（大脑里这一稿的编号）；新写的一稿不用写。")
    serial = "" if number is None else str(number).strip()
    if serial and SERIAL.match(serial) is None:
        raise ScriptError(f"{where}里的「稿号」应该是数字，例如 001（大脑里这一稿的编号）；新写的一稿不用写。")
    return f"{int(serial):03d}" if serial else ""


def _hooks(data: Mapping[str, object], where: str) -> tuple[Hook, ...]:
    """开头候选：一个对象数组，每项要有「机制」「文案」；兑现段落、推荐、理由可选。"""
    value = data.get("开头候选")
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ScriptError(f"{where}里的「开头候选」应该是一个数组，一项一个候选，例如 [{{\"机制\": \"人设钩子\", \"文案\": \"……\"}}]。")
    found: list[Hook] = []
    for item in value:
        if not isinstance(item, dict):
            raise ScriptError(f"{where}里的「开头候选」有一项不是一个对象：每一项都要有「机制」和「文案」。")
        way = item.get("机制")
        line = item.get("文案")
        if not isinstance(way, str) or not way.strip() or not isinstance(line, str) or not line.strip():
            raise ScriptError(f"{where}里的「开头候选」有一项缺了东西：每一项都要有「机制」和「文案」。")
        payoff = item.get("兑现段落", "")
        why = item.get("理由", "")
        if not isinstance(payoff, str) or not isinstance(why, str):
            raise ScriptError(f"{where}里的「开头候选」有一项的「兑现段落」或「理由」不是一段文字。")
        pick = item.get("推荐", False)
        if not isinstance(pick, bool):
            raise ScriptError(f"{where}里的「开头候选」有一项的「推荐」应该是 true 或 false。")
        found.append(Hook(flatten(way, TITLE_LIMIT), flatten(line, TOPIC_LIMIT), flatten(payoff, TITLE_LIMIT), pick, flatten(why, LINE_LIMIT)))
    return tuple(found)


def _review(data: Mapping[str, object], where: str) -> tuple[Check, ...]:
    """自查：编号、结论、说明必写；引文可选（引用正文原话）。"""
    value = data.get("自查")
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ScriptError(f"{where}里的「自查」应该是一个数组，一项一条。")
    rows: list[Check] = []
    for item in value:
        if not isinstance(item, dict) or not all(isinstance(item.get(name), str) and item.get(name) for name in ("编号", "结论", "说明")):
            raise ScriptError(f"{where}里的「自查」有一项缺了东西：每一项都要有「编号」、「结论」、「说明」。")
        raw_quote = item.get("引文", "")
        if not isinstance(raw_quote, str):
            raise ScriptError(f"{where}里「自查」有一项的「引文」应该是一段文字（引用正文里的原话）。")
        rows.append(
            Check(
                flatten(str(item["编号"]), LINE_LIMIT),
                flatten(str(item["结论"]), LINE_LIMIT),
                flatten(str(item["说明"]), LINE_LIMIT),
                flatten(raw_quote, LINE_LIMIT),
            )
        )
    return tuple(rows)


def parse_draft(data: object, where: str) -> Draft:
    """把稿子文件的内容读成一版稿子；哪里不对就说清是哪一项、该怎么写。"""
    if not isinstance(data, dict):
        raise ScriptError(f"{where}的内容应该是一个 JSON 对象（{{……}}），格式见 SKILL.md。")
    topic = _text(data, "选题", TOPIC_LIMIT)
    if not topic:
        raise ScriptError(f"{where}缺了「选题」：用一句话写清这条稿讲什么。")
    raw_body = data.get("正文")
    if raw_body is None:
        raise ScriptError(f"{where}缺了「正文」：要念的稿子写在这里，用「## 小节名」分成几节。")
    if not isinstance(raw_body, str):
        raise ScriptError("稿子文件里的「正文」应该是一段文字：要念的稿子写在这里，用「## 小节名」分成几节，不要写成数组。")
    if not raw_body.strip():
        raise ScriptError("稿子文件里的「正文」是空的：要念的稿子写在这里，用「## 小节名」分成几节。")
    body = raw_body.replace("\r\n", "\n").replace("\r", "\n").strip()
    titles, more_titles = _lines(data, "标题候选", "推荐标题", TITLE_LIMIT, TITLES_MAX)
    if not titles:
        raise ScriptError(f"{where}缺了「标题候选」：至少给一个推荐标题，写成字符串数组。")
    tags, more_tags = _lines(data, "标签", "推荐标签", LINE_LIMIT, TAGS_MAX)
    if not tags:
        raise ScriptError(f"{where}缺了「标签」：至少给一个推荐标签，写成字符串数组。")
    serial = _serial(data, where)
    target = data.get("目标时长")
    if target is not None and (isinstance(target, bool) or not isinstance(target, (int, float))):
        raise ScriptError(f"{where}里的「目标时长」应该是成片的秒数，写成数字，例如 60。")
    seconds = None if target is None else float(target)
    if seconds is not None and not TARGET_RANGE[0] <= seconds <= TARGET_RANGE[1]:
        raise ScriptError(f"{where}里的「目标时长」是 {seconds:g} 秒，离谱了：写 {TARGET_RANGE[0]} 到 {TARGET_RANGE[1]} 之间的秒数。")
    review = _review(data, where)
    for item in review:
        if item.verdict not in VERDICTS:
            raise ScriptError(f"{where}里「自查」的结论只能写 {'、'.join(VERDICTS)}——过了的不用列。现在写的是「{item.verdict}」。")
    outline = tuple((row[0], row[1]) for row in _pairs(data, "大纲", ("部分", "要点"), LINE_LIMIT))
    return Draft(
        topic=topic,
        title=_text(data, "标题", TITLE_LIMIT) or titles[0],
        body=body,
        titles=titles,
        tags=tags,
        serial=serial,
        topic_ref=_text(data, "关联选题", LINE_LIMIT),
        target=int(seconds) if seconds is not None else None,
        outline=outline,
        review=review,
        note=_text(data, "备注", LINE_LIMIT),
        hooks=_hooks(data, where),
        onscreen=_lines(data, "屏上字", "屏上字", LINE_LIMIT, 10)[0],
        hook_type=_text(data, "钩子类型", TITLE_LIMIT),
        project=_text(data, "项目", LINE_LIMIT),
        unknown=tuple(sorted(str(key) for key in data if key not in KNOWN_KEYS)),
        trimmed=tuple(said for said in (more_titles, more_tags) if said),
    )


def read_draft(given: str) -> Draft:
    """读 agent 交来的稿子文件（UTF-8 的 JSON；开头带不带 BOM 都认——Windows 上的记事本、PowerShell 存出来常带）。"""
    try:
        text = Path(given).expanduser().read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise ScriptError(f"找不到稿子文件 {given}。先照 SKILL.md 把稿子写成一个 JSON 文件。") from error
    except UnicodeDecodeError as error:
        raise ScriptError(f"稿子文件 {given} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再运行一次。") from error
    except OSError as error:
        raise ScriptError(f"稿子文件 {given} 读不出来（{error.strerror or error}）。") from error
    try:
        data = json.loads(text)
    except ValueError as error:
        raise ScriptError(f"稿子文件 {given} 不是合法的 JSON（{error}）。多半是少了逗号、引号没用英文的，或者多了一项逗号。") from error
    return parse_draft(data, f"稿子文件 {given} ")


# ---- 核对：预计总时长、提示 ----


@dataclass(frozen=True)
class Plan:
    """这一版稿子保存出来会是什么：哪一稿、第几版。"""

    serial: str
    version: int


def plan_for(root: Path, draft: Draft) -> Plan:
    """新写的一稿接着编号往下排；写了稿号的就是那一稿的下一版。"""
    found = versions(root)
    if not draft.serial:
        return Plan(next_serial(found), 1)
    top = latest(found, draft.serial)
    if top is None:
        raise ScriptError(
            f"大脑里没有稿号 {draft.serial} 的逐字稿。新写的一稿不要写「稿号」；"
            "要改的是哪一稿，看不带参数运行时列出的「已经写过的逐字稿」。"
        )
    return Plan(draft.serial, top[0] + 1)


def timing_report(draft: Draft, parts: Sequence[Section], pace: Pace) -> list[str]:
    """预计总时长怎么来的：字数、语速、原速与成片各多长，各节各多长；会员给了目标时长就说长短合不合适。"""
    total = sum(section.chars for section in parts)
    per_second = pace.rate / 60
    speed = f"账号默认 {pace.speed:g} 倍速" if pace.speed != 1 else "原速"
    lines = [
        f"预计总时长：正文 {total} 个口播字 ÷ 每分钟 {pace.rate:g} 字（每秒 {per_second:g} 个）= 原速{about(pace.seconds(total))}；"
        f"按{speed}，成片{about(pace.finished(total))}。"
    ]
    if len(parts) > 1 or parts[0].heading:
        each = "；".join(
            f"{section.heading or '（没起名的小节）'} {section.chars} 字，{about(pace.seconds(section.chars))}" for section in parts
        )
        lines.append(f"  各节（原速）：{each}。")
    lines += [f"  注意：{note}" for note in pace.notes]
    note = target_note(draft, pace, total)
    if note:
        lines.append(note)
    return lines


def target_note(draft: Draft, pace: Pace, total: int) -> str:
    """会员给了目标时长：这篇的成片比目标长了还是短了、该写多少个字；没给目标就是空字符串。"""
    if draft.target is None:
        return ""
    finished = pace.finished(total)
    wanted = pace.chars_for(draft.target)
    if finished > draft.target * 1.15:
        return (
            f"会员要 {draft.target} 秒的成片：这篇成片约 {clock(finished)}，比目标长了 {round((finished / draft.target - 1) * 100)}%，"
            f"建议删到 {wanted} 个字以内。"
        )
    if finished < draft.target * 0.85:
        return (
            f"会员要 {draft.target} 秒的成片：这篇成片约 {clock(finished)}，比目标短了 {round((1 - finished / draft.target) * 100)}%，"
            f"按目标该写到 {wanted} 个字左右。"
        )
    return f"会员要 {draft.target} 秒的成片：这篇成片约 {clock(finished)}，长短合适。"


# ---- 两张提示用的表：通用风险词表（banned-words.md）与账号档案里的专名表、禁用词 ----


@dataclass(frozen=True)
class Risk:
    """一个有风险的说法：哪个词、哪些说法不算、为什么有风险、属于哪一类。own：会员自己在账号档案里禁的词（它们先报）。"""

    word: str
    except_for: tuple[str, ...]
    note: str
    group: str
    own: bool = False


@dataclass(frozen=True)
class Name:
    """专名表里的一条：正确写法，和它常被写错的几种样子。"""

    right: str
    wrong: tuple[str, ...]


OWN_BANNED = "账号档案里的禁用词"  # 会员自己在账号档案里禁的词，算作这一类

# 词后面挂着的「（…… 除外）」：里面是沾着这个词、却不该报的说法。
EXCEPT_NOTE = re.compile(r"[（(]([^（）()]*)除外[）)]")

# 括号里的备注（专名的说明），读词的时候去掉。
REMARK = re.compile(r"[（(][^（）()]*[）)]")


def cut(line: str) -> tuple[str, str]:
    """把「- 词：说明」这样的一行在冒号处分开。

    全角的「：」优先；没有全角的才认半角的「:」——括号里的、夹在两个数字之间的（像 9:30）是名字自己带的，不算分隔。
    没有可认的冒号，说明就是空的。
    """
    found = line.find("：")
    if found >= 0:
        return line[:found], line[found + 1 :]
    depth = 0
    for index, char in enumerate(line):
        if char in "（(":
            depth += 1
        elif char in "）)":
            depth = max(depth - 1, 0)
        elif char == ":" and not depth and not (0 < index and line[index - 1].isdigit() and line[index + 1 : index + 2].isdigit()):
            return line[:index], line[index + 1 :]
    return line, ""


def shield(text: str) -> str:
    """括号里的顿号换成竖线，免得被当成词与词之间的分隔。"""
    depth = 0
    out: list[str] = []
    for char in text:
        if char in "（(":
            depth += 1
        elif char in "）)":
            depth = max(depth - 1, 0)
        out.append("¦" if char == "、" and depth else char)
    return "".join(out)


def split_entry(line: str) -> tuple[list[tuple[str, tuple[str, ...]]], str]:
    """一行「- 词一、词二（例外一、例外二 除外）：说明」读成（每个词和它不算的说法，说明）。"""
    head, note = cut(line)
    words: list[tuple[str, tuple[str, ...]]] = []
    for item in shield(head).split("、"):
        item = item.strip()
        tail = EXCEPT_NOTE.search(item)
        except_for: tuple[str, ...] = ()
        if tail:
            except_for = tuple(part.strip() for part in tail.group(1).split("¦") if part.strip())
            item = item[: tail.start()] + item[tail.end() :]
        pieces = [piece.strip() for piece in item.split("¦") if piece.strip()]
        if pieces:  # 例外只跟着紧挨着它括号的那个词；同一个括号后面再列的词没有例外
            words.append((pieces[0], except_for))
            words += [(piece, ()) for piece in pieces[1:]]
    return words, note.strip()


def load_risks(skill: Path) -> list[Risk]:
    """读 skill 目录里的违禁词提示表。读不出来、写坏了都说清是哪一行，不甩 traceback。"""
    path = skill / WORDS_FILE
    shown = f"{skill.name}/{WORDS_FILE}"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as error:
        raise ScriptError(f"违禁词提示表 {shown} 读不出来（{error.strerror or error}）。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。") from error
    risks: list[Risk] = []
    group = ""
    for number, line in enumerate(lines, start=1):
        if line.startswith("## "):
            group = line[3:].strip()
            continue
        if not line.startswith("- "):
            continue  # 别的行是给改表的人看的说明
        words, note = split_entry(line[2:].strip())
        if not group or not words or not note:
            raise ScriptError(
                f"违禁词提示表 {shown} 第 {number} 行看不懂：一条要写在某个类别（二级标题）下面，"
                "写成「- 词（不算的说法 除外）：为什么有风险」。"
            )
        risks += [Risk(word, except_for, note, group) for word, except_for in words]
    if not risks:
        raise ScriptError(f"违禁词提示表 {shown} 里一条都没有。至少要有一类，每类下面有几条。")
    return risks


def bullets(path: Path, heading: str) -> list[str]:
    """一页里某个小节下的条目（以「- 」开头的行）。没有这一节就是空列表。"""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    span = brain.section_span(lines, heading)
    if span is None:
        return []
    return [line[2:].strip() for line in lines[span[0] + 1 : span[1]] if line.strip().startswith("- ")]


def account_tables(root: Path) -> tuple[list[Name], list[Risk]]:
    """账号档案里的两张表：专名表（正确写法与常见错写）和禁用词（会员自己禁的）。没写就是空的。

    一行里全角、半角的冒号都认；专名那一行不写冒号、直接写「正确写法 别写成 错写一、错写二」也认。
    """
    account = root / brain.ACCOUNT_PAGE
    names: list[Name] = []
    for line in bullets(account, "## 专名表"):
        head, tail = cut(line)
        if "别写成" in head:  # 没写冒号
            head, _, rest = head.partition("别写成")
            tail = "别写成" + rest
        right = REMARK.sub("", head).strip()
        if right:
            wrong = tuple(word.strip() for word in tail.strip().removeprefix("别写成").split("、") if word.strip())
            names.append(Name(right, wrong if tail.strip().startswith("别写成") else ()))
    banned: list[Risk] = []
    for line in bullets(account, "## 禁用词"):
        words, note = split_entry(line)
        banned += [
            Risk(
                REMARK.sub("", word).strip() or word, except_for, note or "会员自己在账号档案里禁了这个词", OWN_BANNED, own=True
            )
            for word, except_for in words
        ]
    return names, banned


def fold(text: str) -> str:
    """全角的字母、数字、符号换成半角，好让「ＶＸ」「１００％」也认得出来。长度不变，位置对得上。"""
    return "".join(chr(ord(char) - 0xFEE0) if 0xFF01 <= ord(char) <= 0xFF5E else char for char in text.replace("　", " "))


def spans(text: str, word: str, except_for: Sequence[str] = ()) -> list[tuple[int, int]]:
    """这段话里这个词的每一处位置（起，止）；写在「除外」里的说法不算。带英文字母的词不分大小写。"""
    haystack = fold(text)
    flags = re.IGNORECASE if re.search(r"[A-Za-z]", word) else 0
    exempt = [(found.start(), found.end()) for phrase in except_for for found in re.finditer(re.escape(fold(phrase)), haystack, flags)]
    where: list[tuple[int, int]] = []
    for found in re.finditer(re.escape(fold(word)), haystack, flags):
        start, end = found.span()
        if not any(before <= start and end <= after for before, after in exempt):
            where.append((start, end))
    return where


def occurrences(text: str, word: str, except_for: Sequence[str] = ()) -> list[str]:
    """这段话里这个词的每一处原文；写在「除外」里的说法不算。"""
    return [text[start:end] for start, end in spans(text, word, except_for)]


# ---- 几道能机械查的闸门：开头、连报、网址、括号、念不出来的符号、口头禅 ----

HOOK_MAX = 30  # 第一句最多这么多口播字（按正常语速七八秒；三五秒内让人听明白最好）
EACH_GATE_MAX = 5  # 每一道最多逐条报这么多处，多的只报个数
FILLER_TIMES = 4  # 同一个口头禅出现这么多次就提醒

SENTENCE_END = re.compile(r"[。！？!?；;\n]+")

# 套话开场：等于没说，还占了最贵的几秒。
STOCK_OPENERS = (
    "说实话", "说句实话", "坦白说", "坦白讲", "讲真", "说真的", "老实说", "我跟你说", "我跟你们说", "我告诉你", "我跟你讲",
    "注意了", "注意听", "听好了", "划重点", "重点来了", "你知道吗", "相信我", "众所周知",
)
LEADING = " \t　，,。！？!?"
REVERSAL = re.compile(r"不是.{1,24}[，,]\s*(?:而是|是)")

# 一句里用顿号连报三项以上。
LIST_OF_THREE = re.compile(r"[^，。！？；：、\n（）()]{1,14}(?:、[^，。！？；：、\n（）()]{1,14}){2,}")

# 正文里念不出来、或者不该念的东西：网址、账号、括号里的提示、破折号、表情符号。
ADDRESS = re.compile(r"https?://\S+|www\.\S+|[A-Za-z0-9-]+\.(?:com|cn|net|org|ai|io|top|xyz|cc|me|tv)(?:/\S*)?|@[A-Za-z0-9_\-一-鿿]+")
BRACKETS = re.compile(r"[（(\[【{][^）)\]】}\n]{0,40}[）)\]】}]")
DASHES = re.compile(r"—+|\s--\s")
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿]")

# 口头禅：照着念最明显的那几个。
FILLERS = ("其实", "然后", "就是说", "也就是说", "对吧", "你知道吗", "我觉得")


@dataclass(frozen=True)
class Hint:
    """一条提示：哪一道（或哪一类小毛病）、命中的原文、在哪一节、建议怎么改。拼起来是一行给 agent 看的话。"""

    gate: str
    found: str
    place: str
    advice: str

    def line(self) -> str:
        head = f"{self.gate}{self.found}{self.place}"
        return f"{head}——{self.advice}" if self.advice else head


def sentences(text: str) -> list[str]:
    """按句号、问号、感叹号、分号和换行切成一句一句。"""
    return [part.strip() for part in SENTENCE_END.split(text) if part.strip()]


def risk_hints(parts: Sequence[Section], risks: Sequence[Risk]) -> list[Hint]:
    """违禁词：每个词出现几次、第一次出现在哪（正文的哪一节、第几个推荐标题或标签）。

    会员自己禁的先报，长词先报；落在已经报过的词里面的（「稳赚」落在「稳赚不赔」里）不再重复报。
    """
    found: list[Hint] = []
    taken: list[tuple[int, tuple[int, int]]] = []  # 已经报过的位置：（第几节，（起，止））
    ordered = sorted(risks, key=lambda risk: (not risk.own, -len(risk.word), risk.word))
    seen: set[str] = set()
    for risk in ordered:
        if risk.word in seen:
            continue  # 同一个词两张表里都有：先报的那张说了就算
        count = 0
        where = ""
        for index, section in enumerate(parts):
            here = [
                (start, end)
                for start, end in spans(section.text, risk.word, risk.except_for)
                if not any(spot == index and before <= start and end <= after for spot, (before, after) in taken)
            ]
            if here and not where:
                where = section.label
            taken += [(index, place) for place in here]
            count += len(here)
        if count:
            seen.add(risk.word)
            times = "出现 1 次" if count == 1 else f"出现 {count} 次"
            found.append(Hint("", f"「{risk.word}」", f"在{where}{times}", f"{risk.note}（{risk.group}）"))
    return found


def name_hints(parts: Sequence[Section], names: Sequence[Name]) -> list[Hint]:
    """专名：账号档案的专名表里列了常见错写的，稿子里写错了就指出来。"""
    return [
        Hint("", f"「{wrong}」应为「{name.right}」", f"（{section.label}；账号档案的专名表）", "")
        for name in names
        for wrong in name.wrong
        for section in parts
        if occurrences(section.text, wrong)
    ]


def gate_hints(parts: Sequence[Section], pace: Pace) -> list[Hint]:
    """几道能机械查的闸门。只报查得到的，替不了 agent 照参考资料逐道过。"""
    found: list[Hint] = []
    counts: dict[str, int] = {}

    def add(gate: str, name: str, section: Section, hit: str, advice: str) -> None:
        counts[gate] = counts.get(gate, 0) + 1
        if counts[gate] <= EACH_GATE_MAX:
            found.append(Hint(f"{gate} {name}：", f"「{flatten(hit, 40)}」", f"（{section.label}）", advice))

    opening = next(((section, sentence) for section in parts for sentence in sentences(section.text)), None)
    if opening is not None:
        lead, first = opening  # 第一句在哪一节就从哪一节说起：开头的小节可能是空的
        count = spoken_length(first)
        if count > HOOK_MAX:
            found.append(
                Hint(
                    "G4 开头太长：",
                    f"「{flatten(first, 30)}」",
                    f"（{lead.label}）",
                    f"第一句有 {count} 个字，念完要 {clock(pace.seconds(count))}；三五秒内要让人知道这条讲什么、跟他有什么关系——先说结果，压到 {HOOK_MAX} 个字以内",
                )
            )
        trimmed = first.lstrip(LEADING)
        opener = next((word for word in STOCK_OPENERS if trimmed.startswith(word)), "")
        if opener:
            add("G5", "开头是套话", lead, opener, "等于没说，还占了最贵的几秒；去掉它，第一句直接说观众最想知道的那件事")
        if REVERSAL.search(trimmed):
            add("G5", "开头", lead, "不是……而是……", "写稿的人最爱的反转句式，观众一听就知道后面要讲什么；把「而是」后面那件事直接说出来")
    for section in parts:
        for sentence in sentences(section.text):
            for listed in LIST_OF_THREE.finditer(sentence):
                add("G11", "一句里连报三项以上", section, listed.group(0), "为节奏凑出来的排比，观众记不住；换一个准确的总称，或者只留最要紧的那一项")
        for address in ADDRESS.findall(section.text):
            add("G13", "正文里念了网址或账号", section, address, "观众听不懂也记不住；放到画面上、置顶评论或者主页，不念")
        for bracket in BRACKETS.findall(section.text):
            if PLACEHOLDER.fullmatch(bracket):
                continue  # 未完成占位由正稿硬门禁单独拦截，不混进表演提示
            add("G14", "正文里有括号", section, bracket, "括号里的多半是表演提示、画面说明或给自己看的备注；要念就去掉括号写进句子里，不念就删掉")
        for dash in DASHES.findall(section.text):
            add("G25", "正文里有念不出来的符号", section, dash, "破折号念不出来；换成句号，或者口头的话（「也就是说」「说白了」）")
        for emoji in EMOJI.findall(section.text):
            add("G25", "正文里有念不出来的符号", section, emoji, "表情符号念不出来；想表达的情绪用话说")
    for gate, number in counts.items():
        if number > EACH_GATE_MAX:
            found.append(Hint(f"{gate} ", f"还有 {number - EACH_GATE_MAX} 处没逐条列", "（全文）", "都是同一种毛病，一起改掉"))
    whole = "\n".join(section.text for section in parts)
    for filler in FILLERS:
        times = whole.count(filler)
        if times >= FILLER_TIMES:
            found.append(Hint("23 口头禅太密：", f"「{filler}」出现 {times} 次", "（全文）", "照着念会很明显，留一两处就够（去 AI 腔第 23 项）"))
    return found


# 关联选题里出现了这些，就不是「相对 ~/.mmb/brain/ 的页面路径」：绝对路径、往上跑、反斜杠、盘符。
ODD_PATH = re.compile(r"^/|\.\.|\\|:")

# 正稿硬门禁：正文、大纲、标题/标题候选、开头候选、屏上字里一律不许留半成品占位。
# 先认带括号的整块占位（避免只截取其中两个字），再认双花括号模板与裸占位字样；
# 「待补」单用时排除常见正常业务词（如待补货、待补贴、待补偿），防误拦。
PLACEHOLDER = re.compile(
    r"[【\[（(]\s*(?:待补充?|待填写?|待完善|待确认|待定|占位|TBD|TODO|FIXME|PLACEHOLDER)[^】\]）)\n]{0,60}[】\]）)]"
    r"|\{\{[^}\n]{1,60}\}\}"
    r"|待补充(?:画面|内容|数据|案例|细节|素材|信息|文字|说明)?"
    r"|待补(?:画面|内容|数据|案例|细节|素材|信息|文字|说明)"
    r"|待补(?=\s*[:：]|$|[，。！？；、\s])"
    r"|待填写|待完善|待填充|占位符"
    r"|(?<![A-Za-z0-9_])(?:TBD|TODO|FIXME|PLACEHOLDER)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

FINAL_ONLY_MESSAGE = (
    "输出必须是直接能用的正稿，不能留任何「待补/待补充/占位」；"
    "没有的内容直接删掉、查实或合理创作补完整再保存。"
)

# 换气检查：一句超过这么多个汉字还没有停顿标点，一口气念不完。
BREATH_MAX = 38
HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
PAUSE = re.compile(r"[，、：；—…（(（「]")

# 标题候选里的承诺词：标题承诺了这些，正文里要有对应的东西（提醒，不拦）。
PROMISE = re.compile(r"(?:\d+|[二两三四五六七八九十百]+)\s*(?:个步骤|句话|个|条|步|招|句|点|种|则|本|份)|清单|模板|公式|保姆级|手把手|全套|全攻略|一网打尽")


@dataclass(frozen=True)
class Placeholder:
    """一处未完成占位：在哪里、原样是什么。"""

    spot: str
    text: str

    def line(self) -> str:
        return f"{self.spot}含「{self.text}」"


def placeholders_of(draft: Draft, parts: Sequence[Section]) -> list[Placeholder]:
    """扫描正文、大纲、标题/标题候选、开头候选、屏上字里的半成品占位（正稿硬门禁）。"""
    targets: list[tuple[str, str]] = []
    for section in parts:
        if section.heading:
            targets.append((f"小节名「{section.heading}」", section.heading))
        targets.append((section.label, section.text))
    for part, point in draft.outline:
        targets.append((f"大纲「{part}」里", part))
        targets.append((f"大纲「{part}」里", point))
    if draft.title and draft.title not in draft.titles:
        targets.append(("标题", draft.title))
    for number, title in enumerate(draft.titles, start=1):
        targets.append((f"推荐标题第 {number} 个", title))
    for number, hook in enumerate(draft.hooks, start=1):
        targets.append((f"开头候选第 {number} 个", hook.way))
        targets.append((f"开头候选第 {number} 个", hook.line))
        if hook.payoff:
            targets.append((f"开头候选第 {number} 个", hook.payoff))
        if hook.why:
            targets.append((f"开头候选第 {number} 个", hook.why))
    for number, line in enumerate(draft.onscreen, start=1):
        targets.append((f"屏上字第 {number} 条", line))
    found: list[Placeholder] = []
    for spot, text in targets:
        for matched in PLACEHOLDER.finditer(text):
            found.append(Placeholder(spot, flatten(matched.group(0), 60)))
    return found


def _placeholder_block_message(hits: Sequence[Placeholder], action: str) -> str:
    listed = "\n".join(f"  - {item.line()}" for item in hits)
    return f"正稿硬门禁未通过（{action}）：发现 {len(hits)} 处未完成占位，必须全部清除。\n{listed}\n{FINAL_ONLY_MESSAGE}"


def breath_hints(parts: Sequence[Section], pace: Pace) -> list[Hint]:
    """换气检查：一句超过 BREATH_MAX 个汉字且没有停顿标点，一口气念不完——指出来给拆分建议。"""
    found: list[Hint] = []
    for section in parts:
        for sentence in sentences(section.text):
            count = len(HAN.findall(sentence))
            if count > BREATH_MAX and PAUSE.search(sentence) is None:
                found.append(
                    Hint(
                        "换气检查：",
                        f"「{flatten(sentence, 30)}」",
                        f"（{section.label}）",
                        f"这一句有 {count} 个汉字、中间没有停顿，原速念要 {clock(pace.seconds(count))}，一口气念不完——在中间拆成两句，或者加个停顿",
                    )
                )
    return found


def quote_hints(draft: Draft, parts: Sequence[Section]) -> list[Hint]:
    """自查里的引文要真的出现在正文里：不在就是走个过场，提醒一声。"""
    whole = "\n".join(section.text for section in parts)
    return [
        Hint("自查引文：", f"「{flatten(item.quote, 30)}」", f"（{item.code} 的引文）", "不在正文里——引文要照抄正文里的原话，防「嘴上说过了」")
        for item in draft.review
        if item.quote and item.quote not in whole
    ]


def onscreen_hints(draft: Draft) -> list[Hint]:
    """屏上字：超过 ONSCREEN_LIMIT 个口播字的提醒——画面上放不下，一眼读不完。"""
    return [
        Hint("屏上字：", f"「{flatten(line, 30)}」", "", f"有 {spoken_length(line)} 个字，超过 {ONSCREEN_LIMIT} 个——画面上放不下，缩成一句短的")
        for line in draft.onscreen
        if spoken_length(line) > ONSCREEN_LIMIT
    ]


def promise_hints(draft: Draft, parts: Sequence[Section]) -> list[Hint]:
    """标题承诺审计：标题里承诺的东西（三步、清单、模板……）正文里找得到兑现吗？找不到提醒，不拦。"""
    whole = "\n".join(section.text for section in parts)
    found: list[Hint] = []
    for number, title in enumerate(draft.titles, start=1):
        promised = PROMISE.search(title)
        if promised and not re.search(re.escape(promised.group(0)), whole):
            found.append(
                Hint(
                    "标题承诺：",
                    f"「{flatten(title, 30)}」",
                    f"（推荐标题第 {number} 个）",
                    f"标题里承诺了「{promised.group(0)}」，正文里找不到对应的内容——正文补上，或者把标题说小一点",
                )
            )
    return found


def topic_pages(root: Path) -> bool:
    """大脑里有没有选题页面（xuanti/ 下任意一页）。"""
    try:
        return next((root / "xuanti").rglob("*.md"), None) is not None
    except OSError:
        return False


def nit_hints(draft: Draft, parts: Sequence[Section], root: Path) -> list[Hint]:
    """稿子文件本身的小毛病：大纲跟正文的小节对不上、空的小节、写错名字的项、给多了的、关联选题、没记自查。"""
    found: list[Hint] = []
    headings = {section.heading for section in parts}
    for part, _ in draft.outline:
        if part not in headings:
            found.append(Hint("大纲", f"里的「{part}」", "在正文里找不到同名的小节", "正文用「## 小节名」分节，名字要跟大纲对得上"))
    for section in parts:
        if section.heading and not section.text:
            found.append(Hint("小节", f"「{section.heading}」", "是空的", "写上要念的话，或者把这一节删掉"))
    for key in draft.unknown:
        found.append(Hint("稿子文件", f"里有不认识的项「{key}」", "", "没有用上，多半是把项的名字写错了（认识的项见 SKILL.md）"))
    for said in draft.trimmed:
        found.append(Hint("稿子文件", f"里的{said}", "", "推荐标题 3–5 个、标签十来个就够；多了的没有用上"))
    if draft.topic_ref and ODD_PATH.search(draft.topic_ref):
        found.append(
            Hint("关联选题", f"「{draft.topic_ref}」", "", "看着不像大脑里的页面路径：要写成相对 ~/.mmb/brain/ 的路径，例如 xuanti/2026-12-11-进货账.md")
        )
    if not draft.topic_ref and topic_pages(root):
        found.append(Hint("关联选题", "没写", "", "大脑里有选题页面：这条稿对应哪一页，把相对 ~/.mmb/brain/ 的路径写上"))
    if not draft.review:
        found.append(
            Hint("自查", "一项都没记", "", "闸门过完了，没过闸门的（要改、证据不够、不适用）要一项一项记进稿子文件的「自查」里，会员看得到你查了什么")
        )
    return found


def hint_lines(draft: Draft, reviewed: Reviewed) -> list[str]:
    """核对出来的提示，一类一块，块与块之间空一行；什么都没查到的那一块如实说。"""
    blocks: list[str] = []
    if reviewed.placeholders:
        blocks.append(
            "\n".join(
                [
                    "必须清除的错误（正稿硬门禁——含未完成占位，保存会被拒绝）：",
                    *[f"  - {item.line()}" for item in reviewed.placeholders],
                    f"  处理办法：{FINAL_ONLY_MESSAGE}",
                ]
            )
        )
    if reviewed.risks:
        blocks.append("\n".join(["违禁词提示（逐条看：命中不等于违规，没命中也不等于安全；它不是平台审核结论）：", *[f"  - {hint.line()}" for hint in reviewed.risks]]))
    if reviewed.names:
        blocks.append("\n".join(["专名提示：", *[f"  - {hint.line()}" for hint in reviewed.names]]))
    if reviewed.gates:
        blocks.append("\n".join(["闸门的机械提示（脚本只查得了下面这些；其余的要你照参考资料逐道过）：", *[f"  - {hint.line()}" for hint in reviewed.gates]]))
    if not reviewed.risks and not reviewed.names and not reviewed.gates:
        blocks.append("没有查到违禁词、专名和机械问题。")
    if draft.review:
        blocks.append(
            "\n".join(
                [
                    "写稿自查（你记下的，没过的）：",
                    *[f"  - {item.code}（{item.verdict}）：{item.note}" + (f"（引文：{item.quote}）" if item.quote else "") for item in draft.review],
                ]
            )
        )
    if reviewed.nits:
        blocks.append("\n".join(["稿子里的小毛病：", *[f"  - {hint.line()}" for hint in reviewed.nits]]))
    return [*blocks, ""]


@dataclass(frozen=True)
class Reviewed:
    """核对一版稿子的全部结果：它会存成哪一稿的第几版、分成哪几节、按什么语速算、查出了哪些提示。"""

    plan: Plan
    parts: tuple[Section, ...]
    pace: Pace
    risks: tuple[Hint, ...]
    names: tuple[Hint, ...]
    gates: tuple[Hint, ...]
    nits: tuple[Hint, ...]
    placeholders: tuple[Placeholder, ...] = ()

    @property
    def total(self) -> int:
        return sum(section.chars for section in self.parts)

    @property
    def member_hints(self) -> tuple[Hint, ...]:
        """给会员看的那三类提示：违禁词、写错的专名、闸门里查得出的。"""
        return (*self.risks, *self.names, *self.gates)

    @property
    def lengths(self) -> tuple[str, str]:
        """整篇的原速时长与成片时长，连「约」一起说好的。"""
        return about(self.pace.seconds(self.total)), about(self.pace.finished(self.total))


def review(home: Path, skill: Path, draft: Draft) -> Reviewed:
    """把一版稿子从头到尾核对一遍。只读，不写任何东西。

    违禁词与写错的专名，正文、推荐标题、推荐标签都查（极限词最爱出现在标题里）；时长和闸门只管正文。
    """
    root = brain.folder(home)
    plan = plan_for(root, draft)
    parts = tuple(split_sections(draft.body))
    pace = read_pace(root)
    names, banned = account_tables(root)
    checked = (
        *parts,
        *(Section("", title, f"推荐标题第 {number} 个") for number, title in enumerate(draft.titles, start=1)),
        *(Section("", tag, f"推荐标签第 {number} 个") for number, tag in enumerate(draft.tags, start=1)),
    )
    return Reviewed(
        plan=plan,
        parts=parts,
        pace=pace,
        risks=tuple(risk_hints(checked, [*banned, *load_risks(skill)])),
        names=tuple(name_hints(checked, names)),
        gates=tuple(gate_hints(parts, pace)),
        nits=tuple(
            [
                *nit_hints(draft, parts, root),
                *breath_hints(parts, pace),
                *quote_hints(draft, parts),
                *onscreen_hints(draft),
                *promise_hints(draft, parts),
            ]
        ),
        placeholders=tuple(placeholders_of(draft, parts)),
    )


def report(draft: Draft, reviewed: Reviewed) -> list[str]:
    """说给 agent 听的核对结果：预计总时长、各类提示、脚本查不了的那一句。"""
    lines = timing_report(draft, reviewed.parts, reviewed.pace)
    lines.append("")
    lines += hint_lines(draft, reviewed)
    lines.append(
        "脚本查不了的，要你照参考资料逐道过：闸门 G1–G30、开头四项（H1–H4）、观众席七问（D1–D7）、去 AI 腔的 38 项——"
        "见 references/gates.md 与 references/humanizer.md。提示不是平台审核结论；稿子好不好，最后还得你坐在观众席上读一遍。"
    )
    return lines


def check(home: Path, skill: Path, draft: Draft) -> str:
    """只核对不保存。含未完成占位时按正稿硬门禁报错。"""
    reviewed = review(home, skill, draft)
    head = f"MMB 逐字稿：只核对、没保存。《{draft.title}》，保存出来会是 {reviewed.plan.serial} 的第 {reviewed.plan.version} 版。"
    if reviewed.placeholders:
        raise ScriptError(
            "\n".join([head, "", *report(draft, reviewed), "", _placeholder_block_message(reviewed.placeholders, "核对未通过")])
        )
    return "\n".join([head, "", *report(draft, reviewed), "", "下一步：改好了运行本脚本 --save <稿子文件>。"])


# ---- 大脑里的逐字稿页面：frontmatter + 这一版的稿子 + 只追加的时间线 ----


def page_text(draft: Draft, reviewed: Reviewed, project: str = "") -> str:
    """大脑里的逐字稿页面：frontmatter 放结构化字段（稿号、版本、关联选题、阶段……），正文是这一版的稿子，底部是时间线。"""
    plan, pace, parts = reviewed.plan, reviewed.pace, reviewed.parts
    today = brain.today()
    total = reviewed.total
    raw, finished = reviewed.lengths
    fields: dict[str, str] = {"页面": "逐字稿", "稿号": plan.serial, "版本": str(plan.version), "标题": draft.title, "选题": draft.topic}
    if draft.topic_ref:
        fields["关联选题"] = draft.topic_ref
    if project:
        fields["项目"] = project
    if draft.hook_type:
        fields["钩子类型"] = draft.hook_type  # 这一稿开头用的路数：下次写稿摆出来防连用两次
    fields.update(
        {
            "阶段": STAGE_DRAFT,
            "日期": today,
            "更新": today,
            "字数": str(total),
            "预计时长": f"原速{raw}，成片{finished}",
            "语速": f"每分钟 {pace.rate:g} 字，成片 {pace.speed:g} 倍速",
        }
    )
    page = [brain.frontmatter(fields), "", f"# 逐字稿：{draft.title}", ""]
    page.append(f"第 {plan.version} 版 · {STAGE_DRAFT} · {today} · {total} 个口播字 · 原速{raw}，成片{finished}。")
    page.append(f"选题：{draft.topic}")
    if draft.topic_ref:
        page.append(f"关联选题：{draft.topic_ref}")
    if draft.note:
        page.append(f"备注：{draft.note}")
    note = target_note(draft, pace, total)
    if note:
        page.append(note)
    if draft.hooks:
        page += ["", "## 开头候选", ""]
        for hook in draft.hooks:
            cells = [f"- 【{hook.way}】{hook.line}"]
            if hook.payoff:
                cells.append(f"兑现：{hook.payoff}")
            if hook.pick:
                cells.append("首推")
            if hook.why:
                cells.append(hook.why)
            page.append("；".join(cells))
    if draft.onscreen:
        page += ["", "## 屏上字", ""]
        page += [f"- {line}" for line in draft.onscreen]
    page += ["", "## 结构大纲", ""]
    page += outline_rows(draft, parts, pace)
    page += ["", "## 正文", ""]
    for section in parts:
        if section.heading:
            page += [f"### {section.heading}", ""]
        page += [section.text, ""]
    page += ["## 推荐标题", ""]
    page += [f"{number}. {title}" for number, title in enumerate(draft.titles, start=1)]
    page += ["", "## 推荐标签", ""]
    page += [f"- {tag.lstrip('#')}" for tag in draft.tags]
    page += ["", "## 违禁词与写稿提示", ""]
    page += [f"- {hint.line()}" for hint in reviewed.member_hints] or [
        "- 脚本没查到违禁词、写错的专名和机械上的问题——这不等于稿子没问题。"
    ]
    page.append("- 脚本只查得了其中几道闸门；其余的由 AI 照 skill 目录里的参考资料逐道过。提示不是平台审核结论。")
    if draft.review:
        page += ["", "## 写稿自查", ""]
        page += [f"- {item.code}（{item.verdict}）：{item.note}" + (f"（引文：{item.quote}）" if item.quote else "") for item in draft.review]
    page += ["", brain.TIMELINE_HEADING, "", f"- {today} 逐字稿：写了第 {plan.version} 版（{STAGE_DRAFT}）。", ""]
    return "\n".join(page)


def outline_rows(draft: Draft, parts: Sequence[Section], pace: Pace) -> list[str]:
    """结构大纲：分了小节的按小节列（名字、字数、时长、这一节的要点）；没分的照大纲原样列。"""
    points = dict(draft.outline)
    if len(parts) > 1 or parts[0].heading:
        rows: list[str] = []
        for section in parts:
            cells = [section.heading or "（没起名的小节）", f"{section.chars} 字，{about(pace.seconds(section.chars))}"]
            if points.get(section.heading):
                cells.append(points[section.heading])
            rows.append("- " + "：".join(cells))
        return rows
    return [f"- {part}：{point}" for part, point in draft.outline] or ["- （这一稿没有分小节）"]


# ---- 给工作台看的页面：一个自包含的 HTML ----

STYLE = """
body{background-color:var(--paper);color:var(--ink);font:16.5px/1.9 var(--body)}
.sheet{max-width:880px;margin:30px auto 64px;padding:42px 48px 36px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
.sheet::before{content:"";position:absolute;left:48px;right:48px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.eyebrow{margin:0 0 8px;font-family:var(--mono);font-size:11px;letter-spacing:.12em;color:var(--moss)}
h1{margin:0 0 6px;font-size:clamp(30px,4vw,40px);line-height:1.18}
h2{margin:8px 0 14px;padding-top:22px;border-top:1.5px dashed var(--line-strong);font-size:23px;line-height:1.25}
h3{margin:0;font-size:19px}
.topic{margin:8px 0 0;color:var(--muted)}
.note-line{margin:4px 0 0;color:var(--muted)}
.facts{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px;margin:20px 0 0}
.facts div{background:var(--paper);border:1.5px solid var(--line-strong);border-left:4px solid var(--gold);border-radius:12px;padding:10px 13px}
.facts dt{font-family:var(--mono);font-size:11px;letter-spacing:.07em;color:var(--muted)}
.facts dd{margin:2px 0 0;font-weight:600}
button{font:inherit;font-size:13.5px;line-height:1.5;padding:5px 13px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink);box-shadow:1.5px 1.5px 0 rgba(23,34,15,.14);cursor:pointer;transition:transform .14s ease,box-shadow .14s ease,background .14s ease}
button:hover{border-color:var(--ink);background:var(--faint);transform:translate(-1px,-1px);box-shadow:3px 3px 0 rgba(23,34,15,.16)}
button:disabled{opacity:.5;cursor:default;transform:none;box-shadow:none}
.actions{margin:14px 0 0;display:flex;flex-wrap:wrap;gap:8px;align-items:center}
ol{margin:0;padding:0;list-style:none}
.outline li{display:flex;flex-wrap:wrap;gap:2px 14px;padding:10px 0;border-bottom:1px dashed var(--line-strong)}
.outline .name{font-weight:700}
.outline .meta,.beat .meta{font-family:var(--mono);font-size:11.5px;color:var(--muted);white-space:nowrap}
.outline .point{flex-basis:100%;color:var(--muted)}
.beat{margin:0 0 22px;padding:10px 0 10px 18px;border-left:4px solid var(--gold);background:linear-gradient(90deg,rgba(232,176,46,.08),transparent 55%);border-radius:0 10px 10px 0}
.beat-head{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 12px;margin-bottom:8px}
.beat-head button,.titles button{margin-left:auto}
.beat-body p{margin:0 0 13px;font-size:17px}
.beat-body p:last-child{margin-bottom:0}
.titles li{display:flex;align-items:center;gap:14px;padding:10px 0;border-bottom:1px dashed var(--line-strong)}
.titles li:last-child{border-bottom:0}
.titles li:first-child .title-text{font-weight:700}
.tags{margin:0 0 10px}
.tag{display:inline-block;margin:0 8px 8px 0;padding:2px 11px;border-radius:999px;background:rgba(78,106,28,.10);border:1px solid rgba(78,106,28,.3);color:var(--moss-deep);font-family:var(--mono);font-size:12.5px}
.hints li{margin:0 0 11px;padding-left:1em;text-indent:-1em}
.hints code,.foot code{font:13px/1.6 var(--mono);background:var(--faint);padding:1px 6px;border-radius:6px}
.hooktabs{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 12px}
.hooktabs button.active{border-color:var(--ink);background:var(--gold);font-weight:700}
.hookcards li{margin:0 0 12px;padding:12px 15px;border:1.5px solid var(--line-strong);border-radius:13px;background:var(--paper);list-style:none}
.hookcards li.hidden{display:none}
.hookcards .pick{border-color:var(--gold);background:rgba(232,176,46,.18);box-shadow:var(--shadow-hard)}
.hookcards .way{font-weight:700;color:var(--moss-deep)}
.hookcards .meta{font-size:13.5px;color:var(--muted)}
.onscreen .line{display:inline-block;margin:0 8px 8px 0;padding:3px 12px;border:1.5px solid var(--line-strong);border-radius:9px;background:var(--paper);font-weight:600}
.save-note{font-size:14px;color:var(--moss-deep);min-height:1.6em;margin:8px 0 0;font-weight:600}
.editor{width:100%;font:inherit;line-height:1.9;padding:11px 13px;border:1.5px solid var(--line-strong);border-radius:11px;background:var(--paper);color:var(--ink);resize:vertical}
.note{margin:12px 0 0;font-size:13.5px;color:var(--muted)}
.foot{margin:30px 0 0;padding-top:14px;border-top:1.5px dashed var(--line-strong);font-size:13px;color:var(--muted)}
.none{color:var(--muted)}
@media (max-width:640px){.sheet{margin:0;padding:24px 18px;border:0;border-radius:0;box-shadow:none}.sheet::before{display:none}h1{font-size:27px}.beat-body p{font-size:16px}}
"""

SCRIPT = """(function () {
  function textOf(beat) {
    var area = beat.querySelector("textarea");
    return area ? area.value : (beat.getAttribute("data-raw") || "");
  }
  function spoken() {
    var parts = [], beats = document.querySelectorAll(".beat"), index;
    for (index = 0; index < beats.length; index++) { parts.push(textOf(beats[index])); }
    return parts.join("\\n\\n");
  }
  function tags() {
    var out = [], items = document.querySelectorAll("#tags .tag"), index;
    for (index = 0; index < items.length; index++) { out.push(items[index].textContent); }
    return out.join(" ");
  }
  function valueFor(key) {
    if (key === "beats") { return spoken(); }
    if (key === "tags") { return tags(); }
    var node = document.getElementById(key);
    return node ? node.innerText : "";
  }
  function escapeHtml(text) {
    return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  }
  function paragraphs(text) {
    var blocks = text.split(/\\n\\s*\\n/), out = [], index, one;
    for (index = 0; index < blocks.length; index++) {
      one = blocks[index].replace(/^\\s+|\\s+$/g, "");
      if (one) { out.push("<p>" + escapeHtml(one).replace(/\\n/g, "<br>") + "</p>"); }
    }
    return out.join("");
  }
  function showBeat(beat) {
    var body = beat.querySelector(".beat-body");
    body.innerHTML = paragraphs(beat.getAttribute("data-raw") || "");
  }
  function setEditing(beat, on) {
    var button = beat.querySelector("button[data-edit]");
    var revert = beat.querySelector("button[data-revert]");
    if (on) {
      var body = beat.querySelector(".beat-body");
      var area = document.createElement("textarea");
      area.className = "editor";
      area.value = beat.getAttribute("data-raw") || "";
      area.rows = Math.max(6, Math.min(30, area.value.split("\\n").length + 2));
      body.textContent = "";
      body.appendChild(area);
      area.focus();
      button.textContent = "改好了";
      if (revert) { revert.style.display = ""; }
      return;
    }
    showBeat(beat);
    button.textContent = "改这一节";
    if (revert) { revert.style.display = "none"; }
  }
  function draftJSON() {
    var main = document.querySelector("main.sheet"), index;
    var sections = [], beats = document.querySelectorAll(".beat");
    for (index = 0; index < beats.length; index++) {
      var head = beats[index].querySelector("h3");
      var raw = textOf(beats[index]);
      sections.push(head ? "## " + head.textContent + "\\n" + raw : raw);
    }
    var titles = [], titleNodes = document.querySelectorAll(".title-text");
    for (index = 0; index < titleNodes.length; index++) { titles.push(titleNodes[index].textContent); }
    var tags = [], tagNodes = document.querySelectorAll("#tags .tag");
    for (index = 0; index < tagNodes.length; index++) { tags.push(tagNodes[index].textContent.replace(/^#/, "")); }
    var draft = {
      "选题": main.getAttribute("data-topic") || "",
      "标题": main.getAttribute("data-title") || "",
      "稿号": main.getAttribute("data-serial") || "",
      "正文": sections.join("\\n\\n"),
      "标题候选": titles,
      "标签": tags
    };
    var ref = main.getAttribute("data-topic-ref");
    if (ref) { draft["关联选题"] = ref; }
    var target = main.getAttribute("data-target");
    if (target) { draft["目标时长"] = Number(target); }
    var note = main.getAttribute("data-note");
    if (note) { draft["备注"] = note; }
    var hookType = main.getAttribute("data-hook-type");
    if (hookType) { draft["钩子类型"] = hookType; }
    var outline = main.getAttribute("data-outline");
    if (outline && outline !== "[]") {
      var pairs = JSON.parse(outline);
      if (pairs.length) {
        draft["大纲"] = pairs.map(function (pair) { return { "部分": pair[0], "要点": pair[1] }; });
      }
    }
    var hooks = main.getAttribute("data-hooks");
    if (hooks && hooks !== "[]") {
      var parsedHooks = JSON.parse(hooks);
      if (parsedHooks.length) { draft["开头候选"] = parsedHooks; }
    }
    var onscreen = main.getAttribute("data-onscreen");
    if (onscreen && onscreen !== "[]") {
      var parsedOnscreen = JSON.parse(onscreen);
      if (parsedOnscreen.length) { draft["屏上字"] = parsedOnscreen; }
    }
    return draft;
  }
  function draftMessage() {
    return "这是我在逐字稿里改好的稿子。请把下面的 JSON 存成一个 UTF-8 的文件，先运行逐字稿脚本的 --check 核对，" +
      "改到没问题再 --save 存成下一版（稿号已经在里面，存出来是这一稿的下一版；" +
      "自查别照抄上一版的——照闸门把改过的这一版重新过一遍、重新记）：\\n\\n" + JSON.stringify(draftJSON(), null, 2);
  }
  function onWorkbench() {
    var host = window.location.hostname;
    return (window.location.protocol === "http:" || window.location.protocol === "https:") &&
      (host === "127.0.0.1" || host === "localhost");
  }
  function say(message, sticky) {
    var note = document.getElementById("save-note");
    if (!note) { return; }
    note.textContent = message;
    if (sticky) { return; }
    setTimeout(function () { note.textContent = ""; }, 6000);
  }
  function saveAsNewVersion(button) {
    if (!onWorkbench()) {
      say("这里不是在工作台里打开的：用下面「复制修改后的稿子」，把话粘回对话里存。", true);
      return;
    }
    button.disabled = true;
    fetch('/api/zhuizigao/save', {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draftJSON())
    }).then(function (response) {
      return response.json().catch(function () { return { "ok": false, "消息": "工作台没回话" }; });
    }).then(function (answer) {
      if (answer && answer["ok"]) {
        say("已保存：存成了这一稿的第 " + answer["版本"] + " 版。工作台的左菜单刷新一下，就能切到新版。", true);
        return;
      }
      var reason = (answer && answer["消息"]) ? answer["消息"] : "没存上";
      say(reason + "——用下面「复制修改后的稿子」，把话粘回对话里存。", true);
    }).catch(function () {
      say("没存上（工作台没开着，或者这里是直接打开的）：用下面「复制修改后的稿子」，把话粘回对话里存。", true);
    }).then(function () { button.disabled = false; });
  }
  function legacy(value) {
    var area = document.createElement("textarea"), ok = false;
    area.value = value;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(area);
    return ok;
  }
  function copy(value, button) {
    var done = function () {
      var old = button.textContent;
      button.textContent = "已复制";
      button.disabled = true;
      setTimeout(function () { button.textContent = old; button.disabled = false; }, 1500);
    };
    if (!value) { return; }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(value).then(done, function () { if (legacy(value)) { done(); } });
      return;
    }
    if (legacy(value)) { done(); }
  }
  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var edit = target.closest("button[data-edit]");
    if (edit) {
      var beat = edit.closest(".beat");
      var area = beat.querySelector("textarea");
      if (area) { beat.setAttribute("data-raw", area.value); setEditing(beat, false); }
      else { setEditing(beat, true); }
      return;
    }
    var revert = target.closest("button[data-revert]");
    if (revert) { setEditing(revert.closest(".beat"), false); return; }
    var make = target.closest("button[data-draft]");
    if (make) { copy(draftMessage(), make); return; }
    var save = target.closest("button[data-save]");
    if (save) { saveAsNewVersion(save); return; }
    var tab = target.closest("button[data-hook-tab]");
    if (tab) {
      var chosen = tab.getAttribute("data-hook-tab");
      var tabs = document.querySelectorAll("button[data-hook-tab]"), panels = document.querySelectorAll("[data-hook-panel]"), i;
      for (i = 0; i < tabs.length; i++) {
        tabs[i].classList.toggle("active", tabs[i].getAttribute("data-hook-tab") === chosen);
      }
      for (i = 0; i < panels.length; i++) {
        panels[i].classList.toggle("hidden", chosen !== "all" && panels[i].getAttribute("data-hook-panel") !== chosen);
      }
      return;
    }
    var button = target.closest("button[data-copy]");
    if (button) { copy(valueFor(button.getAttribute("data-copy")), button); }
  });
})();
"""


def copy_button(target: str, label: str, extra: str = "") -> str:
    return f'<button type="button" data-copy="{target}"{extra}>{label}</button>'


TAGS_JOIN = ' data-join=" "'  # 「复制全部标签」把标签用空格连起来


def paragraphs(text: str) -> str:
    """一节要念的话：空行分段，段内的换行留着（一句一行念着顺口，复制出来也是这样）。"""
    blocks = []
    for block in re.split(r"\n\s*\n", text):
        if block.strip():
            blocks.append("<p>" + escape(block.strip(), quote=True).replace("\n", "<br>") + "</p>")
    return "\n".join(blocks)


def speed_text(pace: Pace) -> str:
    return f"成片 {pace.speed:g} 倍速" if pace.speed != 1 else "原速"


def render(home: Path, draft: Draft, reviewed: Reviewed) -> str:
    """把这一版稿子渲染成一页自包含的 HTML：样式和脚本都写在文件里，不引用任何外部的东西。

    会员和 agent 写的每一个字都过 escape：稿子里夹着网页代码也不会被执行。
    """
    plan, pace, parts = reviewed.plan, reviewed.pace, reviewed.parts
    today = brain.today()
    total = reviewed.total
    raw, finished = reviewed.lengths

    def e(value: str) -> str:
        return escape(value, quote=True)

    hooks_payload = [
        {
            "机制": hook.way,
            "文案": hook.line,
            **({"兑现段落": hook.payoff} if hook.payoff else {}),
            **({"推荐": True} if hook.pick else {}),
            **({"理由": hook.why} if hook.why else {}),
        }
        for hook in draft.hooks
    ]
    out = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<title>逐字稿：{e(draft.title)}（第 {plan.version} 版）</title>",
        f"<style>{theme.css(True)}{STYLE}</style>",
        "</head>",
        "<body>",
        '<header class="dlv-bar">'
        f'<div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">'
        "<b>Make Money Buddy</b><em>逐字稿</em></div>"
        '<div class="spacer"></div>'
        f'<span class="meta">第 {plan.version} 版 · {today}</span>'
        "</header>",
        # 在线编辑的闭环要用的几样：稿号、选题、标题、关联选题、目标时长、备注、大纲、开头候选与屏上字。页面不存任何东西——
        # 改完点「保存为新一版」或导出成一份稿子文件（JSON），下一版不把它们弄丢。
        f'<main class="sheet" data-serial="{e(plan.serial)}" data-topic="{e(draft.topic)}" data-title="{e(draft.title)}"'
        f' data-topic-ref="{e(draft.topic_ref)}" data-target="{"" if draft.target is None else draft.target}"'
        f' data-note="{e(draft.note)}" data-hook-type="{e(draft.hook_type)}"'
        f" data-outline='{e(json.dumps([[part, point] for part, point in draft.outline], ensure_ascii=False))}'"
        f" data-hooks='{e(json.dumps(hooks_payload, ensure_ascii=False))}'"
        f" data-onscreen='{e(json.dumps(list(draft.onscreen), ensure_ascii=False))}'>",
        '<header class="head">',
        f'<p class="eyebrow">逐字稿 · 第 {plan.version} 版 · {today}</p>',
        f"<h1>{e(draft.title)}</h1>",
        f'<p class="topic">选题：{e(draft.topic)}</p>',
    ]
    if draft.topic_ref:
        out.append(f'<p class="note-line">关联的选题：{e(draft.topic_ref)}</p>')
    if draft.note:
        out.append(f'<p class="note-line">备注：{e(draft.note)}</p>')
    out.append('<dl class="facts">')
    out.append(f"<div><dt>预计总时长</dt><dd>原速{raw}；成片{finished}</dd></div>")
    out.append(f"<div><dt>口播字数</dt><dd>{total} 个字</dd></div>")
    out.append(f"<div><dt>语速</dt><dd>每分钟 {pace.rate:g} 字，{speed_text(pace)}</dd></div>")
    target = target_note(draft, pace, total)
    if target:
        out.append(f"<div><dt>目标时长</dt><dd>{e(target)}</dd></div>")
    out += ["</dl>", f'<p class="actions">{copy_button("beats", "复制全文")} <button type="button" data-save>保存为新一版</button> <button type="button" data-draft>复制修改后的稿子</button></p>']
    out.append('<p class="save-note" id="save-note"></p>')
    out.append(
        '<p class="note">在这里就能改：点每一节右边的「改这一节」。改完点「保存为新一版」——在工作台里打开时直接存成下一版；'
        '不在工作台里打开时，点「复制修改后的稿子」，把复制到的话粘回对话里，我会把它存成下一版。这一版不会改动。</p>'
    )
    out.append("</header>")

    if draft.hooks:
        active_idx = next((idx for idx, hook in enumerate(draft.hooks) if hook.pick), 0)
        out += ["<section>", "<h2>开头 3 秒卡</h2>"]
        if len(draft.hooks) > 1:
            out.append('<div class="hooktabs">')
            for idx, hook in enumerate(draft.hooks):
                active = ' class="active"' if idx == active_idx else ""
                label = f"{hook.way}（首推）" if hook.pick else hook.way
                out.append(f'<button type="button" data-hook-tab="{idx}"{active}>{e(label)}</button>')
            out.append('<button type="button" data-hook-tab="all">全部展开</button>')
            out.append("</div>")
        out.append('<ol class="hookcards">')
        for idx, hook in enumerate(draft.hooks):
            meta = []
            if hook.payoff:
                meta.append(f"兑现：{hook.payoff}")
            if hook.pick:
                meta.append("首推")
            classes = []
            if hook.pick:
                classes.append("pick")
            if len(draft.hooks) > 1 and idx != active_idx:
                classes.append("hidden")
            cls_attr = f' class="{" ".join(classes)}"' if classes else ""
            out.append(f'<li data-hook-panel="{idx}"{cls_attr}><span class="way">【{e(hook.way)}】</span> {e(hook.line)}')
            if meta:
                out.append(f'<span class="meta">（{"；".join(e(item) for item in meta)}）</span>')
            if hook.why:
                out.append(f'<br><span class="meta">{e(hook.why)}</span>')
            out.append("</li>")
        out += ["</ol>", "</section>"]
    if draft.onscreen:
        out += ["<section>", "<h2>屏上字建议</h2>", '<p class="onscreen">']
        out.append(" ".join(f'<span class="line">{e(line)}</span>' for line in draft.onscreen))
        out += ["</p>", '<p class="note">画面上的短句：每条不超过 12 个字，不复读口播。</p>', "</section>"]

    out += ["<section>", "<h2>结构大纲</h2>", '<ol class="outline">']
    points = dict(draft.outline)
    if len(parts) > 1 or parts[0].heading:
        for section in parts:
            out.append(
                f'<li><span class="name">{e(section.heading or "（没起名的小节）")}</span>'
                f'<span class="meta">{section.chars} 字 · {about(pace.seconds(section.chars))}</span>'
            )
            if points.get(section.heading):
                out.append(f'<span class="point">{e(points[section.heading])}</span>')
            out.append("</li>")
    else:
        out += [f'<li><span class="point">{e(part)}：{e(point)}</span></li>' for part, point in draft.outline] or [
            '<li><span class="point none">这一稿没有分小节，整篇一篇。</span></li>'
        ]
    out += ["</ol>", "</section>", "<section>", "<h2>逐字稿</h2>"]
    for number, section in enumerate(parts, start=1):
        # data-raw 带着这一节的原文：「改这一节」从这里进编辑，「恢复原样」回到它；改好了再写回它
        out.append(f'<section class="beat" data-raw="{e(section.text)}">')
        out.append('<div class="beat-head">')
        if section.heading:
            out.append(f"<h3>{e(section.heading)}</h3>")
        out.append(
            f'<span class="meta">{section.chars} 字 · {about(pace.seconds(section.chars))}</span>'
            f'{copy_button(f"beat-{number}", "复制这一节")}'
            f' <button type="button" data-edit>改这一节</button>'
            f' <button type="button" data-revert style="display:none">恢复原样</button></div>'
        )
        out.append(f'<div class="beat-body" id="beat-{number}">{paragraphs(section.text)}</div>')
        out.append("</section>")
    out += ["</section>", "<section>", "<h2>推荐标题</h2>", '<ol class="titles">']
    for number, title in enumerate(draft.titles, start=1):
        out.append(f'<li><span class="title-text" id="title-{number}">{e(title)}</span>{copy_button(f"title-{number}", "复制")}</li>')
    out += ["</ol>", "</section>", "<section>", "<h2>推荐标签</h2>", '<p class="tags" id="tags">']
    out.append(" ".join(f'<span class="tag">#{e(tag.lstrip("#"))}</span>' for tag in draft.tags))
    out += ["</p>", f'<p class="actions">{copy_button("tags", "复制全部标签", TAGS_JOIN)}</p>', "</section>"]

    member_hints = reviewed.member_hints
    out += ["<section>", "<h2>违禁词提示</h2>"]
    if member_hints:
        out.append('<ul class="hints">')
        out += [f"<li>{e(hint.line())}</li>" for hint in member_hints]
        out.append("</ul>")
    else:
        out.append('<p class="none">脚本没查到违禁词、写错的专名和机械上的问题——这不等于稿子没问题。</p>')
    out.append('<p class="note">这里只是提示，不是平台审核结论。脚本只查得了其中几道（开头、连报、网址、括号、念不出来的符号、口头禅）；其余的闸门由 AI 照参考资料逐道过。</p>')
    out.append("</section>")
    if draft.review:
        out += ["<section>", "<h2>写稿自查</h2>", '<ul class="hints">']
        out += [
            f"<li>{e(item.code)}（{e(item.verdict)}）：{e(item.note)}" + (f"（引文：{e(item.quote)}）" if item.quote else "") + "</li>"
            for item in draft.review
        ]
        out.append("</ul>")
        out.append("</section>")
    stored = show(page_at(home, plan))
    out += [
        '<footer class="foot">',
        "这一版已经存在你的电脑上。想改就回到对话里说，或者在这里改了点「保存为新一版」；"
        "改出来是下一版，这一版不变。这一稿的各版都在工作台的左菜单里（同一个编号下，新的在前）——那就是历史。",
        "</footer>",
        "</main>",
        f"<script>{SCRIPT}</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(out) + "\n"


def page_at(home: Path, plan: Plan) -> Path:
    """这一版稿子在大脑里的页面。"""
    return brain.folder(home) / brain.SCRIPT_DOMAIN / f"{plan.serial}-v{plan.version}.md"


# ---- 保存与定稿 ----


def take_back(path: Path) -> bool:
    """保存到一半失败：把这一次刚写进大脑的页面收回来（它是这一趟新建的，稿子还在稿子文件里）。收不回来说一声。"""
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def resolve_project(home: Path, draft: Draft, explicit: str = "") -> str:
    """这一稿挂到哪个项目：显式指定优先，其次按关联选题，最后按标题找/建。认不出时不硬造，返回空字符串。"""
    chosen = " ".join(str(explicit or draft.project).split())
    topic: object = draft.topic_ref.strip() if draft.topic_ref else (draft.topic if draft.topic else "")
    platform = ""
    account = brain.folder(home) / brain.ACCOUNT_PAGE
    if account.is_file():
        platform = brain.read_field(account, "平台") or ""
    try:
        project = xiangmu.claim(home, project=chosen, topic=topic, title=draft.title, platform=platform)
    except xiangmu.XiangmuError as error:
        raise ScriptError(str(error)) from error
    return project.serial if project is not None else ""


def _save_core(home: Path, skill: Path, draft: Draft, project: str = "") -> tuple[Reviewed, Path, Path, str]:
    """落盘的核心步骤：核对、过正稿硬门禁、校验自包含、写大脑、写交付物（失败回滚大脑页面）、写工作日志（失败不阻断）。"""
    reviewed = review(home, skill, draft)
    if reviewed.placeholders:
        raise ScriptError(_placeholder_block_message(reviewed.placeholders, "已拒绝保存"))
    brain.fix_typo(brain.folder(home))  # 老大脑里还留着笔误的目录名（zhuzigao）时顺手改过来：保存本来就要写大脑
    plan = reviewed.plan
    page_path = page_at(home, plan)
    project_serial = resolve_project(home, draft, project)
    html = render(home, draft, reviewed)
    problems = deliverable.self_contained(html, local_apis=LOCAL_APIS)
    if problems:
        listed = "\n".join(f"  - {problem}" for problem in problems)
        raise ScriptError(f"渲染出来的页面不符合交付物契约，这一版没有保存（大脑里也没写）：\n{listed}\n这是 MMB 自己的毛病：运行诊断（/mmb-zhenduan）查清卡在哪。")
    try:
        brain.write(page_path, page_text(draft, reviewed, project_serial))
    except brain.BrainError as error:
        raise ScriptError(f"大脑里写不进这一版稿子（{error}）。") from error
    manifest: dict[str, object] = {
        "标题": draft.title,
        "类型": "逐字稿",
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": plan.version,
        "编号": plan.serial,
        "大脑页面": [f"brain/{brain.SCRIPT_DOMAIN}/{page_path.name}"],
        "本地接口": list(LOCAL_APIS),
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        placed = deliverable.write(home, SKILL, f"{plan.serial}-v{plan.version}", manifest, html)
    except (deliverable.DeliverableError, OSError) as error:
        # 大脑是事实源，页面是渲染结果：页面没写成，就别在大脑里留下一版没有页面的稿——把刚写的页面收回来，重跑还是这一版
        if take_back(page_path):
            state = f"刚写的页面收回来了，这一版就当没存过；排除以后再运行一次 --save，存出来还是 {plan.serial} 的第 {plan.version} 版。"
        else:
            state = (
                f"刚写的大脑页面（{show(page_path)}）没收回来：大脑里多了这一版、却没有页面。"
                "把这一页删掉再运行 --save，存出来还是这一版；不删的话会存成下一版。"
            )
        raise ScriptError(
            "这一版没存成：大脑里的页面写好了，可给工作台看的那一页稿子（网页文件）没生成出来。\n"
            f"  {error}\n{state}\n看看家目录是不是有写入权限。"
        ) from error
    if project_serial:
        try:
            xiangmu.attach(
                home,
                project_serial,
                brain_page=f"brain/{brain.SCRIPT_DOMAIN}/{page_path.name}",
                manifest=placed / deliverable.MANIFEST,
            )
        except xiangmu.XiangmuError as error:
            raise ScriptError(f"这一版稿子存好了，但项目页没挂上：{error}") from error
    unlogged = ""
    try:
        brain.log(home, "逐字稿", f"写好了《{draft.title}》第 {plan.version} 版")
    except brain.BrainError as error:
        # 留痕是顺手的一步：日志没记上不能挡住保存（大脑页面和给工作台看的页面已经写好了）
        unlogged = f"工作日志没记上（{error}），不影响这一版稿子；跟会员说一声，问问就看不到「最近写了逐字稿」这一条。\n"
    return reviewed, page_path, placed, unlogged


def save(home: Path, skill: Path, draft: Draft, project: str = "") -> str:
    """核对之后保存：大脑一页、工作台一页、工作日志一条。先确认页面合契约，再落盘；页面没写成，这一版就不算存过。"""
    reviewed, page_path, placed, unlogged = _save_core(home, skill, draft, project)
    plan = reviewed.plan
    head = [
        f"已保存：《{draft.title}》第 {plan.version} 版（正稿已生成，大脑阶段：{STAGE_DRAFT}）。",
        f"  大脑：{show(page_path)}",
        f"  页面：{show(placed / 'index.html')}",
        "",
    ]
    tail = [
        "",
        f"{unlogged}跟会员说一句（用大白话）：正稿写好了，一共{about(reviewed.pace.finished(reviewed.total))}；"
        f"上面那个网页文件用浏览器打开就能看全文、能一键复制（把它的位置告诉会员）；"
        f"违禁词与写稿提示有 {len(reviewed.member_hints)} 条，是要他自己看一眼的。想改哪里直接说——改出来是下一版，旧的这一版不动。",
        f"会员说这一版可以了：运行本脚本 --approve {plan.serial}，把它标成已定稿。",
    ]
    return "\n".join([*head, *report(draft, reviewed), *tail])


def save_from_workbench(
    payload: dict[str, object], home: Path | None = None, skill: Path | None = None
) -> dict[str, object]:
    """工作台同源保存后端入口：接收逐字稿页传来的修改后稿子 JSON，校验并存成该稿的下一版。

    home 是会员的家目录（不传就是这台电脑上这个进程的家）；skill 是这个 skill 的目录（不传就按这份 MMB 的目录找）。
    出错返回 ``{"ok": False, "消息": ...}``，绝不向外抛未捕获异常。
    """
    try:
        resolved_home = home if home is not None else Path.home()
        if not brain.initialized(resolved_home):
            return {"ok": False, "消息": "大脑还没初始化，先运行 /mmb-caifang 做初始化。"}
        draft = parse_draft(payload, "工作台传来的稿子")
        here = skill if skill is not None else Path(__file__).resolve().parent.parent / "skills" / "xiegao" / SKILL
        reviewed, _, placed, _ = _save_core(resolved_home, here, draft)
        plan = reviewed.plan
        return {
            "ok": True,
            "稿号": plan.serial,
            "版本": plan.version,
            "交付物路径": str(placed),
            "入口地址": f"/d/{SKILL}/{plan.serial}-v{plan.version}/index.html",
        }
    except ScriptError as error:
        return {"ok": False, "消息": str(error)}
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        return {"ok": False, "消息": f"读写大脑或交付物时出了问题（{error}）。"}
    except Exception as error:  # noqa: BLE001 —— 工作台接口兜底：绝不抛未捕获异常
        return {"ok": False, "消息": f"保存逐字稿时出了没料到的错（{type(error).__name__}: {error}）。"}


# 录后对照统计里常见的高频连接词与口癖。
CONNECTORS: tuple[str, ...] = ("其实", "然后", "就是", "所以", "但是", "因为", "不过", "而且", "后来", "说实话", "你看", "对吧")


def _next_actual_path(root: Path, serial: str) -> Path:
    """录后对照页面位置：首份叫 <稿号>-actual.md，之后顺延 <稿号>-actual-2.md，旧的不覆盖。"""
    folder = root / brain.SCRIPT_DOMAIN
    first = folder / f"{serial}-actual.md"
    if not first.exists():
        return first
    index = 2
    while (folder / f"{serial}-actual-{index}.md").exists():
        index += 1
    return folder / f"{serial}-actual-{index}.md"


def record_actual(home: Path, serial: str, source: str) -> str:
    """录后对照回流：把会员实际念/剪出来的口播文字原样存进大脑，附统计供下次写稿参考。"""
    root = brain.folder(home)
    if SERIAL.match(serial) is None:
        raise ScriptError("稿号应该是数字，例如 001——它是大脑里这一稿的编号，不带参数运行时列在「已经写过的逐字稿」里。")
    wanted = f"{int(serial):03d}"
    top = latest(versions(root), wanted)
    if top is None:
        raise ScriptError(f"大脑里没有稿号 {wanted} 的逐字稿。先运行本脚本 --save <稿子文件> 写一版；稿号看不带参数运行时列出的清单。")
    try:
        raw_text = Path(source).expanduser().read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise ScriptError(f"找不到实际口播文本文件 {source}。把会员实际念出来的文字存成一个 UTF-8 文本文件再运行。") from error
    except UnicodeDecodeError as error:
        raise ScriptError(f"实际口播文本文件 {source} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8 再运行。") from error
    except OSError as error:
        raise ScriptError(f"实际口播文本文件 {source} 读不出来（{error.strerror or error}）。") from error
    text = raw_text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise ScriptError(f"实际口播文本文件 {source} 是空的。")

    brain.fix_typo(root)
    version, latest_path = top
    title = brain.read_field(latest_path, "标题") or latest_path.stem
    sents = sentences(text)
    total_chars = spoken_length(text)
    first_three = sum(spoken_length(sent) for sent in sents[:3])
    avg_len = (total_chars / len(sents)) if sents else 0.0
    freq = sorted(
        ((word, text.count(word)) for word in CONNECTORS if text.count(word) > 0),
        key=lambda item: (-item[1], item[0]),
    )
    freq_text = "、".join(f"「{word}」{times} 次" for word, times in freq[:6]) if freq else "（无明显高频连接词）"

    today = brain.today()
    target = _next_actual_path(root, wanted)
    project_serial = brain.read_field(latest_path, "项目") or ""
    if not project_serial:
        account = brain.folder(home) / brain.ACCOUNT_PAGE
        platform = brain.read_field(account, "平台") or "" if account.is_file() else ""
        try:
            claimed = xiangmu.claim(
                home,
                topic=brain.read_field(latest_path, "关联选题") or "",
                title=title,
                platform=platform,
            )
        except xiangmu.XiangmuError:
            claimed = None
        project_serial = claimed.serial if claimed is not None else ""
    fields = {
        "页面": "录后对照",
        "稿号": wanted,
        "对照版本": str(version),
        "标题": title,
        "日期": today,
        "更新": today,
        "总字数": str(total_chars),
    }
    if project_serial:
        fields["项目"] = project_serial
    page_lines = [
        brain.frontmatter(fields),
        "",
        f"# 录后对照：{title}（{wanted}）",
        "",
        f"记录日期：{today} · 对照第 {version} 版 · 供后续写稿学会员真实口吻用（原样保存，不改原话）。",
        "",
        "## 口吻统计",
        "",
        f"- 总口播字数：{total_chars} 字（共 {len(sents)} 句）",
        f"- 前 3 句总字数：{first_three} 字",
        f"- 平均句长：{avg_len:.1f} 字/句",
        f"- 高频连接词：{freq_text}",
        "",
        "## 实际口播原文",
        "",
        text,
        "",
        brain.TIMELINE_HEADING,
        "",
        f"- {today} 逐字稿：录后对照回流，存下实际念出来的口播文本。",
        "",
    ]
    try:
        brain.write(target, "\n".join(page_lines))
    except brain.BrainError as error:
        raise ScriptError(f"大脑里写不进录后对照页面（{error}）。") from error
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, brain_page=f"brain/{brain.SCRIPT_DOMAIN}/{target.name}")
        except xiangmu.XiangmuError:
            pass
    unlogged = ""
    try:
        brain.log(home, "逐字稿", f"录后对照：记下了《{title}》（{wanted}）的实际口播文本")
    except brain.BrainError as error:
        unlogged = f"\n工作日志没记上（{error}），不影响这一份口吻样本。"
    return (
        f"已记录录后对照：《{title}》（{wanted}）。\n"
        f"  大脑：{show(target)}\n"
        f"  统计：共 {total_chars} 字；前 3 句总字数 {first_three} 字；平均句长 {avg_len:.1f} 字/句；高频连接词：{freq_text}。{unlogged}"
    )


def approve(home: Path, serial: str) -> str:
    """会员认可了：把这一稿最新的一版标成已定稿（frontmatter 的阶段 + 时间线加一行）。旧的那几版不动。"""
    root = brain.folder(home)
    if SERIAL.match(serial) is None:
        raise ScriptError("稿号应该是数字，例如 001——它是大脑里这一稿的编号，不带参数运行时列在「已经写过的逐字稿」里。")
    brain.fix_typo(root)  # 老大脑里还留着笔误的目录名（zhuzigao）时顺手改过来：定稿本来就要写大脑
    wanted = f"{int(serial):03d}"
    top = latest(versions(root), wanted)
    if top is None:
        raise ScriptError(f"大脑里没有稿号 {wanted} 的逐字稿。先运行本脚本 --save <稿子文件> 写一版；稿号看不带参数运行时列出的清单。")
    version, path = top
    title = brain.read_field(path, "标题") or path.stem
    stage = brain.read_field(path, "阶段")
    if stage == STAGE_FINAL:
        return f"《{title}》最新的一版（第 {version} 版）已经是定稿，不用再标。\n  大脑：{show(path)}"
    if stage is not None and stage != STAGE_DRAFT:
        raise ScriptError(
            f"这一稿最新的一版（第 {version} 版）现在标的阶段是「{stage}」，不是草稿——定稿这一步只把草稿标成已定稿，不往回改。"
            "标错了的话，请会员自己改这一页开头的「阶段」。"
        )
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as error:
        raise ScriptError(f"这一版的大脑页面（{show(path)}）不是 UTF-8 编码，读不出来。把它另存为 UTF-8 再运行。") from error
    except OSError as error:
        raise ScriptError(f"这一版的大脑页面（{show(path)}）读不出来（{error.strerror or error}）。") from error
    marked = brain.set_field(text, "阶段", STAGE_FINAL)
    if marked == text:
        raise ScriptError(
            f"这一版的大脑页面（{show(path)}）的开头找不到字段区（第一行要是 ---，字段写在两个 --- 之间），改不了「阶段」。"
            "这一页没动：请会员看一眼，修好了再运行。"
        )
    marked = marked.replace(f"第 {version} 版 · {STAGE_DRAFT} ·", f"第 {version} 版 · {STAGE_FINAL} ·", 1)  # 正文开头的说法也是当前的结论
    marked = brain.append_timeline(marked, f"{brain.today()} 逐字稿：会员认可了第 {version} 版，标成已定稿。")
    try:
        brain.write(path, marked)
        brain.log(home, "逐字稿", f"《{title}》第 {version} 版定稿（会员认可）")
    except brain.BrainError as error:
        if brain.read_field(path, "阶段") == STAGE_FINAL:
            return f"已定稿：《{title}》第 {version} 版。\n  大脑：{show(path)}\n工作日志没记上（{error}），不影响定稿；问问看不到「最近定了稿」这一条。"
        raise ScriptError(f"大脑里改不了这一版的阶段（{error}）。") from error
    return (
        f"已定稿：《{title}》第 {version} 版——会员认可了这一版。问问接下来会知道这条稿可以往下走了。\n"
        f"  大脑：{show(path)}\n"
        "跟会员说一句：这一版记下了。以后还想改，回到对话里说，改出来是下一版，这一版留作历史。"
    )


USAGE = (
    "用法：python3 zhuizigao.py                                  开始写稿：把大脑里的定位、口吻、对标档案、专名表摆出来\n"
    "      python3 zhuizigao.py --check 稿子文件                 只核对不保存：算预计总时长、查违禁词与专名、提示闸门\n"
    "      python3 zhuizigao.py --save 稿子文件                  核对并保存：写进大脑、生成一页能用浏览器打开的稿子、留工作日志\n"
    "      python3 zhuizigao.py --approve 稿号                   会员认可了：把这一稿最新的一版标成已定稿\n"
    "      python3 zhuizigao.py --record-actual 稿号 文本文件    录后对照回流：把会员实际念出来的口播文字存进大脑并附统计\n"
    "\n"
    "稿子文件是一份 UTF-8 的 JSON，格式见 SKILL.md。\n"
    "\n"
    "选项：\n"
    "  --项目 项目编号       显式挂到哪个项目（例如 p001）；不写就按选题/标题认领\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """逐字稿脚本的参数；写错参数时的提示也是中文的。一次只做一件事：--check、--save、--approve、--record-actual 不许同时给。"""
    from .usage import Parser

    parser = Parser(prog="python3 zhuizigao.py", usage_text=USAGE, entry="python3 zhuizigao.py")
    parser.add_argument("--check", metavar="稿子文件", help="只核对不保存")
    parser.add_argument("--save", metavar="稿子文件", help="核对并保存")
    parser.add_argument("--项目", dest="project", metavar="项目编号", default="", help="显式挂到哪个项目（例如 p001）；不写就按选题/标题认领")
    parser.add_argument("--approve", metavar="稿号", help="把这一稿最新的一版标成已定稿")
    parser.add_argument("--record-actual", nargs=2, metavar=("稿号", "文本文件"), help="录后对照：保存会员实际念出来的口播文本")
    args = parser.parse_args(argv)
    if sum(1 for done in (args.check, args.save, args.approve, args.record_actual) if done) > 1:
        parser.error("--check、--save、--approve、--record-actual 一次只能给一个。")
    return args


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """逐字稿的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if not brain.initialized(home):
            said = not_initialized()
        elif args.approve:
            said = approve(home, str(args.approve))
        elif args.record_actual:
            serial, source = args.record_actual
            said = record_actual(home, str(serial), str(source))
        elif args.check or args.save:
            draft = read_draft(str(args.save or args.check))
            said = save(home, skill, draft, str(getattr(args, "project", "") or "")) if args.save else check(home, skill, draft)
        else:
            said = brief(home)
    except ScriptError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：逐字稿出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
