"""发布文案：给一条成片写小红书与抖音两版发布文案——标题/首句、正文、标签、置顶评论候选，和唯一一条与成片一致的 CTA。

写文案本身是 agent 照 SKILL.md 与 references/ 里的规则做的。这个脚本管确定性的那几步：

- 不带参数：把大脑里跟这条成片有关的定位、标签纪律、专名表、禁用词、内容记录与关联逐字稿摆给 agent。
- ``--check 文案文件``：只核对不保存——查违禁词、写错的专名、标签（数量、格式、账号的标签纪律）、
  CTA 唯一性、各平台的字数上限，并说清它会是哪一份文案页的第几版。
- ``--save 文案文件``：核对之后生成「文案页」交付物（两版分块、每块都能一键复制），
  更新内容记录的「文案」（合并、不倒退），在工作日志留一条。

会员的文案保存在他自己的电脑上；标签是否真的跟内容相关，由 agent 照定位判断。
只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from html import escape
from pathlib import Path

from . import brain, deliverable, shipin, theme, xiangmu, zhuizigao
from .links import show
from .text import flatten
from .usage import entry_command

# 这个 skill 的名字；交付物按它分目录。
SKILL = "mmb-fabuwenan"

# 交付物清单里的「类型」：工作台按它把这一页分到「文案页」菜单。
KIND = "文案页"

# 违禁词提示表：skill 目录里的 banned-words.md（通用的风险说法；会员自己的禁用词在账号档案里）。
WORDS_FILE = "banned-words.md"

# 文案页的目录名：<编号>-v<版本>。
PAGE_NAME = re.compile(r"^(\d+)-v(\d+)$")

# 文案文件里各项的长度上限：超出的是 agent 写顺手了，截短，不算错。
TITLE_LIMIT = 80
CTA_LIMIT = 120
SPOT_LIMIT = 200
BODY_LIMIT = 4000
TAG_LIMIT = 40
PINNED_LIMIT = 300

# 一份文案文件最多几个置顶评论候选。
PINNED_MAX = 5

# 标签本身的形状：一个标签最多这么长，里面不能有空白和这些分隔符。
TAG_WORD_MAX = 20
TAG_BAD = re.compile(r"[\s#/\\，。、,.;；:：!！?？|｜]")

# 标签纪律里三行清单的开头说法。
TAG_MUST = ("必须带", "必带")
TAG_FORBID = ("禁止", "禁用")
TAG_COMMON = ("常用",)

# 一句话到哪儿算完：CTA 唯一性与「别的号召」都按句子看。
SENTENCE_END = re.compile(r"[。！？!?；;\n]+")

# 像「再号召一次」的说法：正文、首句、置顶评论里再出现这些，就跟唯一 CTA 抢话。
CTA_VERBS = (
    "关注我", "点个关注", "点赞", "收藏", "评论区", "评论区见", "评论", "私信", "私我", "回复",
    "转发", "主页", "链接", "扫码", "加微", "扣 1", "扣1", "留言", "订阅", "进群", "领取",
)

# 关联逐字稿摆给 agent 看的长度。
SCRIPT_LIMIT = 700

# 内容记录里最多摆这么多条（大脑里的内容记录多了，只看最近的）。
RECORDS_MAX = 12

# 工作日志里的「谁」：发布文案做完一趟，日志写「发布文案：……」。
LOG_ACTOR = "发布文案"


class CopyError(Exception):
    """这一趟发布文案做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 平台：各平台的标题、正文、标签与首句的口径 ----
#
# 数字来自 social-account-doctor 的平台手册（2026-04 的行业经验值，不是平台官方公布），
# 复核口径见本 skill 的 references/。


@dataclass(frozen=True)
class Platform:
    """一个内容平台的发布文案口径。"""

    name: str
    title_max: int
    body_max: int
    opening_max: int
    opening_advice: int
    tags_min: int
    tags_max: int
    tag_rule: str

    @property
    def title_note(self) -> str:
        return f"标题 {self.title_max} 字以内"

    @property
    def tag_range(self) -> str:
        return f"{self.tags_min}–{self.tags_max} 个"


PLATFORMS: tuple[Platform, ...] = (
    Platform(
        "小红书",
        title_max=20,
        body_max=1000,
        opening_max=60,
        opening_advice=30,
        tags_min=3,
        tags_max=8,
        tag_rule="1 个大词 + 2 个垂直词 + 1 个人群词 + 1 个时效词，5 个左右",
    ),
    Platform(
        "抖音",
        title_max=55,
        body_max=500,
        opening_max=60,
        opening_advice=30,
        tags_min=2,
        tags_max=6,
        tag_rule="2–6 个，跟内容真实相关，不堆同义词",
    ),
)

BY_NAME: dict[str, Platform] = {platform.name: platform for platform in PLATFORMS}


# ---- 小工具 ----


def clipped(text: str, limit: int) -> str:
    """一个字段压成一行、截短。"""
    return flatten(text, limit)


# ---- 文案文件：agent 交来的两版文案 ----


@dataclass(frozen=True)
class Version:
    """一个平台的一版文案。"""

    platform: Platform
    title: str
    opening: str
    body: str
    tags: tuple[str, ...]
    pinned: tuple[str, ...]
    unknown: tuple[str, ...] = ()

    @property
    def full(self) -> str:
        """复制全文时的样子：标题、正文、标签，按发布的阅读顺序连起来。首句是正文的第一句，正文里已经带着它。"""
        tags = " ".join(f"#{tag}" for tag in self.tags)
        return f"{self.title}\n\n{self.body}\n\n{tags}"


@dataclass(frozen=True)
class Copy:
    """agent 交来的一整份发布文案：这条片的名字、唯一 CTA、两版文案。"""

    title: str
    cta: str
    versions: tuple[Version, ...]
    record: str = ""
    note: str = ""
    project: str = ""
    unknown: tuple[str, ...] = ()


# 文案文件里认识的项；别的项多半是写错了名字，说一声、不采用。
KNOWN_KEYS = frozenset({"标题", "CTA", "内容记录", "平台版本", "备注", "项目"})
KNOWN_VERSION_KEYS = frozenset({"平台", "标题", "首句", "正文", "标签", "置顶评论候选"})


def _text(data: Mapping[str, object], key: str, limit: int, where: str) -> str:
    """一项文字：压成一行、截短；没写就是空字符串。"""
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise CopyError(f"{where}里的「{key}」应该是一段文字。")
    return clipped(value, limit)


def _lines(data: Mapping[str, object], key: str, limit: int, most: int, where: str) -> tuple[str, ...]:
    """一项字符串数组：每项压成一行、去重，最多留 most 项。"""
    value = data.get(key)
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CopyError(f"{where}里的「{key}」应该是一个字符串数组，例如 [\"第一条\", \"第二条\"]。")
    items: list[str] = []
    for item in value:
        flat = clipped(item, limit)
        if flat and flat not in items:
            items.append(flat)
    return tuple(items[:most])


def clean_tag(tag: str) -> str:
    """标签统一成不带井号、不带两边空白的写法；别的原样留着，交给核对去提示。"""
    return tag.strip().lstrip("#").strip()


def _tags(data: Mapping[str, object], where: str) -> tuple[str, ...]:
    """一项标签数组：每个标签去掉开头的井号；空标签不算。"""
    value = data.get("标签")
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise CopyError(f"{where}里的「标签」应该是一个字符串数组，例如 [\"#AI\", \"#个人IP\"]。")
    tags: list[str] = []
    for item in value:
        tag = clean_tag(item)
        if tag and tag not in tags:
            tags.append(tag)
    return tuple(tags)


def parse_version(item: object, where: str) -> Version:
    """读一版文案：平台、标题、首句、正文、标签、置顶评论候选缺一不可。"""
    if not isinstance(item, dict):
        raise CopyError(f"{where}应该是一个对象（{{……}}），带「平台」「标题」「首句」「正文」「标签」「置顶评论候选」。")
    raw = item.get("平台")
    if not isinstance(raw, str) or raw.strip() not in BY_NAME:
        raise CopyError(f"{where}里的「平台」只能是「小红书」或「抖音」，现在写的是：{raw!r}。")
    platform = BY_NAME[raw.strip()]
    spot = f"{where}（{platform.name}）"
    title = _text(item, "标题", TITLE_LIMIT, spot)
    if not title:
        raise CopyError(f"{spot}缺了「标题」：写这一版发布的标题（{platform.title_note}）。")
    opening = _text(item, "首句", SPOT_LIMIT, spot)
    if not opening:
        raise CopyError(f"{spot}缺了「首句」：写正文之前的第一句钩子。")
    raw_body = item.get("正文")
    if not isinstance(raw_body, str) or not raw_body.strip():
        raise CopyError(f"{spot}缺了「正文」：这一版要发出去的文字，一段一段写在这里。")
    body = raw_body.replace("\r\n", "\n").replace("\r", "\n").strip()
    tags = _tags(item, spot)
    if not tags:
        raise CopyError(f"{spot}缺了「标签」：至少给一个跟内容真实相关的标签。")
    pinned = _lines(item, "置顶评论候选", PINNED_LIMIT, PINNED_MAX, spot)
    if not pinned:
        raise CopyError(f"{spot}缺了「置顶评论候选」：至少给一条可以置顶的评论。")
    unknown = tuple(sorted(str(key) for key in item if key not in KNOWN_VERSION_KEYS))
    return Version(platform, title, opening, body, tags, pinned, unknown)


def parse_copy(data: object, where: str) -> Copy:
    """把文案文件读成一整份发布文案；哪里不对就说清是哪一项、该怎么写。"""
    if not isinstance(data, dict):
        raise CopyError(f"{where}的内容应该是一个 JSON 对象（{{……}}），格式见 SKILL.md。")
    title = _text(data, "标题", TITLE_LIMIT, where)
    if not title:
        raise CopyError(f"{where}缺了「标题」：用一句话写清这是哪条成片的文案。")
    cta = _text(data, "CTA", CTA_LIMIT, where)
    if not cta:
        raise CopyError(f"{where}缺了「CTA」：写唯一那条与成片一致的号召（小红书画像、抖音两版都用它）。")
    raw = data.get("平台版本")
    if not isinstance(raw, list):
        raise CopyError(f"{where}缺了「平台版本」：小红书、抖音各写一版，写成数组。")
    versions = tuple(parse_version(item, f"{where}「平台版本」第 {number} 项") for number, item in enumerate(raw, start=1))
    names = [version.platform.name for version in versions]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    if duplicates:
        raise CopyError(f"{where}的「平台版本」里「{'、'.join(duplicates)}」出现了不止一次：每个平台只写一版。")
    missing = [platform.name for platform in PLATFORMS if platform.name not in names]
    if missing:
        raise CopyError(f"{where}的「平台版本」缺了「{'、'.join(missing)}」：小红书与抖音两版都要有。")
    record = _record(data.get("内容记录"), where)
    return Copy(
        title=title,
        cta=cta,
        versions=versions,
        record=record,
        note=_text(data, "备注", SPOT_LIMIT, where),
        project=_text(data, "项目", SPOT_LIMIT, where),
        unknown=tuple(sorted(str(key) for key in data if key not in KNOWN_KEYS)),
    )


def _record(value: object, where: str) -> str:
    """文案文件里可选的内容记录编号：写成 "001"、"1" 或数字 1 都认，统一成三位；没写就是空字符串。"""
    if value is None:
        return ""
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise CopyError(f"{where}里的「内容记录」应该是编号，例如 001（大脑里这条内容记录的编号）；没有就省略。")
    serial = str(value).strip()
    if not serial:
        return ""
    if not serial.isdigit():
        raise CopyError(f"{where}里的「内容记录」应该是数字，例如 001（大脑里这条内容记录的编号）。")
    return f"{int(serial):03d}"


def read_copy(given: str) -> Copy:
    """读 agent 交来的文案文件（UTF-8 的 JSON；开头带不带 BOM 都认——Windows 上的记事本存出来常带）。"""
    try:
        text = Path(given).expanduser().read_text(encoding="utf-8-sig")
    except FileNotFoundError as error:
        raise CopyError(f"找不到文案文件 {given}。先照 SKILL.md 把两版文案写成一个 JSON 文件。") from error
    except UnicodeDecodeError as error:
        raise CopyError(f"文案文件 {given} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再运行一次。") from error
    except OSError as error:
        raise CopyError(f"文案文件 {given} 读不出来（{error.strerror or error}）。") from error
    try:
        data = json.loads(text)
    except ValueError as error:
        raise CopyError(f"文案文件 {given} 不是合法的 JSON（{error}）。多半是少了逗号、引号没用英文的，或者多了一项逗号。") from error
    return parse_copy(data, f"文案文件 {given} ")


# ---- 标签纪律：账号档案里的「## 标签纪律」一节 ----


@dataclass(frozen=True)
class TagDiscipline:
    """账号的标签纪律：必须带的、禁止的、常用的。一行一条清单，跟专名表、禁用词一个做法。"""

    must: tuple[str, ...] = ()
    forbid: tuple[str, ...] = ()
    common: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not (self.must or self.forbid or self.common)


def split_words(text: str) -> tuple[str, ...]:
    """把清单右半边按顿号、逗号、空格分开，标签去掉井号。"""
    words: list[str] = []
    for piece in re.split(r"[、,，\s]+", text):
        word = clean_tag(piece)
        if word and word not in words:
            words.append(word)
    return tuple(words)


def parse_discipline(lines: Sequence[str]) -> TagDiscipline:
    """把「## 标签纪律」下的几行读成必须带、禁止、常用三组；不认识的、没冒号的行不算。"""
    must: list[str] = []
    forbid: list[str] = []
    common: list[str] = []
    for line in lines:
        head, tail = zhuizigao.cut(line)
        key = head.strip()
        words = split_words(tail)
        if key.startswith(TAG_MUST):
            must += [word for word in words if word not in must]
        elif key.startswith(TAG_FORBID):
            forbid += [word for word in words if word not in forbid]
        elif key.startswith(TAG_COMMON):
            common += [word for word in words if word not in common]
    return TagDiscipline(tuple(must), tuple(forbid), tuple(common))


def tag_discipline(root: Path) -> TagDiscipline:
    """读账号档案的「## 标签纪律」：必须带、禁止、常用三行清单；没写就是空的。

    一行的写法是「- 必须带：AI、个人IP」「- 禁止：减肥」——全角、半角的冒号都认，没有冒号就当不算。
    """
    account = root / brain.ACCOUNT_PAGE
    return parse_discipline(zhuizigao.bullets(account, "## 标签纪律"))


# ---- 核对：违禁词、专名、标签、CTA、字数 ----
#
# 这些是提示，不是平台审核结论：命中不等于违规，没命中也不等于安全。标签是否真的跟内容相关、
# CTA 是否跟成片一致，是 agent 照参考资料判断的。


@dataclass(frozen=True)
class Reviewed:
    """核对一版发布文案的结果：它会存成哪一份的第几版、查出了哪些提示、按什么口径核对。"""

    number: str
    version: int
    record: str
    discipline: TagDiscipline
    risks: tuple[zhuizigao.Hint, ...]
    names: tuple[zhuizigao.Hint, ...]
    tags: tuple[zhuizigao.Hint, ...]
    lengths: tuple[zhuizigao.Hint, ...]
    cta: tuple[zhuizigao.Hint, ...]
    nits: tuple[zhuizigao.Hint, ...]

    @property
    def hints(self) -> tuple[zhuizigao.Hint, ...]:
        return (*self.risks, *self.names, *self.tags, *self.lengths, *self.cta, *self.nits)


def judged(copy: Copy) -> list[zhuizigao.Section]:
    """要查违禁词与专名的每一段文字，标好它在哪（标题、首句、正文、标签、置顶评论、CTA）。"""
    spots: list[zhuizigao.Section] = [zhuizigao.Section("", copy.cta, "CTA")]
    for version in copy.versions:
        name = version.platform.name
        spots += [
            zhuizigao.Section("", version.title, f"{name}的标题"),
            zhuizigao.Section("", version.opening, f"{name}的首句"),
            zhuizigao.Section("", version.body, f"{name}的正文"),
        ]
        spots += [zhuizigao.Section("", tag, f"{name}标签第 {number} 个") for number, tag in enumerate(version.tags, start=1)]
        spots += [
            zhuizigao.Section("", pinned, f"{name}的置顶评论第 {number} 个") for number, pinned in enumerate(version.pinned, start=1)
        ]
    return spots


def risk_hints(copy: Copy, risks: Sequence[zhuizigao.Risk]) -> tuple[zhuizigao.Hint, ...]:
    """违禁词：每个词出现几次、第一次出现在哪。会员自己禁的先报，长词先报。"""
    return tuple(zhuizigao.risk_hints(judged(copy), risks))


def name_hints(copy: Copy, names: Sequence[zhuizigao.Name]) -> tuple[zhuizigao.Hint, ...]:
    """专名：账号档案的专名表里列了常见错写的，文案里写错了就指出来。"""
    return tuple(zhuizigao.name_hints(judged(copy), names))


def tag_hints(version: Version, discipline: TagDiscipline) -> list[zhuizigao.Hint]:
    """一版文案的标签：数量、格式、账号标签纪律里的必须带与禁止。是否真实相关由 agent 判断。"""
    platform = version.platform
    where = f"{platform.name}的标签"
    found: list[zhuizigao.Hint] = []
    count = len(version.tags)
    if count < platform.tags_min:
        found.append(
            zhuizigao.Hint(
                f"{platform.name}标签太少：",
                f"{count} 个",
                f"（{where}）",
                f"这个平台一般 {platform.tag_range}（{platform.tag_rule}）；至少补到 {platform.tags_min} 个，且每个都跟内容真实相关",
            )
        )
    elif count > platform.tags_max:
        found.append(
            zhuizigao.Hint(
                f"{platform.name}标签太多：",
                f"{count} 个",
                f"（{where}）",
                f"这个平台一般 {platform.tag_range}（{platform.tag_rule}）；多了会像堆砌，删到 {platform.tags_max} 个以内",
            )
        )
    for tag in version.tags:
        if TAG_BAD.search(tag):
            found.append(
                zhuizigao.Hint(
                    f"{platform.name}标签格式不对：",
                    f"「{tag}」",
                    f"（{where}）",
                    "标签里不要空格、井号或标点；一个标签是一串连着的字，例如「个人IP」",
                )
            )
        if len(tag) > TAG_WORD_MAX:
            found.append(
                zhuizigao.Hint(
                    f"{platform.name}标签太长：",
                    f"「{tag}」",
                    f"（{where}）",
                    f"一个标签 {TAG_WORD_MAX} 字以内；太长的不像标签，像是把一句话塞了进来",
                )
            )
    for word in discipline.must:
        if not any(word in tag for tag in version.tags):
            found.append(
                zhuizigao.Hint(
                    f"{platform.name}少了必须带的标签：",
                    f"「{word}」",
                    f"（{where}）",
                    "账号档案的「## 标签纪律」写着这个标签必须带，补上它（或者问会员这条是不是例外）",
                )
            )
    for word in discipline.forbid:
        hit = next((tag for tag in version.tags if word in tag), "")
        if hit:
            found.append(
                zhuizigao.Hint(
                    f"{platform.name}用了禁止的标签：",
                    f"「{hit}」",
                    f"（{where}；账号档案的标签纪律禁止「{word}」）",
                    "换一个跟内容真实相关的标签；禁止的一般是蹭无关流量或平台不放的词",
                )
            )
    return found


def length_hints(version: Version) -> list[zhuizigao.Hint]:
    """一版文案的字数：标题、正文、首句超出了这个平台的常见上限就提醒。"""
    platform = version.platform
    name = platform.name
    found: list[zhuizigao.Hint] = []
    title_len = len(version.title.strip())
    if title_len > platform.title_max:
        found.append(
            zhuizigao.Hint(
                f"{name}标题太长：",
                f"{title_len} 字",
                "（标题）",
                f"这个平台标题一般 {platform.title_max} 字以内，超出会被截断；压短到一眼能读完",
            )
        )
    body_len = len(version.body.strip())
    if body_len > platform.body_max:
        found.append(
            zhuizigao.Hint(
                f"{name}正文太长：",
                f"{body_len} 字",
                "（正文）",
                f"这个平台正文一般 {platform.body_max} 字以内；删掉重复的铺垫，只留钩子、干货和 CTA",
            )
        )
    opening_len = len(version.opening.strip())
    if opening_len > platform.opening_max:
        found.append(
            zhuizigao.Hint(
                f"{name}首句太长：",
                f"{opening_len} 字",
                "（首句）",
                f"首句最好 {platform.opening_advice} 字内出钩子（硬上限 {platform.opening_max} 字）；先说结果或痛处",
            )
        )
    return found


def cta_hints(copy: Copy) -> tuple[zhuizigao.Hint, ...]:
    """CTA 唯一性：一份文案只保留一条 CTA，两版一致，正文里要出现它，别再冒出第二个号召。"""
    found: list[zhuizigao.Hint] = []
    cta = copy.cta.strip()
    sentences = [part.strip() for part in SENTENCE_END.split(cta) if part.strip()]
    if len(sentences) > 1:
        found.append(
            zhuizigao.Hint("CTA 不止一句：", f"「{flatten(cta, 40)}」", "", "唯一 CTA 只留一句最想让人做的事；两句会互相分走注意力")
        )
    for version in copy.versions:
        name = version.platform.name
        text = f"{version.opening}\n{version.body}"
        if zhuizigao.spans(version.body, cta) == []:
            found.append(
                zhuizigao.Hint(
                    f"{name}正文里没有这条 CTA：",
                    f"「{flatten(cta, 40)}」",
                    f"（{name}的正文）",
                    "两版要落在同一条与成片一致的 CTA 上；把它写进正文（一般放在最后一句）",
                )
            )
        for sentence in SENTENCE_END.split(text):
            here = sentence.strip()
            if not here or cta in here or here in cta:
                continue
            verb = next((word for word in CTA_VERBS if word in here), "")
            if verb:
                found.append(
                    zhuizigao.Hint(
                        f"{name}还有别的号召：",
                        f"「{flatten(here, 40)}」",
                        f"（{name}）",
                        f"里面藏着「{verb}」这样的第二个 CTA；只保留跟成片一致的那一条，这里改成陈述或删掉",
                    )
                )
        for number, pinned in enumerate(version.pinned, start=1):
            for sentence in SENTENCE_END.split(pinned):
                here = sentence.strip()
                if not here or cta in here or here in cta:
                    continue
                verb = next((word for word in CTA_VERBS if word in here), "")
                if verb:
                    found.append(
                        zhuizigao.Hint(
                            f"{name}的置顶评论也有号召：",
                            f"「{flatten(here, 40)}」",
                            f"（{name}的置顶评论第 {number} 条）",
                            f"置顶评论是补充说明用的，出现「{verb}」会跟唯一 CTA 抢话；改成补充信息或追问观众",
                        )
                    )
    return tuple(found)


def nit_hints(copy: Copy, record: str) -> tuple[zhuizigao.Hint, ...]:
    """文案文件本身的小毛病：写错名字的项、没有内容记录可关联、没写备注之类。"""
    found: list[zhuizigao.Hint] = []
    for key in copy.unknown:
        found.append(zhuizigao.Hint("文案文件里有不认识的项：", f"「{key}」", "", "没有用上，多半是把项的名字写错了（认识的项见 SKILL.md）"))
    for version in copy.versions:
        for key in version.unknown:
            found.append(
                zhuizigao.Hint(
                    f"{version.platform.name}有不认识的项：",
                    f"「{key}」",
                    "",
                    "没有用上，多半是把项的名字写错了（认识的项见 SKILL.md）",
                )
            )
        if zhuizigao.spans(version.body, version.opening) == []:
            found.append(
                zhuizigao.Hint(
                    f"{version.platform.name}的首句不在正文里：",
                    f"「{flatten(version.opening, 30)}」",
                    "（首句与正文对不上）",
                    "首句是正文的第一句，正文里要原样带着它；把正文开头改成这一句，别让页面上的首句和正文是两句话",
                )
            )
    if not record:
        found.append(
            zhuizigao.Hint(
                "内容记录：",
                "这次没有关联",
                "",
                "大脑里没有对得上的内容记录（brain/shipin/）；要关联就带上 --记录 编号，或者在文案文件里写「内容记录」",
            )
        )
    return tuple(found)


# ---- 编号与版本：同一份东西的每一版一个目录 ----


def existing(home: Path) -> dict[str, list[int]]:
    """已经有的文案页：编号 → 各版本号。不是 <编号>-v<版本> 的目录不算。"""
    root = deliverable.folder(home) / SKILL
    found: dict[str, list[int]] = {}
    if root.is_dir():
        for child in sorted(root.iterdir()):
            matched = PAGE_NAME.match(child.name)
            if matched:
                found.setdefault(matched.group(1), []).append(int(matched.group(2)))
    return found


def numbers_for_title(home: Path, title: str) -> set[str]:
    """已经出过的、标题相同的文案页编号：没有内容记录时，靠它把同一条片的各版归到一起。"""
    root = deliverable.folder(home) / SKILL
    found: set[str] = set()
    if not root.is_dir():
        return found
    for child in sorted(root.iterdir()):
        matched = PAGE_NAME.match(child.name)
        if not matched:
            continue
        try:
            data = json.loads((child / deliverable.MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and data.get("标题") == title:
            found.add(matched.group(1))
    return found


def plan_for(home: Path, record: str, title: str) -> tuple[str, int]:
    """这一版文案页会是哪一份的第几版：有内容记录编号就用它；没有就看标题相同的旧版，
    只有一份就接着它的编号往上加；一份都没有才新起一份。旧的一版一个字节不动。"""
    found = existing(home)
    if record:
        return record, max(found.get(record, []), default=0) + 1
    same = numbers_for_title(home, title)
    if len(same) == 1:
        number = same.pop()
        return number, max(found.get(number, []), default=0) + 1
    fresh = f"{max((int(key) for key in found), default=0) + 1:03d}"
    return fresh, 1


# ---- 内容记录：这次关联哪一条 ----


def find_record(home: Path, title: str) -> str:
    """按标题找内容记录：唯一对上才算，对上好几条或一条都没有就当没有（宁可说没找到，不替会员猜）。"""
    root = shipin.folder(home)
    if not root.is_dir():
        return ""
    hits = [
        page.stem
        for page in sorted(root.glob("*.md"))
        if page.stem.isdigit() and (brain.read_field(page, "标题") or "").strip() == title.strip()
    ]
    return hits[0] if len(hits) == 1 else ""


def resolve_record(home: Path, asked: str, copy: Copy) -> str:
    """这次该关联哪条内容记录：agent 指定了（命令行 --记录 或文案文件里的「内容记录」）就认它的
    （不存在就报错），没指定就按标题找。"""
    serial = asked or copy.record
    if serial:
        if not shipin.page_path(home, serial).is_file():
            raise CopyError(
                f"没有编号 {serial} 的内容记录（{show(shipin.page_path(home, serial))}）。内容记录是剪口播出审查页时建的，编号就是它的文件名。"
            )
        return serial
    return find_record(home, copy.title)


# ---- 核对整份文案 ----


def review(home: Path, skill: Path, copy: Copy, asked_record: str) -> Reviewed:
    """把一整份发布文案从头到尾核对一遍。只读，不写任何东西。"""
    root = brain.folder(home)
    record = resolve_record(home, asked_record, copy)
    number, version = plan_for(home, record, copy.title)
    names, banned = zhuizigao.account_tables(root)
    try:
        risks = zhuizigao.load_risks(skill)
    except zhuizigao.ScriptError as error:
        raise CopyError(str(error)) from error
    discipline = tag_discipline(root)
    return Reviewed(
        number=number,
        version=version,
        record=record,
        discipline=discipline,
        risks=risk_hints(copy, [*banned, *risks]),
        names=name_hints(copy, names),
        tags=tuple(hint for each in copy.versions for hint in tag_hints(each, discipline)),
        lengths=tuple(hint for each in copy.versions for hint in length_hints(each)),
        cta=cta_hints(copy),
        nits=nit_hints(copy, record),
    )


def report(copy: Copy, reviewed: Reviewed) -> list[str]:
    """说给 agent 听的核对结果：每版的口径、各类提示，和脚本查不了的那一句。"""
    lines = [f"发布文案：《{copy.title}》，保存出来会是 {reviewed.number} 的第 {reviewed.version} 版。"]
    for version in copy.versions:
        platform = version.platform
        lines.append(
            f"  {platform.name}：标题 {len(version.title.strip())} 字（上限 {platform.title_max}）、正文 {len(version.body.strip())} 字"
            f"（上限 {platform.body_max}）、首句 {len(version.opening.strip())} 字、标签 {len(version.tags)} 个（{platform.tag_range}）。"
        )
    lines.append(f"  唯一 CTA：{copy.cta}")
    lines.append("")
    blocks: list[str] = []
    if reviewed.risks:
        blocks.append("违禁词提示（逐条看：命中不等于违规，没命中也不等于安全；它不是平台审核结论）：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.risks))
    if reviewed.names:
        blocks.append("专名提示：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.names))
    if reviewed.tags:
        blocks.append("标签提示（是否真实相关由你照定位判断）：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.tags))
    if reviewed.lengths:
        blocks.append("字数提示：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.lengths))
    if reviewed.cta:
        blocks.append("CTA 提示：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.cta))
    if reviewed.nits:
        blocks.append("文案文件里的提示：\n" + "\n".join(f"  - {hint.line()}" for hint in reviewed.nits))
    if not blocks:
        blocks.append("没有查到违禁词、写错的专名、标签、字数或 CTA 上的问题——这不等于文案就没问题。")
    lines += blocks
    lines.append(
        "脚本查不了的，要你照参考资料判断：标签是否真实相关、不蹭无关流量词；CTA 是否与成片一致；"
        "标题钩子、正文骨架、置顶评论是否自然——见 references/copy-rules.md 与两个平台手册。"
        "提示不是平台审核结论；文案好不好，最后还得你站在读者那一侧读一遍。"
    )
    return lines


def check(home: Path, skill: Path, copy: Copy, asked_record: str) -> str:
    """只核对不保存。"""
    reviewed = review(home, skill, copy, asked_record)
    return "\n".join(["MMB 发布文案：只核对、没保存。", *report(copy, reviewed), "", "下一步：改好了运行本脚本 --save <文案文件>。"])


# ---- 给工作台看的文案页：一页自包含的 HTML，两版分块、每块都能一键复制 ----

STYLE = """
body{background-color:var(--paper);color:var(--ink);font:16px/1.85 var(--body)}
.sheet{max-width:880px;margin:30px auto 64px;padding:42px 48px 36px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
.sheet::before{content:"";position:absolute;left:48px;right:48px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.eyebrow{margin:0 0 8px;font-family:var(--mono);font-size:11px;letter-spacing:.12em;color:var(--moss)}
h1{margin:0 0 6px;font-size:clamp(30px,4vw,40px);line-height:1.18}
h2{margin:12px 0 12px;padding-top:22px;border-top:1.5px dashed var(--line-strong);font-size:24px;line-height:1.25}
.sub{margin:8px 0 0;color:var(--muted)}
.note-line{margin:4px 0 0;color:var(--muted)}
.cta-banner{margin:18px 0 0;padding:13px 16px;background:rgba(232,176,46,.18);border:1.5px solid rgba(232,176,46,.55);border-left:5px solid var(--gold);border-radius:0 14px 14px 0;font-size:15px}
.cta-banner b{font-weight:700}
.platform{margin:22px 0 0}
.field{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:flex-start;margin:0 0 14px;padding:13px 15px;background:var(--paper);border:1.5px solid var(--line-strong);border-radius:14px;box-shadow:var(--shadow-hard)}
.field .label{flex-basis:100%;font-family:var(--mono);font-size:11px;letter-spacing:.08em;color:var(--muted)}
.field .value{flex:1 1 420px;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:16px}
.field .value p{margin:0 0 10px}
.field .value p:last-child{margin-bottom:0}
button{font:inherit;font-size:13.5px;line-height:1.5;padding:5px 13px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink);cursor:pointer;white-space:nowrap;box-shadow:1.5px 1.5px 0 rgba(23,34,15,.14);transition:transform .14s ease,box-shadow .14s ease,background .14s ease}
button:hover{border-color:var(--ink);background:var(--faint);transform:translate(-1px,-1px);box-shadow:3px 3px 0 rgba(23,34,15,.16)}
button:disabled{cursor:default;opacity:.55;transform:none;box-shadow:none}
.actions{margin:10px 0 0}
.tags{margin:0 0 10px}
.tag{display:inline-block;margin:0 8px 8px 0;padding:2px 11px;border-radius:999px;background:rgba(78,106,28,.10);border:1px solid rgba(78,106,28,.3);color:var(--moss-deep);font-family:var(--mono);font-size:12.5px}
ol.pinned{margin:0 0 14px;padding:0;list-style:none}
ol.pinned li{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:flex-start;padding:10px 0;border-bottom:1px dashed var(--line-strong)}
ol.pinned li:last-child{border-bottom:0}
ol.pinned .value{flex:1 1 420px;min-width:0;white-space:pre-wrap;overflow-wrap:anywhere}
.hints li{margin:0 0 10px;padding-left:1em;text-indent:-1em}
.foot{margin:30px 0 0;padding-top:14px;border-top:1.5px dashed var(--line-strong);font-size:13px;color:var(--muted)}
.none{color:var(--muted)}
.meta{font-size:13px;color:var(--muted)}
@media (max-width:640px){.sheet{margin:0;padding:24px 18px;border:0;border-radius:0;box-shadow:none}.sheet::before{display:none}h1{font-size:27px}h2{font-size:21px}}
"""

SCRIPT = """(function () {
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
    var button = target.closest("button[data-copy]");
    if (!button) { return; }
    var inline = button.getAttribute("data-copy-text");
    var node = document.getElementById(button.getAttribute("data-copy"));
    copy(inline !== null ? inline : (node ? node.innerText : ""), button);
  });
})();
"""


def copy_button(target: str, label: str) -> str:
    return f'<button type="button" data-copy="{escape(target, quote=True)}">{escape(label)}</button>'


def copy_text_button(text: str, label: str) -> str:
    """直接带着要复制的文字（全文、连起来的标签）：不用在页面上先摆一个隐藏的元素。"""
    return f'<button type="button" data-copy="text" data-copy-text="{escape(text, quote=True)}">{escape(label)}</button>'


def multiline(value: str) -> str:
    """一段文字放进页面：转义，换行变成 <br>。"""
    return escape(value, quote=True).replace("\n", "<br>")


def field(label: str, node_id: str, value: str, button: str, paragraphs: bool = False) -> str:
    """一块带复制按钮的文字：标题、正文、CTA 都照这个摆。"""
    body = zhuizigao.paragraphs(value) if paragraphs else multiline(value)
    return (
        f'<div class="field"><span class="label">{escape(label)}</span>'
        f'<div class="value" id="{escape(node_id, quote=True)}">{body}</div>{copy_button(node_id, button)}</div>'
    )


def tags_markup(version: Version, node_id: str) -> str:
    tags = " ".join(f'<span class="tag">#{escape(tag)}</span>' for tag in version.tags)
    plain = " ".join(f"#{tag}" for tag in version.tags)
    return (
        f'<p class="tags" id="{escape(node_id, quote=True)}">{tags}</p>'
        f'<p class="actions">{copy_text_button(plain, "复制标签")}</p>'
    )


def render(copy: Copy, reviewed: Reviewed) -> str:
    """把一整份发布文案渲染成一页自包含的 HTML：样式和脚本都写在文件里，不引用任何外部的东西。

    会员和 agent 写的每一个字都过 escape：文案里夹着网页代码也不会被执行。
    """
    today = brain.today()

    def e(value: str) -> str:
        return escape(value, quote=True)

    out = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<title>发布文案：{e(copy.title)}（第 {reviewed.version} 版）</title>",
        f"<style>{theme.css(True)}{STYLE}</style>",
        "</head>",
        "<body>",
        '<header class="dlv-bar">'
        f'<div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">'
        "<b>Make Money Buddy</b><em>文案</em></div>"
        '<div class="spacer"></div>'
        f'<span class="meta">第 {reviewed.version} 版 · {today}</span>'
        "</header>",
        '<main class="sheet">',
        "<header>",
        f'<p class="eyebrow">发布文案 · 第 {reviewed.version} 版 · {today}</p>',
        f"<h1>{e(copy.title)}</h1>",
        '<p class="sub">一条成片，两版文案：小红书、抖音。标题、首句、正文、标签、置顶评论候选都在下面，每一块都能单独复制。</p>',
        f'<p class="cta-banner">唯一行动号召：<b>{e(copy.cta)}</b>（两版共用，要与成片里说的一致）</p>',
    ]
    if copy.note:
        out.append(f'<p class="note-line">备注：{e(copy.note)}</p>')
    out.append("</header>")
    for number, version in enumerate(copy.versions, start=1):
        platform = version.platform
        base = f"{platform.name}-{number}"
        out += [
            '<section class="platform">',
            f"<h2>{e(platform.name)}</h2>",
            f'<p class="meta">{e(platform.title_note)}；正文 {platform.body_max} 字以内；标签 {platform.tag_rule}（{platform.tag_range}）。</p>',
            field("标题", f"{base}-title", version.title, "复制标题"),
            field("首句（正文的第一句钩子）", f"{base}-opening", version.opening, "复制首句"),
            field("正文", f"{base}-body", version.body, "复制正文", paragraphs=True),
            tags_markup(version, f"{base}-tags"),
            "<ol class=\"pinned\">",
        ]
        for pinned_number, pinned in enumerate(version.pinned, start=1):
            node_id = f"{base}-pinned-{pinned_number}"
            out.append(
                f'<li><span class="meta">置顶评论 {pinned_number}</span>'
                f'<div class="value" id="{e(node_id)}">{multiline(pinned)}</div>'
                f'{copy_button(node_id, "复制")}</li>'
            )
        out.append("</ol>")
        out.append(field("行动号召（两版共用，要与成片一致）", f"{base}-cta", copy.cta, "复制行动号召"))
        out.append(f'<p class="actions">{copy_text_button(version.full, "复制全文")}</p>')
        out.append("</section>")

    out += ['<section>', "<h2>核对提示</h2>"]
    hints = reviewed.hints
    if hints:
        out.append('<ul class="hints">')
        out += [f"<li>{escape(hint.line().replace('CTA', '行动号召').replace('页面', '这里'))}</li>" for hint in hints]
        out.append("</ul>")
    else:
        out.append('<p class="none">脚本没查到违禁词、写错的专名、标签、字数或行动号召上的问题——这不等于文案没问题。</p>')
    out.append(
        '<p class="meta">这里只是提示，不是平台审核结论。标签是否真实相关、行动号召是否与成片一致，由 AI 照参考资料判断。</p>'
    )
    out.append("</section>")
    record_line = "内容记录已经同步（阶段没动）。" if reviewed.record else "这次没有关联内容记录。"
    out += [
        '<footer class="foot">',
        "这一版已经存在你的电脑上。",
        escape(record_line),
        "想改就回到对话里说，改出来是下一版，这一版不变。各版都在工作台左边菜单里（同一个编号下，新的在前）。",
        "</footer>",
        "</main>",
        f"<script>{SCRIPT}</script>",
        "</body>",
        "</html>",
    ]
    return "\n".join(out) + "\n"


# ---- 保存：交付物、内容记录、工作日志 ----


def merge_copy(old: str | None, new: str) -> str:
    """内容记录里「文案」一栏：同一次发布文案只留最新的一版，别的条目原样留着（合并、不倒退）。"""
    return shipin.merge_link(old, f"/{SKILL}/", new)


def resolve_project(home: Path, copy: Copy, record: str, explicit: str = "") -> str:
    """这份文案挂到哪个项目：显式指定优先，其次内容记录挂的项目，最后按内容记录标题/文案标题找或建。"""
    chosen = " ".join(str(explicit or copy.project).split())
    record_project = ""
    record_title = ""
    platform = ""
    if record:
        page = shipin.page_path(home, record)
        if page.is_file():
            record_project = brain.read_field(page, "项目") or ""
            record_title = brain.read_field(page, "标题") or ""
            platform = brain.read_field(page, "平台") or ""
    if not chosen:
        chosen = record_project
    try:
        project = xiangmu.claim(home, project=chosen, title=record_title or copy.title, platform=platform)
    except xiangmu.XiangmuError as error:
        raise CopyError(str(error)) from error
    return project.serial if project is not None else ""


def save(home: Path, skill: Path, copy: Copy, asked_record: str, project: str = "") -> str:
    """核对之后保存：文案页交付物、内容记录的「文案」、工作日志一条。先出页面，页面没出成就不动大脑。"""
    reviewed = review(home, skill, copy, asked_record)
    project_serial = resolve_project(home, copy, reviewed.record, project)
    html = render(copy, reviewed)
    problems = deliverable.self_contained(html)
    if problems:
        listed = "\n".join(f"  - {problem}" for problem in problems)
        raise CopyError(
            f"渲染出来的页面不符合交付物契约，这一版没有保存（大脑里也没动）：\n{listed}\n这是 MMB 自己的毛病：运行诊断（/mmb-zhenduan）查清卡在哪。"
        )
    pages = [f"brain/shipin/{reviewed.record}.md"] if reviewed.record else []
    manifest = {
        "标题": copy.title,
        "类型": KIND,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": reviewed.version,
        "编号": reviewed.number,
        "大脑页面": pages,
        "摘要": "小红书与抖音两版发布文案（标题、首句、正文、标签、置顶评论候选、唯一 CTA）",
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        placed = deliverable.write(home, SKILL, f"{reviewed.number}-v{reviewed.version}", manifest, html)
    except (deliverable.DeliverableError, OSError) as error:
        raise CopyError(f"这一版没存成：给工作台看的文案页没生成出来。\n  {error}\n看看家目录是不是有写入权限。") from error

    record_note = ""
    if reviewed.record:
        page = shipin.page_path(home, reviewed.record)
        try:
            rel = placed.relative_to(home / ".mmb").as_posix()
            old = brain.read_field(page, "文案")
            fields: dict[str, str] = {"文案": merge_copy(old, rel)}
            if project_serial and (brain.read_field(page, "项目") or "") != project_serial:
                fields["项目"] = project_serial
            shipin.update(page, fields, f"{brain.today()} 发布文案：给《{copy.title}》写了小红书与抖音两版文案，文案页第 {reviewed.version} 版。")
            record_note = f"  内容记录：{show(page)} 的「文案」已更新（阶段没动）"
        except (shipin.ShipinError, brain.BrainError, ValueError) as error:
            record_note = f"  注意：内容记录没更新（{error}）。文案页已经出好了；要关联，带上 --记录 编号重出一版。"
    else:
        record_note = "  内容记录：这次没有关联——大脑里没有标题对得上的内容记录；要关联就带上 --记录 编号重出一版。"

    if project_serial:
        try:
            xiangmu.attach(home, project_serial, manifest=placed / deliverable.MANIFEST)
            if reviewed.record:
                xiangmu.attach(home, project_serial, brain_page=f"brain/shipin/{reviewed.record}.md")
        except xiangmu.XiangmuError as error:
            raise CopyError(f"文案页做好了，但项目页没挂上：{error}") from error

    unlogged = ""
    try:
        brain.log(home, LOG_ACTOR, f"给《{copy.title}》写了小红书与抖音两版发布文案，文案页第 {reviewed.version} 版")
    except brain.BrainError as error:
        unlogged = f"工作日志没记上（{error}），不影响这一版文案；跟会员说一声，问问就看不到「最近写了发布文案」这一条。"

    head = [
        f"已保存：《{copy.title}》的小红书与抖音两版发布文案（文案页第 {reviewed.version} 版）。",
        f"  文案页：{show(placed)}（运行 {entry_command('workbench')} 打开工作台，左边菜单的「文案页」里就是）",
        record_note,
    ]
    tail = [
        f"{unlogged}跟会员说一句（用大白话）：文案写好了，小红书和抖音各一版；文案页里每一块都能单独复制（标题、首句、正文、标签、置顶评论、CTA），也能一下子复制全文。"
        "上面那些提示是要他自己看一眼的（不是平台审核结论）；想改哪里直接说，改出来是下一版，旧的这一版不动。",
    ]
    return "\n".join([line for line in [*head, "", *report(copy, reviewed), "", *tail] if line is not None])


# ---- 不带参数：把写文案要用的东西摆出来 ----


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。没有定位和标签纪律，文案不是他的。"""
    return (
        "MMB 发布文案：大脑还没初始化——写文案要用到这位会员的定位和标签纪律，现在还没有。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来写发布文案。\n"
        "现在不要写文案，也不要替他建大脑。"
    )


def record_lines(home: Path) -> list[str]:
    """大脑里的内容记录：一条一行，带上阶段、成片、关联逐字稿和关联文案。"""
    root = shipin.folder(home)
    if not root.is_dir():
        return []
    lines: list[str] = []
    pages = [page for page in sorted(root.glob("*.md"), reverse=True) if page.stem.isdigit()][:RECORDS_MAX]
    for page in pages:
        lines.append(
            f"  - {page.stem}《{brain.read_field(page, '标题') or page.stem}》：阶段 {brain.read_field(page, '阶段') or '没标'}；"
            f"成片 {brain.read_field(page, '成片') or '（没有）'}；逐字稿 {brain.read_field(page, '关联逐字稿') or '（没有）'}；"
            f"文案 {brain.read_field(page, '文案') or '（还没有）'}"
        )
    return lines


def script_excerpts(home: Path) -> list[str]:
    """每条内容记录关联的逐字稿当前的结论（截短），给 agent 对 CTA 用。"""
    root = shipin.folder(home)
    if not root.is_dir():
        return []
    lines: list[str] = []
    seen = 0
    for page in sorted(root.glob("*.md"), reverse=True):
        if not page.stem.isdigit():
            continue
        ref = brain.read_field(page, "关联逐字稿")
        if not ref:
            continue
        seen += 1
        if seen > RECORDS_MAX:
            break
        truth = brain.current_truth(home / ".mmb" / ref, SCRIPT_LIMIT)
        lines += [f"  - {page.stem}《{brain.read_field(page, '标题') or page.stem}》的逐字稿（{ref}）：", f"    {truth}"]
    return lines


def brief(home: Path, skill: Path) -> str:
    """把大脑里跟发布文案有关的东西摆给 agent，并告诉他接下来怎么做。"""
    root = brain.folder(home)
    account = root / brain.ACCOUNT_PAGE
    raw_discipline = zhuizigao.bullets(account, "## 标签纪律")
    discipline = parse_discipline(raw_discipline)
    parts = [
        "MMB 发布文案：写文案之前，先把大脑里跟这条成片有关的东西摆出来。这些都是会员自己的资料，只在他的电脑上。",
        "",
        f"账号档案（{show(account)}）：",
        f"  定位：{brain.read_field(account, '定位') or '（还没写定位）'}",
        f"  品牌名：{brain.read_field(account, '品牌名') or '（还没写品牌名）'}",
        f"  平台：{brain.read_field(account, '平台') or '（还没写平台）'}",
        "",
        "标签纪律（账号档案的「## 标签纪律」一节）：",
    ]
    if discipline.empty:
        parts.append("  （还是空的：没有必须带、禁止、常用的标签）")
    else:
        parts.append("  必须带：" + ("、".join(discipline.must) if discipline.must else "（没写）"))
        parts.append("  禁止：" + ("、".join(discipline.forbid) if discipline.forbid else "（没写）"))
        parts.append("  常用：" + ("、".join(discipline.common) if discipline.common else "（没写）"))
    if not raw_discipline:
        parts.append(
            "  账号档案里还没有「## 标签纪律」这一小节。问会员一句这个账号打标签的规矩，把这一小节加上，一行一条："
            "「- 必须带：AI、个人IP」「- 禁止：减肥」「- 常用：自媒体」。默认的规矩是：标签要跟内容真实相关，不蹭无关流量词。"
        )
    names, banned = zhuizigao.account_tables(root)
    parts += [
        "",
        "脚本核对时逐条对的两张表（读的是账号档案的「## 专名表」「## 禁用词」两节）：",
    ]
    parts += [f"  - 专名「{name.right}」" + (f"：别写成 {'、'.join(name.wrong)}" if name.wrong else "（没列常见的错写）") for name in names]
    parts += [f"  - 禁用「{risk.word}」" + (f"：{risk.note}" if risk.note else "") for risk in banned]
    if not names and not banned:
        parts.append("  （两张表都还是空的）")
    parts += [
        "",
        f"平台口径（照这两个平台手册写；数字是行业经验值，不是平台官方公布）：",
    ]
    for platform in PLATFORMS:
        parts.append(
            f"  - {platform.name}：{platform.title_note}；正文 {platform.body_max} 字以内；首句最好 {platform.opening_advice} 字内；"
            f"标签 {platform.tag_range}（{platform.tag_rule}）。"
        )
    parts += [
        "",
        f"内容记录（{show(shipin.folder(home))}/；文案写在内容记录的「文案」一栏，阶段不动）：",
    ]
    parts += record_lines(home) or ["  （大脑里还没有内容记录：剪口播出审查页时会建；没有也能写文案，只是关联不上）"]
    excerpts = script_excerpts(home)
    if excerpts:
        parts += ["", "关联逐字稿（用它对 CTA，别自己编一个跟成片不一样的）："]
        parts += excerpts
    parts += [
        "",
        "接下来（照 SKILL.md 做）：",
        "- 先读本 skill 目录里的三份资料：references/copy-rules.md（标题公式、正文骨架、钩子、CTA 与置顶评论）、"
        "references/xiaohongshu.md、references/douyin.md。",
        "- 定这条片讲什么、对谁说话、要推动什么动作；CTA 从成片/逐字稿里来，两版只用这一条。",
        "- 把两版文案写成一个 UTF-8 的 JSON 文件（格式见 SKILL.md），运行本脚本 --check <文案文件>："
        "它查违禁词、专名、标签、字数与 CTA 唯一性。改到没问题，再运行本脚本 --save <文案文件>。",
        "- 知道是哪条内容记录，就在文案文件里写「内容记录」，或者运行时带上 --记录 编号。",
    ]
    return "\n".join(parts)


# ---- 入口 ----


USAGE = (
    "用法：python3 fabuwenan.py                    开始写发布文案：把定位、标签纪律、专名表、内容记录摆出来\n"
    "      python3 fabuwenan.py --check 文案文件    只核对不保存：查违禁词、专名、标签、字数与 CTA 唯一性\n"
    "      python3 fabuwenan.py --save 文案文件     核对并保存：出文案页、更新内容记录、留工作日志\n"
    "\n"
    "选项：\n"
    "  --记录 编号           这条成片的内容记录（brain/shipin/ 的编号；不写就按标题找）\n"
    "  --项目 项目编号       显式挂到哪个项目（例如 p001）；不写就按内容记录/标题认领\n"
    "  -h, --help            看这份用法说明\n"
    "\n"
    "文案文件是一份 UTF-8 的 JSON，格式见 SKILL.md。\n"
)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    """发布文案脚本的参数；写错参数时的提示也是中文的。一次只做一件事：--check、--save 不许同时给。"""
    from .usage import Parser

    parser = Parser(prog="python3 fabuwenan.py", usage_text=USAGE, entry="python3 fabuwenan.py")
    parser.add_argument("--check", metavar="文案文件", help="只核对不保存")
    parser.add_argument("--save", metavar="文案文件", help="核对并保存")
    parser.add_argument("--记录", dest="record", metavar="编号", default=None, help="这条成片的内容记录编号")
    parser.add_argument("--项目", dest="project", metavar="项目编号", default=None, help="显式挂到哪个项目（例如 p001）")
    args = parser.parse_args(argv)
    if sum(1 for done in (args.check, args.save) if done) > 1:
        parser.error("--check、--save 一次只能给一个。")
    return args


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """发布文案的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if not brain.initialized(home):
            said = not_initialized()
        elif args.check or args.save:
            copy = read_copy(str(args.save or args.check))
            asked = str(args.record or "")
            said = save(home, skill, copy, asked, str(args.project or "")) if args.save else check(home, skill, copy, asked)
        else:
            said = brief(home, skill)
    except CopyError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, shipin.ShipinError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：发布文案出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
