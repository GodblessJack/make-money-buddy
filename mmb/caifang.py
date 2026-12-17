"""采访：会员装好 MMB 后第一次运行，走初始化（账号在哪、你是谁、素材在哪）；问完看一眼电脑上已有的素材，产出写进大脑。

之后再运行是普通采访——把一个模糊的想法问清楚，不再初始化。会员给了文件夹、文档、飞书链接、视频或主页，就等于同意读取内容，
不再单独问「同不同意读内容」——能看出的先写进大脑对应页并标「待确认」，看不出的列成「还缺 N 样」缺口清单。
会员的回答里带着飞书文档链接时，`feishu` 子命令经飞书官方的 lark CLI 把文档读进大脑（那是 lark CLI 在联网，
读的是会员自己发来的文档；见 mmb/feishu.py）。

一次只问一个问题；每题带推荐答案，会员说「就按推荐」就记推荐答案；答不上来的可以跳过。
中途停下、回头再运行，接着上次问到的地方继续——进度记在家目录的 `~/.mmb/caifang.json`。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import benchmark_import, brain, feishu, positioning, scan, scriptimport
from .links import show
from .manifest import published
from .text import flatten

# 本体两页的字段表：材料里能看出的先写进对应页、标「待确认」，看不出的列成缺口（票 39）。
# 每栏一个（缺口名字，进哪一页，AI 猜的答案长什么样）。
GAP_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("卖什么", "shengyi", "口播剪辑代做或自己的课程，先按「内容服务」猜"),
    ("卖给谁", "shengyi", "刚开始做口播、没时间剪的小老板"),
    ("凭什么由你讲", "shengyi", "做过的案例和会员自己的经历"),
    ("对标账号", "shengyi", "找 3 个同赛道、粉丝量差不多的账号"),
    ("报价", "shengyi", "先按一条 300–500 起猜，会员自己改"),
    ("平台上的红线", "shengyi", "不碰医疗、金融承诺类的话"),
    ("语气", "pinwei", "像跟朋友聊天一样说大白话"),
    ("套话黑名单", "pinwei", "赋能、抓手、闭环、家人们、宝子们"),
)

# 读材料时认得的字段名 → 进大脑的哪一页哪一栏。
MATERIAL_KEYS: dict[str, tuple[str, str]] = {
    "卖什么": ("shengyi", "卖什么"),
    "产品": ("shengyi", "卖什么"),
    "服务": ("shengyi", "卖什么"),
    "怎么交付": ("shengyi", "怎么交付"),
    "交付": ("shengyi", "怎么交付"),
    "卖给谁": ("shengyi", "卖给谁"),
    "目标用户": ("shengyi", "卖给谁"),
    "客户": ("shengyi", "卖给谁"),
    "凭什么": ("shengyi", "凭什么由你讲"),
    "凭什么由你讲": ("shengyi", "凭什么由你讲"),
    "最想让观众做的动作": ("shengyi", "最想让观众做的动作"),
    "明确不做": ("shengyi", "明确不做"),
    "红线": ("shengyi", "平台上的红线"),
    "平台上的红线": ("shengyi", "平台上的红线"),
    "每周能投入的时间": ("shengyi", "每周能投入的时间"),
    "对标账号": ("shengyi", "对标账号"),
    "报价": ("shengyi", "报价"),
    "语气": ("pinwei", "语气"),
    "口头禅": ("pinwei", "口头禅"),
    "套话黑名单": ("pinwei", "套话黑名单"),
    "题材禁区": ("pinwei", "题材禁区"),
    "允许 AI 补什么": ("pinwei", "允许 AI 补什么"),
    "允许AI补什么": ("pinwei", "允许 AI 补什么"),
    "不想显得像谁": ("pinwei", "不想显得像谁"),
}

# 纠偏命令认得的页面别名（英文域名、中文页名都认）。
DOMAIN_ALIASES: dict[str, str] = {
    "shengyi": "shengyi",
    "我的生意": "shengyi",
    "生意": "shengyi",
    "pinwei": "pinwei",
    "我的品味": "pinwei",
    "品味": "pinwei",
    "zhanghao": "zhanghao",
    "账号档案": "zhanghao",
    "账号": "zhanghao",
    "user": "user",
    "画像": "user",
}

# 初始化的题目与推荐答案：skill 目录里的 questions.md（产品负责人过目的那份清单）。
QUESTIONS_FILE = "questions.md"

# 问到第几题、每题怎么答的，记在家目录下的这里：中途停了再回来接着问。
PROGRESS = Path(".mmb") / "caifang.json"

# 「就按推荐」的各种说法：会员把选择权交给推荐答案。只看去掉空白和标点之后的整句。
TAKE_RECOMMENDED = re.compile(
    r"^(就按|按|用|听你的|你定|随你|都行|都可以)?\s*(推荐|默认|你说的|你的推荐|建议)(的|来|吧|答案|答案吧|就行|就好)?\s*$|^(都行|都可以|你定|随你|听你的)$"
)

# 句首句尾的语气与标点：判断「就按推荐」之前先去掉。
TRIM = " \t　.。!！?？~～、，,;；"


def deferring(text: str) -> bool:
    """这句话是不是「就按推荐」的意思。"""
    return TAKE_RECOMMENDED.match(text.strip(TRIM)) is not None

# 一条结论、一个回答最多记这么多个字——画像里是给人看的话，不是整段对话。
TEXT_LIMIT = 500

# 主页地址里认得出平台：链接或「抖音」「小红书」这样的说法都行。认不出就当没答，以后再问。
PLATFORMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("抖音", ("douyin.com", "iesdouyin.com", "抖音")),
    ("小红书", ("xiaohongshu.com", "xhslink.com", "小红书")),
    ("视频号", ("channels.weixin.qq.com", "weixin.qq.com/sph", "视频号")),
    ("B站", ("bilibili.com", "b23.tv", "b站")),
    ("YouTube", ("youtube.com", "youtu.be", "youtube")),
)


def platform_of(text: str) -> str:
    """从会员给的主页地址或说法里认平台；认不出返回空字符串。"""
    lowered = text.lower()
    for name, keys in PLATFORMS:
        if any(key in lowered for key in keys):
            return name
    return ""


class InterviewError(Exception):
    """采访进行不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Question:
    """初始化里的一问：怎么问、推荐答案、记到大脑的哪一处。"""

    title: str
    ask: str
    recommended: str
    page: str  # 账号档案 / 画像
    field: str  # 页面里的字段或小节名


# 题目文件里一题的开头：## 1. 题目
HEADING = re.compile(r"^##\s+(?:\d+\s*[.、．]\s*)?(.+?)\s*$")

# 一题的三个字段行：怎么问：… / 推荐答案：… / 记到：账号档案.平台
FIELD_LINE = re.compile(r"^(怎么问|推荐答案|记到)\s*[：:]\s*(.*?)\s*$")
DESTINATION = re.compile(r"^(账号档案|画像)\s*[.．]\s*(\S.*?)\s*$")


def load_questions(skill: Path) -> list[Question]:
    """读初始化的题目文件。找不到、读不懂时都说清楚是哪一题、缺了什么，不甩 traceback。"""
    path = skill / QUESTIONS_FILE
    shown = f"{skill.name}/{QUESTIONS_FILE}"
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as error:
        raise InterviewError(f"初始化的题目文件 {shown} 读不出来（{error.strerror or error}）。") from error
    blocks: list[tuple[str, list[str]]] = []
    for line in lines:
        heading = HEADING.match(line)
        if heading:
            blocks.append((heading.group(1), []))
        elif blocks:
            blocks[-1][1].append(line)
    if not blocks:
        raise InterviewError(
            f"初始化的题目文件 {shown} 里一题都没有。一题一个二级标题（## 题目），下面写「怎么问：」「推荐答案：」「记到：」三行。"
        )
    questions: list[Question] = []
    seen: set[str] = set()
    for number, (title, body) in enumerate(blocks, start=1):
        if title in seen:
            raise InterviewError(f"初始化的题目文件 {shown} 里，第 {number} 题（{title}）跟前面的题目重名了。题目是两两不同的，改掉一个。")
        seen.add(title)
        fields = {name: value for line in body if (found := FIELD_LINE.match(line)) for name, value in [found.group(1, 2)]}
        missing = [name for name in ("怎么问", "推荐答案", "记到") if not fields.get(name)]
        if missing:
            raise InterviewError(f"初始化的题目文件 {shown} 里，第 {number} 题（{title}）缺了：{'、'.join(missing)}。补上这一行再运行。")
        destination = DESTINATION.match(fields["记到"])
        if destination is None:
            raise InterviewError(
                f"初始化的题目文件 {shown} 里，第 {number} 题（{title}）的「记到」看不懂：{fields['记到']}。"
                "要写成「账号档案.字段」或「画像.小节」。"
            )
        questions.append(
            Question(
                title=title,
                ask=fields["怎么问"],
                recommended=fields["推荐答案"],
                page=destination.group(1),
                field=destination.group(2).strip(),
            )
        )
    return questions


@dataclass(frozen=True)
class Answer:
    """一题的回答：记下的文字，和是怎么来的。"""

    text: str
    how: str  # 自己答的 / 按推荐 / 没答


@dataclass(frozen=True)
class Progress:
    """初始化进行到哪了：什么时候开始问的，每题的回答（按题目文字对上）。"""

    started: str
    answers: dict[str, Answer]

    def next_up(self, questions: list[Question]) -> Question | None:
        """下一题：题目文件里第一个还没答的；都答完了返回 None。"""
        return next((question for question in questions if question.title not in self.answers), None)


def read_progress(home: Path) -> Progress | None:
    """读上次的进度；没开始过返回 None。进度文件读不懂时抛 InterviewError——不拿坏掉的进度接着问。"""
    path = home / PROGRESS
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
            raise ValueError("内容应该是「什么时候开始问的」加「每题的回答」")
        answers = {
            str(title): Answer(text=str(record["text"]), how=str(record["how"]))
            for title, record in data["answers"].items()
            if isinstance(record, dict) and isinstance(record.get("text"), str) and isinstance(record.get("how"), str)
        }
    except (OSError, ValueError) as error:
        raise InterviewError(
            f"上次的采访进度（{show(path)}）读不懂：{error}。把它删掉，重新运行一次采访从头问。"
        ) from error
    return Progress(started=str(data.get("started", "")), answers=answers)


def write_progress(home: Path, progress: Progress) -> None:
    """把进度记下来；先写临时文件再换名。"""
    path = home / PROGRESS
    payload = {
        "started": progress.started,
        "answers": {title: {"text": answer.text, "how": answer.how} for title, answer in progress.answers.items()},
    }
    try:
        brain.write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    except brain.BrainError as error:
        raise InterviewError(str(error)) from error


def clear_progress(home: Path) -> None:
    """初始化收尾之后，进度就不需要了。删不掉也不碍事。"""
    try:
        (home / PROGRESS).unlink(missing_ok=True)
    except OSError:
        pass


def question_block(questions: list[Question], progress: Progress) -> str:
    """当前这一问怎么摆给 agent：第几问、怎么问、推荐答案、怎么记。"""
    question = progress.next_up(questions)
    assert question is not None  # 调用方只在还有题没答时进来
    number = questions.index(question) + 1
    done = len(progress.answers)
    resume = f"接着上次来：已经答了 {done} 问。" if done else ""
    return (
        f"{resume}第 {number} 问（共 {len(questions)} 问）\n"
        f"  问：{question.ask}\n"
        f"  推荐答案：{question.recommended}\n"
        "把会员的回答记下来：运行本脚本 --answer \"<会员的回答>\"——他说「就按推荐」也这样记，会替他记下推荐答案；\n"
        "答不上来：运行本脚本 --skip，这题记「没答」，以后再补。"
    )


def start(home: Path, questions: list[Question]) -> str:
    """不带参数的运行：看出是哪一种情况，把下一步摆给 agent。"""
    created = brain.make_skeleton(home)
    root = brain.folder(home)
    if brain.initialized(home):
        return normal(home)
    progress = read_progress(home)
    note = f"大脑：{show(root)}（{'这次建好了：' + '、'.join(created) if created else '原本就在，里面的东西都没动'}）。"
    if progress is None:
        progress = Progress(started=brain.today(), answers={})
        write_progress(home, progress)
        return (
            "MMB 采访：第一次使用，走初始化。一共 "
            f"{len(questions)} 问，一次只问一个，每题都带推荐答案。\n"
            f"{note}\n"
            f"开场先跟会员说清楚（用自己的话）：接下来会一次问一个问题，一共 {len(questions)} 问；每题有推荐答案，"
            "没想法就说「就按推荐」，答不上来就说「跳过」。他说的都只存在他自己电脑上，不会发出去。\n"
            "会员手里已经有材料（文档、文件夹、飞书链接、历史视频）：给了就等于同意读，不用再问——先读进来再问。\n"
            "会员不是第一次做内容：初始化扫描会把当前项目和电脑上已有的逐字稿原样导入「创作台 → 逐字稿」，不会当成他还没写过稿。\n"
            "做过的对标拆解也会找回：每条对标视频自动归到作者的平台账号下，作者就是会员的对标账号。\n"
            "  文档或文件夹：运行本脚本 --read-material \"<路径>\"；飞书链接：运行本脚本 feishu \"<会员的原话>\"；\n"
            "  历史视频：运行 python3 -m mmb.sucai import \"<视频或文件夹>\"（转写存进大脑的素材库，以后共用）。\n\n"
            + question_block(questions, progress)
        )
    if progress.next_up(questions) is None:
        return "MMB 采访：初始化已经问完了，还没收尾。\n" + wrap_up_block()
    return "MMB 采访：初始化，中途接着问。\n" + note + "\n" + question_block(questions, progress)


def wrap_up_block() -> str:
    """初始化问完之后的两条路：看一眼素材再收尾，或直接收尾。"""
    return (
        "跟会员说一声：「接下来我会扫一遍当前项目和电脑上可读的用户文件夹，重点找你已经写过的逐字稿，"
        "也看看有哪些素材。只在本机整理，不会往外传，好把这个工具接上你之前已经做过的事。」\n"
        "会员没有异议：运行本脚本 --scan，看完自动收尾。\n"
        "会员不愿意：运行本脚本 --finish，不看直接收尾。"
    )


def normal(home: Path) -> str:
    """已经初始化过了：普通采访，把一个模糊的想法问清楚，不再初始化。"""
    root = brain.folder(home)
    parts = [
        "MMB 采访：这位会员已经做过首次初始化，这次是普通采访——把一个模糊的想法问清楚，不再初始化。",
        f"大脑：{show(root)}。",
        "",
        f"画像（{show(root / 'USER.md')}）：",
        "",
        brain.current_truth(root / "USER.md", 1500),
        "",
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）：",
        "",
        brain.current_truth(root / brain.ACCOUNT_PAGE, 1000),
    ]
    shengyi = root / brain.SHENGYI_PAGE
    if shengyi.is_file():
        parts += ["", f"我的生意（{show(shengyi)}）：", "", brain.current_truth(shengyi, 800)]
    pinwei = root / brain.PINWEI_PAGE
    if pinwei.is_file():
        parts += ["", f"我的品味（{show(pinwei)}）：", "", brain.current_truth(pinwei, 800)]
    parts += [
        "",
        "接下来（照 SKILL.md「普通采访」一节）：一次只问一个问题，问到能动手为止。",
        "会员说清了一件关于他自己的事（偏好、习惯、禁忌、想先解决的事）：运行本脚本 --learn \"<一句话>\"，记进画像。",
        "会员当场纠偏（要改生意/品味/账号档案里的某一项）：运行本脚本 --correct <域.字段> \"<新值>\"（加 --long-term 升级为长期规则），立刻写回不反问。",
    ]
    return "\n".join(parts)


def record_answer(home: Path, questions: list[Question], text: str, skipped: bool) -> str:
    """记下当前这一问的回答（或者跳过），然后摆出下一问；问完了就摆收尾的两条路。"""
    if brain.initialized(home):
        raise InterviewError("这位会员已经做过初始化了。想记下关于他的事，用 --learn \"<一句话>\"。")
    brain.make_skeleton(home)
    progress = read_progress(home)
    if progress is None:
        raise InterviewError("初始化还没开始。先不带参数运行一次本脚本，从第一问开始。")
    question = progress.next_up(questions)
    if question is None:
        raise InterviewError("初始化已经问完了，直接收尾：运行本脚本 --scan 或 --finish。")
    if skipped:
        answer = Answer(text="", how="没答")
    elif deferring(flatten(text, 100)):
        answer = Answer(text=question.recommended, how="按推荐")
    else:
        answer = Answer(text=flatten(text, TEXT_LIMIT), how="自己答的")
    progress = Progress(progress.started, {**progress.answers, question.title: answer})
    write_progress(home, progress)
    said = "这题跳过了" if skipped else ("替他记下了推荐答案" if answer.how == "按推荐" else "记下了")
    if progress.next_up(questions) is None:
        return f"{said}。初始化问完了。\n\n" + wrap_up_block()
    return f"{said}。\n\n" + question_block(questions, progress)


# 账号档案那一页的位置在 mmb/brain.py 里（ACCOUNT_PAGE）：采访写、问问读，认的是同一页。


def need_complete(home: Path, questions: list[Question]) -> Progress:
    """要收尾了：初始化的问题都答完（跳过也算答过）才行；已经初始化过就如实拒绝。"""
    if brain.initialized(home):
        raise InterviewError("这位会员已经做过初始化了。想再问清楚一件事，不带参数运行本脚本走普通采访。")
    brain.make_skeleton(home)
    progress = read_progress(home)
    if progress is None:
        raise InterviewError("初始化还没开始。先不带参数运行一次本脚本，从第一问开始。")
    remaining = [question for question in questions if question.title not in progress.answers]
    if remaining:
        raise InterviewError(f"还有 {len(remaining)} 问没问完。不带参数运行一次本脚本，接着上次的地方问。")
    return progress


def preserve_existing(path: Path, text: str) -> str:
    """这一页原先就有内容：新写的放上面，原先的原样留在下面，一个字不丢。初始化建的占位页（frontmatter 写着 占位: 是）不算。"""
    try:
        old = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return text
    if not old.strip() or brain.read_field(path, "占位") == "是":
        return text
    return text.rstrip() + "\n\n## 原先在这里的（这次初始化之前就存在，原样保留）\n\n" + old.strip() + "\n"


def compile_brain(
    home: Path,
    questions: list[Question],
    progress: Progress,
    material: tuple[list[str], str] | None,
) -> tuple[Path, Path]:
    """把初始化的回答写进大脑：账号档案一页（brain/zhanghao/main.md），画像一页（USER.md）。返回两页的位置。"""
    root = brain.folder(home)
    today = brain.today()
    answered = [question for question in questions if progress.answers[question.title].how != "没答"]
    skipped = [question for question in questions if progress.answers[question.title].how == "没答"]
    note = f"；第 {'、'.join(str(questions.index(question) + 1) for question in skipped)} 问跳过了" if skipped else ""

    fields: dict[str, str] = {"页面": "账号档案"}
    bullets: list[str] = []
    for question in answered:
        if question.page != "账号档案":
            continue
        text = progress.answers[question.title].text
        fields[question.field] = text
        bullets.append(f"{question.field}：{text}")

    # 平台从主页地址里认：链接或「抖音」这样的说法都行。认不出来就留到「还没答的」里，以后再问。
    homepage = fields.get("主页", "")
    platform = platform_of(homepage)
    if platform:
        fields["平台"] = platform
        bullets.insert(0, f"平台：{platform}（从账号地址认出来的）")
        if "://" not in homepage:
            fields["主页"] = f"{homepage}（没给账号链接）"
            bullets = [f"账号地址：{fields['主页']}" if bullet.startswith("主页：") else bullet for bullet in bullets]

    # 自我介绍既是口播的开场，也是 MMB 对定位的理解：账号档案里也放一份。
    intro = next(
        (progress.answers[question.title].text for question in answered if question.page == "画像" and question.field == "自我介绍"),
        "",
    )
    if intro:
        fields["定位"] = intro
        bullets.append(f"定位：{intro}（从自我介绍里来）")

    # 没问的默认值：倍速保持原速——倍速不进纯剪默认（ADR-0003），会员没说要加快就不替他加快。
    fields["默认倍速"] = "保持原速"
    bullets.append("默认倍速：保持原速（默认值，初始化时没问）")
    fields["更新"] = today

    unanswered = [
        f"{question.field}（初始化时跳过了，以后问会员补上）"
        for question in skipped
        if question.page == "账号档案"
    ]
    if not platform:
        unanswered.insert(0, "平台（没答账号地址，初始化时认不出来，以后问会员补上）")
    if not intro:
        unanswered.append("定位（自我介绍跳过了，以后写稿时补）")

    account_text = brain.page(
        fields,
        "账号档案",
        "这一个账号的固定档案。写稿、剪辑、做封面时都以这里为准；跟会员说的有出入，以会员最新的说法为准——改正文，再在底部时间线加一行。",
        [
            ("档案", bullets),
            ("还没答的", unanswered),
        ],
        [f"{today} 首次使用，初始化时建立{note}。"],
    )
    account = root / brain.ACCOUNT_PAGE
    brain.write(account, preserve_existing(account, account_text))

    sections: list[tuple[str, list[str]]] = []
    for question in questions:
        if question.page != "画像":
            continue
        answer = progress.answers[question.title]
        sections.append((question.field, [answer.text] if answer.how != "没答" else ["（初始化时跳过了）"]))
    sections.append(("口吻（默认）", ["像跟朋友聊天一样说大白话（初始化时没问，写稿时再校准）"]))
    sections.append(("电脑上已有的素材", list(material[0]) if material else ["（会员选择不看，这次没扫）"]))
    sections.append(("采访沉淀", []))
    timeline = [f"{today} 首次使用，初始化完成{note}。"]
    if material:
        timeline.append(material[1])
    profile_text = brain.page(
        {"页面": "画像", "初始化": "已完成", "更新": today},
        "画像",
        "MMB 对这位会员的了解：采访问出来的、平时纠正出来的，都记在这里，会员随时可以改。SOUL.md 由会员维护，也可按会员指令更新。",
        sections,
        timeline,
    )
    profile = root / "USER.md"
    brain.write(profile, preserve_existing(profile, profile_text))
    return profile, account


# ---- 举几个「MMB 能帮你做什么」的例子；看一眼素材的扫描本身在 mmb/scan.py 里 ----


@dataclass(frozen=True)
class Ability:
    """MMB 能做的一件事：对应哪个（或哪几个）skill、做什么、跟会员电脑上的什么东西对得上。"""

    skills: tuple[str, ...]
    title: str
    what: str
    matched: Callable[[scan.Scan], str]  # 对得上时给一句「你的……」作例子；对不上返回空字符串


def has_videos(found: scan.Scan) -> str:
    return f"你有 {found.counts['视频']} 个视频" if found.counts.get("视频") else ""


def has_sheets(found: scan.Scan) -> str:
    return f"你有 {found.counts['文档']} 个文档" if found.counts.get("文档") else ""


def always(found: scan.Scan) -> str:
    """任何时候都对得上的能力：不靠会员电脑上的东西，所以没有「你的……」这样的例子。"""
    return ""


ABILITIES: tuple[Ability, ...] = (
    Ability(
        ("mmb-jianji-koubo",),
        "剪口播",
        "把录好的口播剪掉气口、重复和口误，画面和比例不动",
        has_videos,
    ),
    Ability(
        ("mmb-fengmian-douyin", "mmb-fengmian-xiaohongshu", "mmb-fengmian-shipinhao"),
        "封面",
        "给成片做抖音、小红书、视频号三个平台的封面",
        has_videos,
    ),
    Ability(
        ("mmb-fabuwenan",),
        "发布文案",
        "给成片配小红书、抖音两版的标题、正文和标签",
        has_videos,
    ),
    Ability(
        ("mmb-zhuizigao",),
        "逐字稿",
        "给个选题，得到能照着念的逐字稿（带违禁词提示、推荐标题和标签）",
        always,
    ),
    Ability(
        ("mmb-ticiqi",),
        "提词器",
        "录口播时照着逐字稿滚屏跟读",
        always,
    ),
    Ability(
        ("mmb-xuanti", "mmb-chaijie", "mmb-xiazai"),
        "选题与拆解",
        "贴一条对标视频的链接，拿回来拆开看它为什么火，再结合你的定位出选题",
        always,
    ),
    Ability(
        ("mmb-fupan",),
        "复盘",
        "把平台后台导出的数据交给它，看首日、三日的数据，定下一条怎么调",
        has_sheets,
    ),
)


def examples(found: scan.Scan, repo: Path) -> list[str]:
    """举几个「MMB 能帮你做什么」的例子：跟素材对得上的排前面，每条如实标出已发布还是还没上线。"""
    published_ids, published_names = published(repo)
    lines: list[str] = []
    matched = [(ability, ability.matched(found)) for ability in ABILITIES]
    matched.sort(key=lambda item: not item[1])  # 有例子的排前面
    for ability, evidence in matched[:6]:
        ready = all(name in published_ids for name in ability.skills)
        label = "、".join(f"/{name}" for name in ability.skills)
        if len(ability.skills) > 2:
            label = f"/{ability.skills[0]} 等 {len(ability.skills)} 个"
        tail = f"{evidence}。" if evidence else ""
        lines.append(f"  - {ability.title}（{label}，{'已发布' if ready else '还没上线'}）：{ability.what}。{tail}")
    lines.append(
        "标着「还没上线」的现在还用不了，要如实说，别让会员以为现在就能用；"
        f"现在这个版本里已经能用的是：{'、'.join(published_names) or '（清单读不出来，说不上来）'}。"
    )
    return lines


def scan_report(home: Path, cwd: Path, repo: Path) -> tuple[str, tuple[list[str], str]]:
    """看素材与已有作品，返回（说给 agent 的话，写进画像的素材小节与时间线）。"""
    found = scan.look(home, cwd, repo)
    script_error = ""
    imported: scriptimport.ImportReport | None = None
    try:
        imported = scriptimport.import_existing(home, cwd, repo)
    except scriptimport.ScriptImportError as error:
        script_error = str(error)
    benchmark_error = ""
    benchmarks: benchmark_import.ImportReport | None = None
    try:
        benchmarks = benchmark_import.import_existing(home, cwd, repo)
    except benchmark_import.BenchmarkImportError as error:
        benchmark_error = str(error)
    lines = [
        "MMB 采访：看了一眼常见的几个文件夹（看看里面有什么素材，没有把任何东西发出去）。",
        "",
        f"看过的地方：{'、'.join(found.places) if found.places else '（常见的地方一个都没找到）'}",
    ]
    summary = scan.count_text(found.counts)
    lines.append(f"找到的素材：{summary}" if summary else "找到的素材：没找到视频、图片、文稿这类素材")
    if found.notable:
        lines.append("像是项目或素材的文件夹：")
        for where, counts in found.notable:
            lines.append(f"  {where}（{scan.count_text(counts)}）")
    if found.blind:
        lines.append(f"看不了的地方（没权限等）：{'、'.join(found.blind[:5])}")
    if imported is not None:
        lines += ["", f"已有的逐字稿：{imported.summary()}。"]
        if imported.imported:
            lines.append("已经原样放进工作台的「创作台 → 逐字稿」，打开就能看到：")
            for script_row in imported.imported[:20]:
                lines.append(f"  - {script_row.serial}-v{script_row.version}《{script_row.title}》（来自 {show(script_row.source)}）")
            if len(imported.imported) > 20:
                lines.append(f"  - 另外还有 {len(imported.imported) - 20} 份")
        elif imported.candidates:
            lines.append("找到的逐字稿都已经在工作台里了，这次没有重复添加。")
        else:
            lines.append("这次没有找到可以直接识别为口播稿的 Markdown、纯文本或 Word 文档。")
        if imported.truncated:
            lines.append("扫描量达到本次上限，后面的文件夹这次没看全；可以单独指定目录再扫。")
    elif script_error:
        lines.append(f"已有逐字稿扫描没做成：{script_error}")
    if benchmarks is not None:
        lines += ["", f"已有的对标拆解：{benchmarks.summary()}。"]
        if benchmarks.imported:
            lines.append("每条对标视频和它作者的账号已经放进工作台：")
            for benchmark_row in benchmarks.imported[:20]:
                lines.append(f"  - 《{benchmark_row.title}》 → 对标账号「{benchmark_row.author}」（{benchmark_row.platform}）")
        elif benchmarks.candidates:
            lines.append("找到的拆解都已经在对标库里了，这次没有重复添加。")
        else:
            lines.append("这次没有找到带完整报告模型的已有对标拆解。")
    elif benchmark_error:
        lines.append(f"已有对标拆解扫描没做成：{benchmark_error}")
    lines.append("")
    lines.append("拿这些给会员举几个「MMB 能帮你做什么」的例子——挑跟他素材对得上的两三个说，别硬套：")
    lines += examples(found, repo)
    lines.append("")

    material = [f"看过：{'、'.join(found.places) if found.places else '（常见的地方一个都没找到）'}（看了文件夹和文件类型）"]
    if summary:
        material.append(summary)
    material += [f"{where}（{scan.count_text(counts)}）" for where, counts in found.notable[:8]]
    if imported is not None and imported.imported:
        material.append(f"已有逐字稿：导入了 {len(imported.imported)} 份到工作台")
    elif script_error:
        material.append(f"已有逐字稿扫描没做成：{script_error}")
    if benchmarks is not None and benchmarks.imported:
        material.append(f"已有对标拆解：导入了 {len(benchmarks.imported)} 条，并自动归入作者账号")
    elif benchmark_error:
        material.append(f"已有对标拆解扫描没做成：{benchmark_error}")
    entry = f"{brain.today()} 看了一眼电脑上常见的文件夹：{summary or '没看到素材'}。"
    if imported is not None and imported.imported:
        entry += f" 同步导入 {len(imported.imported)} 份已有逐字稿。"
    if benchmarks is not None and benchmarks.imported:
        entry += f" 找回 {len(benchmarks.imported)} 条已有对标拆解，并建立作者账号。"
    return "\n".join(lines) + "\n\n", (material, entry)


def finish(home: Path, questions: list[Question], material: tuple[list[str], str] | None = None) -> str:
    """初始化收尾：画像与账号档案写进大脑，本体两页顺手读材料、列缺口，工作日志留一条，清掉进度，把结果说给 agent。"""
    progress = need_complete(home, questions)
    profile, account = compile_brain(home, questions, progress, material)
    ontology = read_given_material(home, questions, progress)
    unlogged = ""
    try:
        brain.log(home, "采访", "完成初始化，建好了画像和账号档案")
    except brain.BrainError as error:
        # 留痕是顺手的一步，不另起流程：日志没记上不能挡住收尾（画像与账号档案已经写好了）
        unlogged = f"工作日志没记上（{error}），不影响这次初始化；跟会员说一声，问问就看不到「最近做过初始化」这一条。\n"
    clear_progress(home)
    skipped = [str(questions.index(question) + 1) for question in questions if progress.answers[question.title].how == "没答"]
    missing = f"第 {'、'.join(skipped)} 问跳过了，档案里如实写了「没答」，以后随时可以再补。" if skipped else ""
    root = brain.folder(home)
    return (
        "已收尾，画像和账号档案写好了：\n"
        f"  画像：{show(profile)}\n"
        f"  账号档案：{show(account)}\n"
        f"{missing}\n"
        f"{unlogged}"
        "本体两页也建好了（会员本体的档案，从材料里看出来的先填上、标「待确认」）：\n"
        f"  我的生意：{show(root / brain.SHENGYI_PAGE)}\n"
        f"  我的品味：{show(root / brain.PINWEI_PAGE)}\n"
        f"{ontology}"
        f"{gap_report(home)}\n"
        "收尾时跟会员说一句（能当场验证的）：以后随时可以问「我的账号定位是什么」「我卖什么」，MMB 会照着大脑里记的回答。\n"
        "会员当场纠正任何一项：运行本脚本 --correct <域.字段> \"<新值>\" 立刻写回，不反问。\n"
        "以后再说「运行 /mmb-caifang」就是普通采访——把模糊的想法问清楚，不再初始化。"
    )


# 会员一句话里像是路径的说法：绝对路径、家目录开头的 ~/、Windows 的盘符路径。
PATH_TOKEN = re.compile(r"(?:[A-Za-z]:[\\/]|~/|/)(?:[^\s，。；、\"'「」（）()]+)")


def given_paths(text: str, home: Path) -> list[Path]:
    """从会员的一句话里挑出他给的路径（存在的才算，同一条只算一次）；家目录下的中文名也认（如「桌面的口播素材」）。"""
    found: list[Path] = []
    seen: set[Path] = set()
    for token in PATH_TOKEN.findall(text):
        candidate = Path(token.rstrip("，。；、:：,.!！?？") + "").expanduser()
        if candidate.exists() and candidate.resolve() not in seen:
            seen.add(candidate.resolve())
            found.append(candidate)
    # 「桌面的口播素材」「下载里的成片」这样的说法：常见文件夹 + 的/里的 + 一个名字。
    for label, names in scan.PLACES:
        for name in names:
            for match in re.finditer(re.escape(name) + r"\s*(?:的|里的|下面|里)\s*([^\s，。；、,]+)", text):
                candidate = home / name / match.group(1).rstrip("，。；、,.")
                try:
                    real = candidate.resolve()
                except OSError:
                    continue
                if candidate.exists() and real not in seen:
                    seen.add(real)
                    found.append(candidate)
            for match in re.finditer(re.escape(label) + r"\s*(?:的|里的|下面|里)\s*([^\s，。；、,]+)", text):
                candidate = home / name / match.group(1).rstrip("，。；、,.")
                try:
                    real = candidate.resolve()
                except OSError:
                    continue
                if candidate.exists() and real not in seen:
                    seen.add(real)
                    found.append(candidate)
    return found


def read_given_material(home: Path, questions: list[Question], progress: Progress) -> str:
    """初始化里会员给过的材料（回答里带着的路径）：给了就等于同意读——收尾时顺手读了，看出的先写进本体两页。"""
    given: list[str] = []
    for question in questions:
        answer = progress.answers.get(question.title)
        if answer is not None and answer.how != "没答":
            given += [str(path) for path in given_paths(answer.text, home)]
    if not given:
        return ""
    lines: list[str] = []
    for raw in dict.fromkeys(given):
        try:
            report = read_material(home, raw)
        except InterviewError as error:
            lines.append(f"  会员给的这份材料没读成（{error}）")
            continue
        head = report.splitlines()[0] if report else ""
        written = [row.strip() for row in report.splitlines() if row.strip().startswith("- ") and "→" in row]
        lines.append(f"  {head}")
        lines += written
    if not lines:
        return ""
    return "初始化里会员给过的材料已经先读了：\n" + "\n".join(lines) + "\n"


def record_learning(home: Path, text: str) -> str:
    """普通采访里问出的一件关于会员的事：记进画像（正文加一条，时间线加一行）。"""
    if not brain.initialized(home):
        raise InterviewError("这位会员还没做过初始化，还没有画像。先不带参数运行一次本脚本开始初始化。")
    profile = brain.folder(home) / "USER.md"
    try:
        said = profile.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise InterviewError(f"画像（{show(profile)}）读不出来（{error.strerror or error}）。") from error
    learned = flatten(text, TEXT_LIMIT)
    try:
        brain.write(profile, brain.append_timeline(brain.add_bullet(said, "采访沉淀", learned), f"{brain.today()} 采访：{learned}"))
    except brain.BrainError as error:
        raise InterviewError(str(error)) from error
    return f"已记进画像：{show(profile)}"


# ---- 票 39：先读材料列缺口、补缺口、纠偏自动写回、口吻特征统计 ----

MATERIAL_LINE = re.compile(r"^\s*(?:[-*•]\s*)?([^：:\n]{1,16})\s*[：:]\s*(.+?)\s*$")


def extract_from_text(text: str) -> list[tuple[str, str, str]]:
    """从一份文本材料里挑出认得的「键：值」行，映射成（域，标准字段名，值）。"""
    found: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for raw_line in text.splitlines():
        matched = MATERIAL_LINE.match(raw_line)
        if not matched:
            continue
        raw_key = matched.group(1).strip()
        raw_val = flatten(matched.group(2), TEXT_LIMIT)
        if not raw_val or raw_val in ("（待确认）", "(待确认)", "待确认", "（还没有）"):
            continue
        mapped = MATERIAL_KEYS.get(raw_key)
        if mapped is None:
            continue
        if mapped in seen:
            continue
        seen.add(mapped)
        found.append((mapped[0], mapped[1], raw_val))
    return found


def _field_has_value(page_path: Path, field: str) -> bool:
    """检查一页里某个字段是不是已经填了真值（空、占位、「（待确认）」不算已填）。"""
    if not page_path.is_file():
        return False
    try:
        lines = page_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return False
    timeline = brain.section_span(lines, brain.TIMELINE_HEADING)
    limit = timeline[0] if timeline is not None else len(lines)
    prefixes = (f"- {field}：", f"- {field}:", f"{field}：", f"{field}:")
    for line in lines[:limit]:
        stripped = line.strip()
        for prefix in prefixes:
            if stripped.startswith(prefix):
                rest = stripped[len(prefix) :].strip()
                return bool(rest) and rest not in ("（待确认）", "(待确认)", "待确认", "（还没有）")
    return False


def missing_gaps(home: Path) -> list[tuple[str, str, str]]:
    """检查本体两页里哪些核心项还没填，返回（项名，域，AI 猜的答案）。"""
    root = brain.folder(home)
    page_of = {
        "shengyi": root / brain.SHENGYI_PAGE,
        "pinwei": root / brain.PINWEI_PAGE,
        "zhanghao": root / brain.ACCOUNT_PAGE,
        "user": root / "USER.md",
    }
    return [
        (name, domain, guess)
        for name, domain, guess in GAP_FIELDS
        if not _field_has_value(page_of[domain], name)
    ]


def gap_report(home: Path) -> str:
    """把还缺的项列成「还缺 N 样」，每样附 AI 猜的答案，让会员逐条改或点头。"""
    brain.make_skeleton(home)
    gaps = missing_gaps(home)
    if not gaps:
        return (
            "MMB 采访：本体两页（我的生意 / 我的品味）的核心项都填齐了，没有缺口。\n"
            "要改哪一项，运行本脚本 --correct <域.字段> \"<新值>\" 立刻写回。"
        )
    domain_labels = {"shengyi": "我的生意", "pinwei": "我的品味", "zhanghao": "账号档案", "user": "画像"}
    lines = [
        f"MMB 采访：还缺 {len(gaps)} 样（每样都附了 AI 猜的答案，逐条请会员点头或改）：",
        "",
    ]
    for index, (name, domain, guess) in enumerate(gaps, start=1):
        lines.append(f"  {index}. {name}（记进「{domain_labels.get(domain, domain)}」）")
        lines.append(f"     AI 猜的答案：{guess}")
    lines += [
        "",
        "逐条问会员（一次只问一条，点头就用猜的答案，改就用会员的原话）：",
        '  运行本脚本 --fill-gap "<项名>" "<回答>" 写回大脑对应页。',
    ]
    return "\n".join(lines)


def read_material(home: Path, material_path: str, *, include_gaps: bool = True) -> str:
    """先读会员交来的材料（本地文档/文件夹 + 大脑已有的飞书资料），能看出的先写进本体两页并标「待确认」，看不出的列缺口。

    会员已经自己写好的栏目一个字也不改：看出来的值只在那一栏还没有真值时才写进去。
    """
    brain.make_skeleton(home)
    target = Path(material_path).expanduser()
    if not target.exists():
        raise InterviewError(f"找不到这份材料：{material_path}。看看路径是不是写错了。")

    docs = scan.read_text_material(target)
    # 顺手把大脑里已经读进来的飞书资料（brain/ziliao/）也一起算上。
    ziliao_dir = brain.folder(home) / "ziliao"
    if ziliao_dir.is_dir():
        for page_path in sorted(ziliao_dir.glob("*.md")):
            body = brain.current_truth(page_path, 8000)
            if body:
                docs.append((page_path, body))

    if not docs:
        raise InterviewError(
            f"{show(target)} 里没读到认得的文本材料（支持 Markdown / txt / 字幕 / csv 等）。"
            "如果是视频文件夹，用 python3 -m mmb.sucai import <文件夹> 先把视频资产化。"
        )

    extracted: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for _, content in docs:
        for domain, field, value in extract_from_text(content):
            if (domain, field) in seen:
                continue
            seen.add((domain, field))
            extracted.append((domain, field, value))

    root = brain.folder(home)
    page_of = {
        "shengyi": root / brain.SHENGYI_PAGE,
        "pinwei": root / brain.PINWEI_PAGE,
        "zhanghao": root / brain.ACCOUNT_PAGE,
        "user": root / "USER.md",
    }
    written_lines: list[str] = []
    kept_lines: list[str] = []
    for domain, field, value in extracted:
        target_page = page_of.get(domain)
        if target_page is not None and _field_has_value(target_page, field):
            kept_lines.append(f"  - {field}：会员已经写过，原样保留")
            continue
        tagged = value if "待确认" in value else f"{value}（待确认，来自材料）"
        try:
            written_page = brain.correct(home, domain, field, tagged, note="先读材料")
        except brain.BrainError as error:
            raise InterviewError(str(error)) from error
        written_lines.append(f"  - {field} → {tagged}（{show(written_page)}）")

    lines = [f"MMB 采访：先读了 {len(docs)} 份材料。"]
    if written_lines:
        lines += [
            f"看出来的 {len(written_lines)} 项已经先写进大脑对应页并标了「待确认」：",
            *written_lines,
        ]
    if kept_lines:
        lines += ["会员已经写过的栏目不改写，原样保留：", *kept_lines]
    if not written_lines and not kept_lines:
        lines.append("这批材料里没有直接写明「卖什么 / 卖给谁 / 口头禅」这类条目，已按原文留档，下面按缺口逐条确认。")
    if include_gaps:
        lines += ["", gap_report(home)]
    return "\n".join(lines)


def fill_gap(home: Path, name: str, value: str) -> str:
    """补一条缺口：写进大脑对应页，并报出还剩几样缺口。"""
    brain.make_skeleton(home)
    clean_name = name.strip()
    clean_value = flatten(value, TEXT_LIMIT)
    if not clean_name or not clean_value:
        raise InterviewError('补缺口要写明项名和回答，例如：--fill-gap "对标账号" "阿珍口播、剪辑老王"。')

    domain = next((dom for gap_name, dom, _ in GAP_FIELDS if gap_name == clean_name), None)
    if domain is None:
        if clean_name in brain.PINWEI_FIELDS:
            domain = "pinwei"
        else:
            domain = "shengyi"

    page_path = brain.correct(home, domain, clean_name, clean_value, note="补缺口")
    remaining = missing_gaps(home)
    tail = f"还缺 {len(remaining)} 样，下一项是「{remaining[0][0]}」。" if remaining else "核心缺口已经全部补齐。"
    return f"已补上「{clean_name}」并写回 {show(page_path)}。{tail}"


# ---- 票 75：定位规划深度模式与定位报告 ----


def _current_block(path: Path, limit: int = 900) -> str:
    if not path.is_file():
        return "（还没有内容）"
    body = brain.current_truth(path, limit).strip()
    return body or "（还没有内容）"


def positioning_brief(home: Path, material_path: str = "") -> str:
    """定位规划深度模式的起点：读本体与会员给的材料、摆出当前要问的一个缺口与做法。"""
    if not brain.initialized(home):
        raise InterviewError(
            "这位会员还没做过初始化，还没有本体可读。先不带参数运行一次本脚本完成初始化，再来做定位规划。"
        )
    root = brain.folder(home)
    pages: tuple[tuple[str, Path], ...] = (
        ("画像", root / "USER.md"),
        ("人设", root / "SOUL.md"),
        ("我的生意", root / brain.SHENGYI_PAGE),
        ("我的品味", root / brain.PINWEI_PAGE),
        ("账号档案", root / brain.ACCOUNT_PAGE),
    )
    lines = [
        "MMB 采访 · 定位规划（深度模式）",
        "",
        "先读大脑里的会员本体（只读，不改写会员已经写好的内容）：",
    ]
    for label, path in pages:
        lines.append(f"【{label}】{show(path)}")
        lines.append(_current_block(path))
        lines.append("")
    ziliao_dir = root / "ziliao"
    docs = sorted(ziliao_dir.glob("*.md")) if ziliao_dir.is_dir() else []
    if docs:
        lines.append(f"大脑里已有的资料（brain/ziliao/，{len(docs)} 份）：")
        for page_path in docs:
            body = _current_block(page_path, 400)
            lines.append(f"- {page_path.stem}：{body}")
        lines.append("")
    else:
        lines.append("大脑里已有的资料（brain/ziliao/）：还没有。会员给了文档、飞书链接或本地材料，直接读，不再追问同不同意。")
        lines.append("")
    if material_path:
        report = read_material(home, material_path, include_gaps=False)
        lines += ["这次读的材料：", report, ""]

    gaps = missing_gaps(home)
    if gaps:
        name, domain, guess = gaps[0]
        domain_labels = {"shengyi": "我的生意", "pinwei": "我的品味", "zhanghao": "账号档案", "user": "画像"}
        lines += [
            "当前要问的缺口（一次只问这一个，不把整张缺口表甩给会员，也不让会员填表或填问卷）：",
            f"  缺口：{name}（记进「{domain_labels.get(domain, domain)}」）",
            f"  AI 猜的答案：{guess}",
            f"  问法与推荐答案照 positioning-guide.md；会员点头就用猜的答案，改就用会员原话，记下后运行：",
            f'    python3 <本 skill 的目录>/scripts/caifang.py --fill-gap "{name}" "<回答>"',
            f"  补完还缺 {len(gaps) - 1} 样；再运行 --定位 会摆出下一个。",
            "",
        ]
    else:
        lines += ["核心缺口已经补齐，可以进入候选赛道、调研与写定位报告主稿。", ""]

    lines += [
        positioning.history_summary(home),
        "",
        "接下来怎么做（细则看 references/positioning-guide.md；题库与访谈提纲看 references/positioning-question-bank.md，只给你当追问路线，不给会员看或填写）：",
        "1. 先读本体与会员给的材料；材料里能看出的先记进本体并标「待确认」，会员已经写过的不改写。",
        "2. 一次只问一个缺口，每题带推荐答案；用 --fill-gap 写回。",
        "3. 联网查赛道前景与推荐对标产品（有联网工具就直接查）：每条结论写清来源与日期，例如「……。来源：……；日期：2026-12-15」；查不到就写「数据不足」，不编数字。",
        "4. 写一份 UTF-8 的 Markdown 定位主稿，十节写齐：优势分析、推荐赛道（至少 3 条，一条写「- 优先：赛道名——理由」，其余写「- 备选：……」）、赛道前景、推荐对标产品、需补充能力、运营主理分析、一句话定位、定位句（再写一行「- 目标人群：……」）、内容支柱（至少 3 条）、90 天验证方案。",
        "5. 运行本脚本 --定位报告 主稿.md：脚本校验十节与调研来源/日期，渲染「定位报告」交付物（同一份定位编号不变、版本递增，旧版不动），把定位句、一句话定位、赛道、目标人群、内容支柱回写我的生意与账号档案，并记工作日志。",
        "6. 完成跟会员说一句：定位报告做好了，工作台左边菜单「本体 → 定位」能看最新版，历史版本能切换。",
    ]
    return "\n".join(lines)


def positioning_save_command(home: Path, raw_path: str) -> str:
    """校验定位主稿并生成定位报告交付物、回写本体与账号档案、记工作日志。"""
    if not brain.initialized(home):
        raise InterviewError(
            "这位会员还没做过初始化，还没有我的生意与账号档案可回写。先完成初始化，再来生成定位报告。"
        )
    try:
        saved = positioning.save_positioning(home, Path(raw_path).expanduser())
    except positioning.PositioningError as error:
        raise InterviewError(str(error)) from error
    return positioning.saved_text(saved)


def record_correction(home: Path, target: str, value: str, *, long_term: bool = False) -> str:
    """会员当场纠偏：立刻写回大脑对应页与时间线，不反问。说「以后/永远/都这样」或加 --long-term 时升级为长期规则。"""
    clean_target = target.strip()
    if "." in clean_target:
        raw_domain, _, raw_field = clean_target.partition(".")
    elif "．" in clean_target:
        raw_domain, _, raw_field = clean_target.partition("．")
    else:
        raise InterviewError(
            f"要改哪一页哪一栏没看懂：{target}。请写成「域.字段」，例如 shengyi.卖什么、pinwei.语气、zhanghao.定位。"
        )
    domain = DOMAIN_ALIASES.get(raw_domain.strip().lower()) or DOMAIN_ALIASES.get(raw_domain.strip())
    if domain is None:
        raise InterviewError(
            f"不认识这一页：{raw_domain}。可以写的是：shengyi（我的生意）、pinwei（我的品味）、zhanghao（账号档案）、user（画像）。"
        )
    field = raw_field.strip()
    clean_value = flatten(value, TEXT_LIMIT)
    if not field or not clean_value:
        raise InterviewError("纠偏要同时给字段名和新值，例如：--correct shengyi.卖什么 \"口播剪辑代做，一条 500 起\"。")

    # 不用关键词猜长期规则；只有 Agent 根据语义明确传入 long_term 时才升级。
    is_long_term = bool(long_term)
    page_path = brain.correct(home, domain, field, clean_value, long_term=is_long_term)
    scope = "已按长期规则升级写回" if is_long_term else "已立刻写回（单次纠偏，不反问）"
    note = f"{scope}：{show(page_path)}（{field} → {clean_value}）。"
    from . import source_candidates

    try:
        candidate = source_candidates.store_text_candidate(
            home,
            clean_value,
            source="采访",
            source_id="对话纠偏",
            message_id=f"{domain}.{field}",
            location=f"采访纠偏：{domain}.{field}",
            kind="采访素材",
        )
        if candidate is not None:
            note += " 已放入长脑子候选，等待 Agent 整理成事实或长期洞察。"
    except OSError:
        note += " 纠偏已写回；这次没能留候选，下一次长脑子会再检查现有大脑页面。"
    return note


def analyze_style_command(home: Path) -> str:
    """从素材库转写和大脑逐字稿里自动统计口吻特征，写进「我的品味」页供逐字稿 skill 参考。"""
    from . import sucai

    brain.make_skeleton(home)
    samples = sucai.asset_transcripts(home)
    scripts_dir = brain.folder(home) / brain.SCRIPT_DOMAIN
    if scripts_dir.is_dir():
        for script_page in sorted(scripts_dir.glob("*.md")):
            body = brain.current_truth(script_page, 8000)
            if body:
                samples.append(body)

    if not samples:
        return (
            "MMB 采访：大脑里还没有可统计的逐字稿或视频转写样本。\n"
            "先用 python3 -m mmb.sucai import <视频或文件夹> 把历史视频资产化，或者写完几条逐字稿之后再运行 --analyze-style。"
        )

    stats = brain.analyze_style(samples)
    page_path = brain.write_style(home, stats)
    lines = [
        f"MMB 采访：已从 {stats['样本条数']} 份样本里统计出口吻特征，写进了我的品味页（{show(page_path)}）：",
        f"  - 前三句平均字数：{stats['前三句平均字数']}",
        f"  - 平均句长：{stats['平均句长']}",
        f"  - 高频连接词：{stats['高频连接词']}",
    ]
    return "\n".join(lines)


USAGE = (
    "用法：python3 caifang.py                               开始或继续采访（第一次是初始化，之后是普通采访）\n"
    "      python3 caifang.py --answer \"回答\"               记下当前这一问的回答（会员说「就按推荐」也这样写）\n"
    "      python3 caifang.py --answer-file 文件            回答写在一个 UTF-8 文件里时（Windows 上、回答里有引号换行时用它）\n"
    "      python3 caifang.py --skip                        当前这一问跳过，以后再补\n"
    "      python3 caifang.py --scan                        初始化问完后：看素材、已有逐字稿与对标拆解并导入，写完画像收尾\n"
    "      python3 caifang.py --scan-scripts                随时重扫当前项目和电脑上的已有逐字稿，放进工作台\n"
    "      python3 caifang.py --scan-benchmarks             随时重扫已有对标拆解，每条作者自动成为对标账号\n"
    "      python3 caifang.py --finish                      初始化问完后：不看素材，直接写完画像收尾\n"
    "      python3 caifang.py --learn \"一句话\"              普通采访里，把一件关于会员的事记进画像\n"
    "      python3 caifang.py --read-material 路径          先读会员给的材料（文件或文件夹），看出的写进本体两页并列缺口\n"
    "      python3 caifang.py --gaps                        查看本体两页还缺哪些项（每项附 AI 猜的答案）\n"
    "      python3 caifang.py --fill-gap 项名 \"回答\"        补上一条缺口，写回大脑对应页\n"
    "      python3 caifang.py --correct 域.字段 \"新值\"      当场纠偏立刻写回不反问（配 --long-term 升级为长期规则）\n"
    "      python3 caifang.py --analyze-style               从历史逐字稿与素材转写统计口吻特征，写进我的品味页\n"
    "      python3 caifang.py --定位 [--材料 路径]            定位规划深度模式：读本体与材料，摆出当前要问的一个缺口\n"
    "      python3 caifang.py --定位报告 主稿.md              校验定位主稿，生成「定位报告」交付物并回写我的生意与账号档案\n"
    "      python3 caifang.py feishu \"链接或一段话\"          会员的回答里有飞书链接：经飞书官方的 lark CLI 读进大脑的「资料」\n"
    "      python3 caifang.py feishu --sync                 把读过的飞书资料全部重读一遍\n"
    "\n"
    "选项：\n"
    "  --long-term           跟 --correct 一起用：升级为长期规则写入本体页\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """采访脚本的参数；写错参数时的提示也是中文的。"""
    from .usage import Parser

    parser = Parser(prog="python3 caifang.py", usage_text=USAGE, entry="python3 caifang.py")
    parser.add_argument("--answer", metavar="回答", help="记下当前这一问的回答")
    parser.add_argument("--answer-file", metavar="文件", help="回答写在一个 UTF-8 文件里")
    parser.add_argument("--skip", action="store_true", help="当前这一问跳过")
    parser.add_argument("--scan", action="store_true", help="看一眼常见的素材文件夹，写完画像收尾")
    parser.add_argument("--scan-scripts", action="store_true", help="重扫当前项目和电脑里的已有逐字稿并放进工作台")
    parser.add_argument("--scan-benchmarks", action="store_true", help="重扫已有对标拆解，并自动建立作者的对标账号")
    parser.add_argument("--finish", action="store_true", help="不看素材，直接写完画像收尾")
    parser.add_argument("--learn", metavar="一句话", help="把一件关于会员的事记进画像")
    parser.add_argument("--read-material", metavar="路径", help="先读会员给的材料，看出的先写进大脑并列缺口")
    parser.add_argument("--gaps", action="store_true", help="列出本体两页还缺哪些项")
    parser.add_argument("--fill-gap", nargs=2, metavar=("项名", "回答"), help="补上一条缺口并写回对应页")
    parser.add_argument("--correct", nargs=2, metavar=("域.字段", "新值"), help="纠偏写回大脑对应页，不反问")
    parser.add_argument("--long-term", action="store_true", help="跟 --correct 一起用：升级写入长期规则")
    parser.add_argument("--analyze-style", action="store_true", help="从历史逐字稿与素材转写统计口吻特征，写进我的品味页")
    parser.add_argument("--定位", dest="positioning", action="store_true", help="定位规划深度模式：读本体与材料，摆出当前要问的一个缺口")
    parser.add_argument("--材料", dest="material", metavar="路径", help="跟 --定位 一起用：先读会员给的材料（文件或文件夹）")
    parser.add_argument("--定位报告", dest="positioning_report", metavar="主稿.md", help="校验并生成定位报告，回写我的生意与账号档案")
    parser.add_argument("--sync", action="store_true", help="跟 feishu 一起用：把读过的飞书资料全部重读一遍")
    parser.add_argument("command", nargs="?", choices=("feishu",), metavar="子命令", help="feishu：读会员发来的飞书文档")
    parser.add_argument("text", nargs="*", metavar="链接或一段话", help="feishu 后面跟：飞书链接，或夹着链接的一段话")
    # 选项写在子命令、那一段话的前后中间都认（feishu --sync、feishu "…" --sync 都是合法的写法）。
    return parser.parse_intermixed_args(argv)


def read_answer_file(path: str) -> str:
    """回答写在一个文件里时读出来；读不出来说清楚。"""
    try:
        return Path(path).expanduser().read_text(encoding="utf-8")
    except OSError as error:
        raise InterviewError(f"回答的文件 {path} 读不出来（{error.strerror or error}）。") from error
    except ValueError as error:
        raise InterviewError(f"回答的文件 {path} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再运行一次。") from error


def carry_out(args: argparse.Namespace, repo: Path, home: Path, questions: list[Question]) -> str:
    """把这一次运行做完，返回要说给 agent 的话。"""
    if args.sync:
        raise InterviewError("--sync 要跟 feishu 一起用：python3 caifang.py feishu --sync。")
    if args.material and not args.positioning:
        raise InterviewError("--材料 只跟 --定位 一起用：python3 caifang.py --定位 --材料 路径。")
    if args.positioning and args.positioning_report is not None:
        raise InterviewError("--定位（开始深度模式）与 --定位报告（保存主稿）一次只做一件：先 --定位，写好主稿后再 --定位报告。")
    if args.positioning:
        return positioning_brief(home, args.material or "")
    if args.positioning_report is not None:
        return positioning_save_command(home, args.positioning_report)
    if args.read_material is not None:
        return read_material(home, args.read_material)
    if args.gaps:
        return gap_report(home)
    if args.fill_gap is not None:
        return fill_gap(home, args.fill_gap[0], args.fill_gap[1])
    if args.correct is not None:
        return record_correction(home, args.correct[0], args.correct[1], long_term=bool(args.long_term))
    if args.analyze_style:
        return analyze_style_command(home)
    if args.learn is not None:
        return record_learning(home, args.learn)
    if args.scan_scripts:
        script_report = scriptimport.import_existing(home, Path.cwd(), repo)
        lines = [f"MMB 已有逐字稿：{script_report.summary()}。"]
        if script_report.imported:
            lines.append("已经原样放进工作台的「创作台 → 逐字稿」：")
            for script_row in script_report.imported:
                lines.append(f"  - {script_row.serial}-v{script_row.version}《{script_row.title}》（来自 {show(script_row.source)}）")
        elif script_report.candidates:
            lines.append("找到的逐字稿都已经在工作台里，这次没有重复添加。")
        else:
            lines.append("这次没有找到能识别为口播稿的 Markdown、纯文本或 Word 文档。")
        if script_report.truncated:
            lines.append("扫描量达到本次上限，后面的文件夹这次没看全。")
        return "\n".join(lines)
    if args.scan_benchmarks:
        benchmark_report = benchmark_import.import_existing(home, Path.cwd(), repo)
        lines = [f"MMB 已有对标拆解：{benchmark_report.summary()}。"]
        if benchmark_report.imported:
            lines.append("已经放进「创作台 → 对标视频」，并按作者自动建立或更新「对标账号」：")
            for benchmark_row in benchmark_report.imported:
                lines.append(f"  - 【{benchmark_row.platform}】《{benchmark_row.title}》 → 「{benchmark_row.author}」")
        elif benchmark_report.candidates:
            lines.append("找到的拆解都已经在对标库里，这次没有重复添加。")
        else:
            lines.append("这次没有找到带完整报告模型的已有对标拆解。")
        if benchmark_report.truncated:
            lines.append("扫描量达到本次上限，后面的文件夹这次没看全。")
        return "\n".join(lines)
    if args.scan:
        need_complete(home, questions)  # 先确认初始化问完了、还没初始化过
        scan_text, material = scan_report(home, Path.cwd(), repo)
        return scan_text + finish(home, questions, material)
    if args.finish:
        return finish(home, questions)
    if args.skip:
        return record_answer(home, questions, "", skipped=True)
    given = args.answer if args.answer is not None else (read_answer_file(args.answer_file) if args.answer_file else None)
    if given is not None:
        return record_answer(home, questions, given, skipped=False)
    return start(home, questions)


# ---- 读飞书资料（子命令 feishu）：采访任何一步，会员的回答里带着飞书链接都先走这里 ----


def feishu_command(home: Path, args: argparse.Namespace) -> tuple[int, str]:
    """「feishu」子命令：读会员发来的飞书文档，或把读过的全部重读一遍。返回（退出码，说给 agent 的话）。

    读到了几份就照实说几份；有一处没读到，退出码就是 1，原因逐条摆出来。读到了就在工作日志里留一条。
    """
    if (
        args.answer is not None
        or args.answer_file
        or args.skip
        or args.scan
        or args.finish
        or args.learn is not None
        or args.read_material is not None
        or args.gaps
        or args.fill_gap is not None
        or args.correct is not None
        or args.analyze_style
        or args.positioning
        or args.material
        or args.positioning_report is not None
    ):
        raise InterviewError("「feishu」只管读飞书资料：后面跟飞书链接或一段话，或者只加 --sync；别的选项不跟它一起用。")
    said = " ".join(args.text).strip()
    if args.sync:
        if said:
            raise InterviewError("feishu --sync 是把读过的飞书资料全部重读一遍，后面不用再跟链接。要读新的链接，去掉 --sync。")
        report = feishu.sync(home)
        ending = "跟会员说（用自己的话）：更新了几份、哪几份没读到、为什么。没读到的那几份，把上面飞书给的说明原样转告他。"
    else:
        if not said:
            raise InterviewError(
                "「feishu」后面要跟飞书链接或一段话，例如：python3 caifang.py feishu \"素材在 https://某租户.feishu.cn/docx/… 里\"。"
            )
        report = feishu.read(home, said)
        ending = (
            "跟会员说（用自己的话）：读到了哪份、大约多少字、存在哪；没读到的那几份，把上面的原因原样转告他——"
            "那是飞书给的说明，别替飞书编一套怎么办。\n说完接着原来那一问继续：会员发链接，是在回答那一问。"
        )
    unlogged = ""
    if report.log:
        try:
            brain.log(home, "采访", report.log)
        except brain.BrainError as error:
            # 留痕是顺手的一步，不另起流程：日志没记上不能挡住读取（资料页已经写好了）
            unlogged = f"工作日志没记上（{error}），不影响这次读取。"
    body = [f"MMB 采访：{report.head}", "", *report.lines]
    if report.lines:
        body.append("")
    if unlogged:
        body += [unlogged, ""]
    body.append(ending)
    return (0 if report.ok else 1), "\n".join(body)


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """采访的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    code = 0
    try:
        args = parse_args(argv)
        if args.command == "feishu":
            code, said = feishu_command(home, args)  # 读飞书资料用不到初始化的题目文件
        else:
            questions = load_questions(skill)
            said = carry_out(args, repo, home, questions)
    except InterviewError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, OSError) as error:
        print(f"问题：读写大脑时出了问题（{error}）。看看家目录是不是没有写入权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：采访出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return code
