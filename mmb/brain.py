"""大脑：MMB 对这位会员的全部了解，放在会员家目录下的 `~/.mmb/brain/`（ADR-0004）。

本体和业务知识都是 Markdown 文件，由 Agent 按 skill 规则读写，MMB 自己的程序负责检索和维护。
每一页的结构：frontmatter 放结构化字段，正文是当前的结论（编译态真相），底部是只追加的时间线。
建目录时只建没有的，已经有的（尤其会员自己写的 SOUL.md）一个字不动。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import json
import re
import atexit
import threading
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path

from . import atomic
from .links import show

# 大脑在会员家目录下的位置。不放公开仓库的克隆目录里：那是个 git 仓库，升级时不能跟会员自己的数据搅在一起。
BRAIN = Path(".mmb") / "brain"

_FINALIZER_LOCK = threading.Lock()
_FINALIZER_HOMES: set[Path] = set()

# 常驻三页（小预算）与业务知识库的目录（大容量，按需读写）。SOUL.md 平时由会员维护，也可按会员指令更新。
# 逐字稿的目录叫 zhuizigao（逐 = zhui，跟 skill 名 mmb-zhuizigao 一致）；ticket 02 的清单里笔误成了 zhuzigao，见下方 TYPO_DOMAIN。
# ziliao 是「资料」：会员交来、读进大脑备查的原文件（目前是飞书文档），写它的是 mmb/feishu.py。
# shengyi 是「我的生意」、pinwei 是「我的品味」：会员本体的两页档案，连同画像/人设/账号档案一起构成会员本体（票 39）。
# sucai 是「素材库」：会员的历史视频资产化之后的家（每条一个资产目录 + 转写与抽出的声音，外加处理队列 queue.json）。
# xiangmu 是「项目」：一条要发的作品（从选题到复盘）一个项目一页，编号 p001 起；读写逻辑在 mmb/xiangmu.py。
# dongcha 是「我的洞察」：会员在对话里说过的要求、判断与习惯，一条一页；读写逻辑在 mmb/dongcha.py。
# gainian 是「知识节点」：以后会反复引用的判断、概念、方法和项目主题；guanxi 是带原文依据的关系。
DOMAINS = ("zhanghao", "duibiao", "xuanti", "zhuizigao", "shipin", "fankui", "ziliao", "shengyi", "pinwei", "sucai", "log", "xiangmu", "dongcha", "gainian", "guanxi")

# 逐字稿目录曾经的笔误（zhuzigao）。按它建过的大脑，建目录时顺手改回正确的名字。
TYPO_DOMAIN = "zhuzigao"
SCRIPT_DOMAIN = "zhuizigao"

# 账号档案的那一页：v1 是单账号模型，一账号一文件的结构预留着。采访写、问问读，都认这一页。
ACCOUNT_PAGE = Path("zhanghao") / "main.md"

# 本体两页（票 39）：连同画像/人设/账号档案一起构成会员本体。
# 我的生意——卖什么、怎么交付、卖给谁、凭什么由你讲、最想让观众做什么、明确不做、平台上的红线、产能。
# 我的品味——语气、口头禅、套话黑名单、题材禁区、允许 AI 补什么、不想显得像谁、口吻特征（从逐字稿统计）。
SHENGYI_PAGE = Path("shengyi") / "main.md"
PINWEI_PAGE = Path("pinwei") / "main.md"

# 「我的生意」页的栏目：能看出的先写进这里、标「待确认」，看不出来的进缺口清单。
SHENGYI_FIELDS: tuple[str, ...] = (
    "卖什么",
    "怎么交付",
    "卖给谁",
    "凭什么由你讲",
    "最想让观众做的动作",
    "明确不做",
    "平台上的红线",
    "每周能投入的时间",
)

# 「我的品味」页的栏目：口吻相关的判断，加上「允许 AI 补什么」与逐字稿统计出来的口吻特征。
PINWEI_FIELDS: tuple[str, ...] = (
    "语气",
    "口头禅",
    "套话黑名单",
    "题材禁区",
    "允许 AI 补什么",
    "不想显得像谁",
)

# 口吻特征统计放进品味页的哪一个小节。
STYLE_SECTION = "口吻特征"

SOUL_TEMPLATE = """# 人设

这里由会员自己写：他是谁、什么人设、什么口吻、什么不能碰。MMB 只读这里，不改。
采访问出来的口吻与禁忌记在「画像」里；要改人设本身，由会员自己改这里。
"""

# 老版本写进大脑的人设模板标记：用来认出「会员还没自己写过」。
SOUL_TEMPLATE_LEGACY = "这一页由会员自己写"

MEMORY_TEMPLATE = """# MEMORY

长期经验索引（agent 写）：只放精选的几条，有硬预算（约 2,200 字）；满了先合并腾位，再写新的。
"""

USER_TEMPLATE = """---
页面: 画像
占位: "是"
更新: "{date}"
---

# 画像

（还没有：第一次采访时，采访会把了解到的记在这里。）
"""

# 老版本写进大脑的画像模板标记。
USER_TEMPLATE_LEGACY = "（还没有：采访第一次运行时"

# 「我的生意」页的骨架：一栏一个字段，都标「待确认」——采访从材料里猜出来之后，会员逐条确认或改。
SHENGYI_INTRO = (
    "会员的生意是什么：卖什么、怎么交付、卖给谁、凭什么由他讲。采访从会员给的材料里看出来什么就先填上、"
    "标「待确认」让会员确认；看不出来的进缺口清单，一样一样问。"
)

# 「我的品味」页的骨架：口吻、禁区、「允许 AI 补什么」、逐字稿统计出来的口吻特征。
PINWEI_INTRO = (
    "会员说话写字的样子：语气、口头禅、禁用的套话、不碰的题材，以及「允许 AI 补什么」。"
    "口吻特征是从会员的历史逐字稿里统计出来的，供逐字稿 skill 参考；会员随时改。"
)

# 纠偏时认得的域：域名字 →（页面相对路径，页面标题，默认放哪一个小节）
CORRECTABLE_DOMAINS: dict[str, tuple[Path, str, str]] = {
    "shengyi": (SHENGYI_PAGE, "我的生意", "基本情况"),
    "pinwei": (PINWEI_PAGE, "我的品味", "口吻与红线"),
    "zhanghao": (ACCOUNT_PAGE, "账号档案", "档案"),
    "user": (Path("USER.md"), "画像", "采访沉淀"),
}

# 口播常见连接词与口头禅（长词在前，避免把「所以说」拆成「所以」）。
STYLE_CONNECTORS: tuple[str, ...] = (
    "也就是说",
    "说白了",
    "所以说",
    "其实就是",
    "换句话说",
    "然后呢",
    "就是说",
    "事实上",
    "实际上",
    "你看啊",
    "对不对",
    "是不是",
    "然后",
    "就是",
    "所以",
    "其实",
    "但是",
    "不过",
    "而且",
    "因为",
    "比如",
    "那么",
    "反正",
    "总之",
    "你看",
    "对吧",
    "真的",
)

SENTENCE_SPLIT = re.compile(r"[。！？!?；;\n]+")
NON_CHAR = re.compile(r"[\s，,、：:「」『』“”\"'（）()【】\[\]—…·~～\-]+")

TIMELINE_HEADING = "## 时间线"


class BrainError(Exception):
    """大脑读写出了问题。消息是给会员和 agent 看的中文。"""


def folder(home: Path) -> Path:
    """大脑的目录。"""
    return home / BRAIN


def today() -> str:
    """今天，写成 2026-12-11 的样子。"""
    return datetime.now().strftime("%Y-%m-%d")


def quoted(value: str) -> str:
    """把一个值写成 YAML 双引号标量：任何值写出来都是合法的 YAML，也是合法的 JSON 字符串。"""
    text = json.dumps(" ".join(str(value).split()), ensure_ascii=False)
    # YAML 双引号里不允许原样出现的不可打印字符，转成 \\uXXXX 转义（json.dumps 只处理了 ASCII 控制字符）
    return re.sub(r"[\x7f-\x84\x86-\x9f\ufeff\ufffe\uffff]", lambda found: f"\\u{ord(found.group(0)):04x}", text)


def _list_literal(values: Sequence[str]) -> str:
    """一个字符串数组写成 YAML 流式数组（也是合法的 JSON 数组）：["早餐", "小店"]。"""
    return json.dumps([str(value) for value in values], ensure_ascii=False)


def frontmatter(fields: Mapping[str, str | Sequence[str]]) -> str:
    """一页开头的结构化字段。字符串值一律加引号，数组值写成 JSON 数组，值里有什么字符都安全。"""
    lines = ["---"]
    for key, value in fields.items():
        if isinstance(value, str):
            lines.append(f"{key}: {quoted(value)}")
        else:
            lines.append(f"{key}: {_list_literal(value)}")
    lines.append("---")
    return "\n".join(lines)


def frontmatter_span(lines: Sequence[str]) -> int | None:
    """一页开头的字段区到哪一行为止：第一行是 ---，返回结束那一行的下标；没有字段区返回 None。"""
    if not lines or lines[0].strip() != "---":
        return None
    return next((index for index, line in enumerate(lines) if index > 0 and line.strip() in ("---", "...")), None)


def read_field(path: Path, key: str) -> str | None:
    """读一页 frontmatter 里的一个字段；读不到返回 None。只认我们自己写的那种「键: 值」，手改成别的样子就读不到。"""
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return None
    closing = frontmatter_span(lines)
    if closing is None:
        return None
    for index, line in enumerate(lines[1:closing], start=1):
        name, separator, value = line.partition(":")
        if separator and name.strip() == key:
            value = value.strip()
            if value in (">", ">-", ">+", "|", "|-", "|+"):
                chunks: list[str] = []
                for following in lines[index + 1 : closing]:
                    if not following.strip() or not following[:1].isspace():
                        break
                    chunks.append(following.strip())
                return "\n".join(chunks) if value.startswith("|") else _fold_yaml_lines(chunks)
            if value.startswith('"'):
                try:
                    parsed = json.loads(value)
                except ValueError:
                    return None
                return parsed if isinstance(parsed, str) else None
            if value.startswith("'") and value.endswith("'"):
                # YAML 单引号标量中的单引号用两个表示。
                return value[1:-1].replace("''", "'")
            return value or None
    return None


def set_field(text: str, key: str, value: str) -> str:
    """改一页 frontmatter 里的一个字段：原先有就改它的值，没有就补在 frontmatter 的末尾。别的一个字不动。

    没有合法 frontmatter 的页面原样返回——不替会员把坏掉的页面修好。
    """
    lines = text.split("\n")
    closing = frontmatter_span(lines)
    if closing is None:
        return text
    for index in range(1, closing):
        name, separator, _ = lines[index].partition(":")
        if separator and name.strip() == key:
            lines[index] = f"{key}: {quoted(value)}"
            return "\n".join(lines)
    lines.insert(closing, f"{key}: {quoted(value)}")
    return "\n".join(lines)


def _split_list_scalar(value: str) -> list[str]:
    """老页面里写成一行的数组（用「、」或「；」隔开）：拆成字符串列表。"""
    return [part.strip() for part in re.split(r"[；;、]", value) if part.strip()]


def _fold_yaml_lines(lines: Sequence[str]) -> str:
    """把按排版折行的 YAML >- 合回一行；中文之间不凭空加空格。"""
    if not lines:
        return ""
    out = lines[0]
    for part in lines[1:]:
        if not out:
            out = part
            continue
        last, first = out[-1], part[0]
        if last in "，。；：！？、）】》」』" or first in "，。；：！？、）】》」』":
            out += part
        elif first.isascii() and first.isalnum():
            out += " " + part
        elif last.isascii() and last.isalnum() and first.isascii():
            out += " " + part
        else:
            out += part
    return out


def read_list(path: Path, key: str) -> list[str]:
    """读一页 frontmatter 里的一个字符串数组字段（标签、关联 等）；没有或读不出来返回空列表。

    新约定写成 JSON 数组；手写成引号字符串、或老页面用「、」「；」隔开的一行也认。
    """
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return []
    closing = frontmatter_span(lines)
    if closing is None:
        return []
    for index, line in enumerate(lines[1:closing], start=1):
        name, separator, raw = line.partition(":")
        if not separator or name.strip() != key:
            continue
        value = raw.strip()
        if not value:
            # 也接受 YAML 的块状列表写法。
            items: list[str] = []
            following_index = index + 1
            while following_index < closing:
                following = lines[following_index]
                stripped = following.strip()
                if not stripped:
                    following_index += 1
                    continue
                if not stripped.startswith("- "):
                    if following[:1].isspace():
                        following_index += 1
                        continue
                    break
                item = stripped[2:].strip()
                base_indent = len(following) - len(following.lstrip())
                following_index += 1
                if item in (">", ">-", ">+", "|", "|-", "|+"):
                    folded = item.startswith("|")
                    chunks: list[str] = []
                    while following_index < closing:
                        continuation = lines[following_index]
                        indent = len(continuation) - len(continuation.lstrip())
                        if continuation.strip() and indent <= base_indent:
                            break
                        if continuation.strip():
                            chunks.append(continuation.strip())
                        following_index += 1
                    item = "\n".join(chunks) if folded else _fold_yaml_lines(chunks)
                if item.startswith('"'):
                    try:
                        parsed_item = json.loads(item)
                    except ValueError:
                        parsed_item = item.strip('"')
                elif item.startswith("'") and item.endswith("'"):
                    parsed_item = item[1:-1].replace("''", "'")
                else:
                    parsed_item = item
                if str(parsed_item).strip():
                    items.append(str(parsed_item))
            return items
        if value.startswith('"'):
            try:
                parsed = json.loads(value)
            except ValueError:
                return []
            if isinstance(parsed, list):
                return [str(item) for item in parsed if str(item).strip()]
            if isinstance(parsed, str):
                inner = parsed.strip()
                if inner.startswith("["):
                    try:
                        nested = json.loads(inner)
                    except ValueError:
                        return _split_list_scalar(parsed)
                    if isinstance(nested, list):
                        return [str(item) for item in nested if str(item).strip()]
                return _split_list_scalar(parsed)
            return []
        if value.startswith("["):
            try:
                parsed_list = json.loads(value)
            except ValueError:
                return _split_list_scalar(value)
            if isinstance(parsed_list, list):
                return [str(item) for item in parsed_list if str(item).strip()]
            return []
        return _split_list_scalar(value)
    return []


def set_list(text: str, key: str, values: Sequence[str]) -> str:
    """改一页 frontmatter 里的一个数组字段（写成 JSON 数组）；原先有就改，没有就补在字段区末尾。别的字不动。"""
    lines = text.split("\n")
    closing = frontmatter_span(lines)
    if closing is None:
        return text
    literal = f"{key}: {_list_literal(values)}"
    for index in range(1, closing):
        name, separator, _ = lines[index].partition(":")
        if separator and name.strip() == key:
            end = index + 1
            while end < closing and lines[end].strip().startswith("- "):
                end += 1
            lines[index] = literal
            if end > index + 1:
                del lines[index + 1 : end]
            return "\n".join(lines)
    lines.insert(closing, literal)
    return "\n".join(lines)
def _home_of(path: Path) -> Path | None:
    """从一个大脑页面的路径找出它属于哪位会员的家（`<家>/.mmb/brain/...`）；看不出来返回 None。"""
    for parent in path.parents:
        if parent.name == ".mmb":
            return parent.parent
    return None


def _sync_after_write(path: Path) -> None:
    """在当前进程内留下待维护标记，不启动后台任务；下一次查询或维护会接续处理。"""
    home = _home_of(path)
    if home is None:
        return
    try:
        marker = home / ".mmb" / "brain-maintenance.pending"
        marker.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(marker, f"{datetime.now().isoformat(timespec='seconds')}\n".encode("utf-8"))
    except OSError:
        pass
    with _FINALIZER_LOCK:
        first = home not in _FINALIZER_HOMES
        _FINALIZER_HOMES.add(home)
    if first:
        atexit.register(_finish_brain_task, home)


def _finish_brain_task(home: Path) -> None:
    """当前写入进程结束时补完维护；只处理已有标记，不启动第二个进程。"""
    try:
        from . import brain_engine

        if brain_engine.pending(home).is_file():
            brain_engine.maintain(home)
    except Exception:
        # 进程退出不能把已经保存成功的正式记录改报成失败；标记会留到下一次使用。
        pass
def write(path: Path, text: str, *, sync: bool = True) -> None:
    """写一页：先写临时文件再换名，写一半断电也不会留下半个文件。

    写完之后通知本地维护队列；不依赖外部索引。
    """
    try:
        atomic.write(path, text.encode("utf-8"))
    except OSError as error:
        raise BrainError(f"{path} 写不进去（{error.strerror or error}）") from error
    if sync:
        _sync_after_write(path)


def initialized(home: Path) -> bool:
    """这位会员是不是已经做过初始化：画像里写着「初始化: 已完成」。采访与问问认的是同一个标记。"""
    return read_field(folder(home) / "USER.md", "初始化") == "已完成"


def current_truth(path: Path, limit: int) -> str:
    """一页当前的结论：去掉 frontmatter 与时间线，截短到 limit 个字。读不了就如实说。

    摆给 agent 的是当前的结论；时间线是历史，不每次复述。
    """
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return "（这一页读不出来）"
    closing = frontmatter_span(lines)
    if closing is not None:
        lines = lines[closing + 1 :]
    body = "\n".join(lines).split(TIMELINE_HEADING, 1)[0].strip()
    if len(body) > limit:
        body = body[:limit].rstrip() + "\n…（已截短，全文读这一页）"
    return body


def make_skeleton(home: Path) -> list[str]:
    """把大脑的目录与常驻三页建出来：没有就建，已经有的不动。返回这次新建了哪些（给会员看的位置）。"""
    root = folder(home)
    created: list[str] = []
    try:
        renamed = fix_typo(root)
        for domain in DOMAINS:
            spot = root / domain
            if not spot.is_dir():
                spot.mkdir(parents=True, exist_ok=True)
                created.append(spot.name + "/")
        if renamed:
            created.append(f"{SCRIPT_DOMAIN}/（把写错的目录名 {TYPO_DOMAIN}/ 改了过来，里面的东西没动）")
        starters = {
            "SOUL.md": SOUL_TEMPLATE,
            "MEMORY.md": MEMORY_TEMPLATE,
            "USER.md": USER_TEMPLATE.format(date=today()),
        }
        for name, template in starters.items():
            page = root / name
            if not page.exists():
                write(page, template)
                created.append(name)
        pages = {
            SHENGYI_PAGE: domain_page("shengyi", {}, [f"{today()} 初始化骨架：各项待确认。"], placeholder=True),
            PINWEI_PAGE: domain_page("pinwei", {}, [f"{today()} 初始化骨架：各项待确认。"], placeholder=True),
        }
        for relative, template in pages.items():
            page_path = root / relative
            if not page_path.exists():
                write(page_path, template)
                created.append(relative.as_posix())
    except OSError as error:
        raise BrainError(f"大脑的目录 {root} 建不出来（{error.strerror or error}）。看看家目录是不是没有写入权限。") from error
    return created


def fix_typo(root: Path) -> bool:
    """大脑里还留着逐字稿目录的笔误名（zhuzigao）时，改成正确的 zhuizigao：只是目录名写错了，里面的页面原样跟过去。

    正确的目录已经在了就不动（会员两边都写过东西时，宁可多留一个旧目录，也不替他合并）；改不动（没权限等）也不挡住建目录。
    """
    old = root / TYPO_DOMAIN
    new = root / SCRIPT_DOMAIN
    if not old.is_dir() or new.exists():
        return False
    try:
        old.rename(new)
    except OSError:
        return False
    return True


def page(fields: Mapping[str, str | Sequence[str]], title: str, intro: str, sections: Sequence[tuple[str, Sequence[str]]], timeline: Sequence[str]) -> str:
    """一页的完整内容：frontmatter + 标题与一句说明 + 各小节的当前结论 + 底部只追加的时间线。"""
    parts = [frontmatter(fields), "", f"# {title}", "", intro, ""]
    for heading, bullets in sections:
        parts.append(f"## {heading}")
        parts.append("")
        parts += [f"- {bullet}" for bullet in bullets] or ["（还没有）"]
        parts.append("")
    parts.append(TIMELINE_HEADING)
    parts.append("")
    parts += [f"- {entry}" for entry in timeline]
    parts.append("")
    return "\n".join(parts)


def section_span(lines: list[str], heading: str) -> tuple[int, int] | None:
    """某个小节在 lines 里的范围（标题行，到下一节或文件尾）；没有这个小节返回 None。"""
    for index, row in enumerate(lines):
        if row.strip() == heading:
            end = next((far for far in range(index + 1, len(lines)) if lines[far].strip().startswith("## ")), len(lines))
            return index, end
    return None


def add_to_section(text: str, heading: str, line: str, drop_placeholder: bool = False) -> str:
    """在某个小节末尾加一行；小节还没有就建一个（放在时间线之前，连时间线也没有就放在最后）。

    drop_placeholder 时把占位的「（还没有）」换成这一行。只追加，不动已有的行。
    """
    lines = text.splitlines()
    span = section_span(lines, heading)
    if span is None:
        block = [heading, "", line, ""]
        timeline = section_span(lines, TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        return "\n".join([*lines[:at], *block, *lines[at:]]).rstrip() + "\n"
    index, end = span
    body = [row for row in lines[index + 1 : end] if row.strip() and not (drop_placeholder and row.strip() == "（还没有）")]
    body.append(line)
    return "\n".join([*lines[: index + 1], "", *body, "", *lines[end:]]).rstrip() + "\n"


def add_bullet(text: str, section: str, bullet: str) -> str:
    """在 text 这页的某个小节里加一条结论；占位的一行（还没有）换成这条。"""
    return add_to_section(text, f"## {section}", f"- {bullet}", drop_placeholder=True)


def append_timeline(text: str, entry: str) -> str:
    """在时间线末尾加一条；只追加，不动已有的行。"""
    return add_to_section(text, TIMELINE_HEADING, f"- {entry}")


# ---- 工作日志（brain/log/）：skill 做了什么要留痕；问问读它知道会员最近做了什么 ----
#
# 约定：按月一页（log/2026-12.md），沿用「frontmatter + 当前结论 + 只追加时间线」的页面约定。
# 改了会员状态的 skill 做完一趟完整的工序（比如采访的初始化），就在时间线末尾追加一条
# 「日期 谁：做了什么」；零碎的单条记录不写（采访里记下一句偏好，画像自己的时间线已经有了）。
# 只读的 skill（问问、诊断）不写。留痕是顺手的一步，不另起流程，记不上也不挡住正事；
# 会员在同一页写过的东西一个字不动。


def log_page(home: Path) -> Path:
    """这个月的工作日志那一页：brain/log/ 下按月一页，例如 2026-12.md。"""
    return folder(home) / "log" / f"{today()[:7]}.md"


def log(home: Path, who: str, did: str) -> Path:
    """在工作日志里留一条「今天 谁：做了什么」，返回那一页的位置。

    那一页还没有就按页面约定建出来；已经有了（包括会员自己写过的）只在时间线末尾追加，一个字不动。
    """
    path = log_page(home)
    entry = f"{today()} {who}：{did}"
    if path.is_file():
        try:
            old = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as error:
            raise BrainError(f"工作日志 {show(path)} 读不出来（{error.strerror or error}）。") from error
        text = append_timeline(old, entry)
    else:
        text = page(
            {"页面": "工作日志", "月份": path.stem, "更新": today()},
            f"工作日志（{path.stem}）",
            "这个月 MMB 替会员做过什么。每个 skill 做完一趟完整的工序，就在下面的时间线追加一条；只追加，不改旧的。",
            [],
            [entry],
        )
    write(path, text)
    return path


def recent_log_entries(home: Path, limit: int = 10) -> list[str]:
    """最近的工作日志条目，新的在前。还没有工作日志时是空列表。读不了的那一页跳过，不报错。"""
    root = log_page(home).parent
    if not root.is_dir():
        return []
    entries: list[str] = []
    for path in sorted(root.glob("*.md"), reverse=True):  # 文件名是月份，字典序就是时间序
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        span = section_span(lines, TIMELINE_HEADING)
        if span is None:
            continue
        index, end = span
        bullets = [row[2:].strip() for row in lines[index + 1 : end] if row.strip().startswith("- ")]
        entries.extend(reversed(bullets))  # 一页里新的在末尾，倒过来收
        if len(entries) >= limit:
            break
    return entries[:limit]


# ---- 本体两页（我的生意 / 我的品味）、纠偏写回与口吻特征统计（票 39） ----


def domain_page(
    domain: str,
    values: Mapping[str, str],
    timeline: Sequence[str],
    *,
    placeholder: bool = False,
) -> str:
    """按域生成本体页（shengyi / pinwei 等）：frontmatter + 骨架栏目 + 只追加时间线。"""
    now = today()
    meta: dict[str, str] = {"页面": domain, "更新": now}
    if placeholder:
        meta["占位"] = "是"
    entries = list(timeline) or [f"{now} 建立记录。"]

    if domain == "shengyi":
        meta["页面"] = "我的生意"
        bullets = [f"{key}：{values.get(key) or '（待确认）'}" for key in SHENGYI_FIELDS]
        extra = [f"{key}：{value}" for key, value in values.items() if key not in SHENGYI_FIELDS and value]
        return page(meta, "我的生意", SHENGYI_INTRO, [("基本情况", [*bullets, *extra])], entries)

    if domain == "pinwei":
        meta["页面"] = "我的品味"
        bullets = [f"{key}：{values.get(key) or '（待确认）'}" for key in PINWEI_FIELDS]
        extra = [f"{key}：{value}" for key, value in values.items() if key not in PINWEI_FIELDS and value]
        style_bullets = ["（还没有：运行采访 --analyze-style 从历史逐字稿自动统计，或由会员补充。）"]
        return page(
            meta,
            "我的品味",
            PINWEI_INTRO,
            [("口吻与红线", [*bullets, *extra]), (STYLE_SECTION, style_bullets)],
            entries,
        )

    bullets = [f"{key}：{value}" for key, value in values.items()]
    return page(meta, domain, f"这里记着 {domain} 的内容。", [("内容", bullets)], entries)


def replace_section(text: str, section: str, bullets: Sequence[str]) -> str:
    """把 text 里的某个小节内容整块换成新的条目列表；小节不存在就插在时间线前。"""
    heading = f"## {section}"
    lines = text.splitlines()
    rendered = [f"- {item}" for item in bullets] or ["（还没有）"]
    span = section_span(lines, heading)
    if span is None:
        block = [heading, "", *rendered, ""]
        timeline = section_span(lines, TIMELINE_HEADING)
        at = timeline[0] if timeline is not None else len(lines)
        return "\n".join([*lines[:at], *block, *lines[at:]]).rstrip() + "\n"
    index, end = span
    return "\n".join([*lines[: index + 1], "", *rendered, "", *lines[end:]]).rstrip() + "\n"


def _replace_field_line(text: str, field: str, value: str) -> tuple[str, bool]:
    """在正文（frontmatter 之后、时间线之前）里找 `- {field}：...` 或 `- {field}: ...` 并原地替换；返回（新文本，是否找到）。

    只认正文：frontmatter 里同名的键（如账号档案的「定位」）由 set_field 单独更新，
    不能被当成正文行改成 `- 定位：……`，否则字段区会被写坏。
    """
    lines = text.splitlines()
    closing = frontmatter_span(lines)
    start = closing + 1 if closing is not None else 0
    timeline = section_span(lines, TIMELINE_HEADING)
    limit = timeline[0] if timeline is not None else len(lines)
    prefixes = (f"- {field}：", f"- {field}:", f"{field}：", f"{field}:")
    for idx in range(start, limit):
        stripped = lines[idx].strip()
        if any(stripped.startswith(prefix) for prefix in prefixes):
            lines[idx] = f"- {field}：{value}"
            return "\n".join(lines).rstrip() + "\n", True
    return text, False


def correct(
    home: Path,
    domain: str,
    field: str,
    value: str,
    *,
    long_term: bool = False,
    note: str = "",
) -> Path:
    """纠偏写回：把会员纠偏后的新值立刻写回大脑对应页正文，并只追加到时间线，不反问。

    long_term 为真时，表示会员说了「以后/永远/都这样」，在时间线里标出长期规则。
    """
    key = domain.strip().lower()
    if key not in CORRECTABLE_DOMAINS:
        known = "、".join(CORRECTABLE_DOMAINS)
        raise BrainError(f"不认识这个域：{domain}。可以写的是：{known}。")
    relative, _, default_section = CORRECTABLE_DOMAINS[key]
    clean_field = field.strip()
    clean_value = " ".join(value.split())
    if not clean_field:
        raise BrainError("要改哪一栏没写。请写明字段名，例如「卖什么」「语气」。")

    root = folder(home)
    target = root / relative
    if not target.is_file():
        make_skeleton(home)
    if not target.is_file():
        write(target, domain_page(key, {}, [f"{today()} 建立记录。"]))

    try:
        old = target.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise BrainError(f"{show(target)} 读不出来（{error.strerror or error}）。") from error

    updated = set_field(old, "更新", today())
    if read_field(target, "占位") == "是":
        updated = set_field(updated, "占位", "否")

    display_value = f"{clean_value}（长期规则）" if long_term and "长期" not in clean_value and "以后" not in clean_value else clean_value
    replaced, found = _replace_field_line(updated, clean_field, display_value)
    if not found:
        replaced = add_bullet(updated, default_section, f"{clean_field}：{display_value}")
    # 这一栏在 frontmatter 里也有（账号档案的 平台 / 品牌名 / 定位 这类，别的 skill 认它）：一并改成新值，别留旧的。
    if read_field(target, clean_field) is not None:
        replaced = set_field(replaced, clean_field, clean_value)

    tag = "纠偏（长期规则）" if long_term else "纠偏"
    entry = f"{today()} {tag}：{clean_field} → {clean_value}"
    if note.strip():
        entry += f"（{note.strip()}）"
    final = append_timeline(replaced, entry)
    write(target, final)
    return target


def write_style(home: Path, stats: Mapping[str, str]) -> Path:
    """把从逐字稿统计出来的口吻特征写进品味页的「口吻特征」小节。"""
    root = folder(home)
    target = root / PINWEI_PAGE
    if not target.is_file():
        make_skeleton(home)
    try:
        old = target.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise BrainError(f"{show(target)} 读不出来（{error.strerror or error}）。") from error

    updated = set_field(old, "更新", today())
    if read_field(target, "占位") == "是":
        updated = set_field(updated, "占位", "否")
    bullets = [f"{key}：{value}" for key, value in stats.items() if str(value).strip()]
    replaced = replace_section(updated, STYLE_SECTION, bullets)
    summary = "、".join(bullets[:4])
    final = append_timeline(replaced, f"{today()} 统计口吻特征：{summary or '已更新'}。")
    write(target, final)
    return target


def analyze_style(transcripts: Sequence[str]) -> dict[str, str]:
    """从一组历史逐字稿正文里自动统计口吻特征：前 3 句平均字数、平均句长、高频连接词/口头禅。"""
    valid = [text.strip() for text in transcripts if text and text.strip()]
    if not valid:
        return {
            "样本条数": "0",
            "前三句平均字数": "0.0",
            "平均句长": "0.0",
            "高频连接词": "（还没有逐字稿样本）",
        }

    first_three_lengths: list[int] = []
    all_lengths: list[int] = []
    connector_counts: dict[str, int] = {}

    for text in valid:
        sentences = [NON_CHAR.sub("", part) for part in SENTENCE_SPLIT.split(text)]
        sentences = [sent for sent in sentences if sent]
        for sentence in sentences:
            all_lengths.append(len(sentence))
        for sentence in sentences[:3]:
            first_three_lengths.append(len(sentence))

        # 长词优先统计，把已经数过的片段抹成空格，避免「所以说」重复算进「所以」。
        remaining = text
        for word in STYLE_CONNECTORS:
            hits = remaining.count(word)
            if hits:
                connector_counts[word] = connector_counts.get(word, 0) + hits
                remaining = remaining.replace(word, " ")

    first_three_avg = sum(first_three_lengths) / len(first_three_lengths) if first_three_lengths else 0.0
    overall_avg = sum(all_lengths) / len(all_lengths) if all_lengths else 0.0
    ranked = sorted(connector_counts.items(), key=lambda item: (-item[1], -len(item[0]), item[0]))
    top_words = "、".join(word for word, _ in ranked[:6]) if ranked else "（样本里没看到明显的重复连接词）"

    return {
        "样本条数": str(len(valid)),
        "前三句平均字数": f"{first_three_avg:.1f}",
        "平均句长": f"{overall_avg:.1f}",
        "高频连接词": top_words,
    }

