"""采访：会员装好 MMB 后第一次运行，走初始化（账号在哪、你是谁、素材在哪）；问完看一眼电脑上已有的素材，产出写进大脑。

之后再运行是普通采访——把一个模糊的想法问清楚，不再初始化。会员说的话不离开他的电脑：
不联网、不上传；扫描只看文件夹名和文件类型，不读文件内容。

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

from . import brain, scan
from .links import show
from .manifest import published
from .text import flatten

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
        lines = path.read_text(encoding="utf-8").splitlines()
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
            "没想法就说「就按推荐」，答不上来就说「跳过」。他说的都只存在他自己电脑上，不会发出去。\n\n"
            + question_block(questions, progress)
        )
    if progress.next_up(questions) is None:
        return "MMB 采访：初始化已经问完了，还没收尾。\n" + wrap_up_block()
    return "MMB 采访：初始化，中途接着问。\n" + note + "\n" + question_block(questions, progress)


def wrap_up_block() -> str:
    """初始化问完之后的两条路：看一眼素材再收尾，或直接收尾。"""
    return (
        "跟会员说一声：「接下来我看一眼你电脑上桌面、文稿、下载这几个常见文件夹的名字和文件类型"
        "（只看名字，不读任何文件的内容，也不往外传），好告诉你这个包能帮你做什么。」\n"
        "会员没有异议：运行本脚本 --scan，看完自动收尾。\n"
        "会员不愿意：运行本脚本 --finish，不看直接收尾。"
    )


def normal(home: Path) -> str:
    """已经初始化过了：普通采访，把一个模糊的想法问清楚，不再初始化。"""
    root = brain.folder(home)
    return (
        "MMB 采访：这位会员已经做过首次初始化，这次是普通采访——把一个模糊的想法问清楚，不再初始化。\n"
        f"大脑：{show(root)}。\n\n"
        f"画像（{show(root / 'USER.md')}）：\n\n{brain.current_truth(root / 'USER.md', 1500)}\n\n"
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）：\n\n{brain.current_truth(root / brain.ACCOUNT_PAGE, 1000)}\n\n"
        "接下来（照 SKILL.md「普通采访」一节）：一次只问一个问题，问到能动手为止。\n"
        "会员说清了一件关于他自己的事（偏好、习惯、禁忌、想先解决的事）：运行本脚本 --learn \"<一句话>\"，记进画像。"
    )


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
        old = path.read_text(encoding="utf-8", errors="replace")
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
        bullets.insert(0, f"平台：{platform}（从主页认出来的）")
        if "://" not in homepage:
            fields["主页"] = f"{homepage}（没给主页链接）"
            bullets = [f"主页：{fields['主页']}" if bullet.startswith("主页：") else bullet for bullet in bullets]

    # 自我介绍既是口播的开场，也是 MMB 对定位的理解：账号档案里也放一份。
    intro = next(
        (progress.answers[question.title].text for question in answered if question.page == "画像" and question.field == "自我介绍"),
        "",
    )
    if intro:
        fields["定位"] = intro
        bullets.append(f"定位：{intro}（从自我介绍里来）")

    # 没问的默认值：倍速固定 1.1（口播账号常用的紧凑节奏），以后会员要改再说。
    fields["默认倍速"] = "1.1"
    bullets.append("默认倍速：1.1（默认值，初始化时没问）")
    fields["更新"] = today

    unanswered = [
        f"{question.field}（初始化时跳过了，以后问会员补上）"
        for question in skipped
        if question.page == "账号档案"
    ]
    if not platform:
        unanswered.insert(0, "平台（主页没答，初始化时认不出来，以后问会员补上）")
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
        "MMB 对这位会员的了解：采访问出来的、平时纠正出来的，都记在这里，会员随时可以改。SOUL.md 是会员自己写的，MMB 只读、不改。",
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
    """看一眼素材，返回（说给 agent 的话，写进画像的素材小节与时间线）。"""
    found = scan.look(home, cwd, repo)
    lines = [
        "MMB 采访：看了一眼常见的几个文件夹（只看了文件夹名和文件类型，没有读任何文件的内容，也没有把任何东西发出去）。",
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
    lines.append("")
    lines.append("拿这些给会员举几个「MMB 能帮你做什么」的例子——挑跟他素材对得上的两三个说，别硬套：")
    lines += examples(found, repo)
    lines.append("")

    material = [f"看过：{'、'.join(found.places) if found.places else '（常见的地方一个都没找到）'}（只看了文件夹名和文件类型，没读内容）"]
    if summary:
        material.append(summary)
    material += [f"{where}（{scan.count_text(counts)}）" for where, counts in found.notable[:8]]
    entry = f"{brain.today()} 看了一眼电脑上常见的文件夹：{summary or '没看到素材'}。"
    return "\n".join(lines) + "\n\n", (material, entry)


def finish(home: Path, questions: list[Question], material: tuple[list[str], str] | None = None) -> str:
    """初始化收尾：画像与账号档案写进大脑，工作日志留一条，清掉进度，把结果说给 agent。"""
    progress = need_complete(home, questions)
    profile, account = compile_brain(home, questions, progress, material)
    unlogged = ""
    try:
        brain.log(home, "采访", "完成初始化，建好了画像和账号档案")
    except brain.BrainError as error:
        # 留痕是顺手的一步，不另起流程：日志没记上不能挡住收尾（画像与账号档案已经写好了）
        unlogged = f"工作日志没记上（{error}），不影响这次初始化；跟会员说一声，问问就看不到「最近做过初始化」这一条。\n"
    clear_progress(home)
    skipped = [str(questions.index(question) + 1) for question in questions if progress.answers[question.title].how == "没答"]
    missing = f"第 {'、'.join(skipped)} 问跳过了，档案里如实写了「没答」，以后随时可以再补。" if skipped else ""
    return (
        "已收尾，画像和账号档案写好了：\n"
        f"  画像：{show(profile)}\n"
        f"  账号档案：{show(account)}\n"
        f"{missing}\n"
        f"{unlogged}"
        "收尾时跟会员说一句（能当场验证的）：以后随时可以问「我的账号定位是什么」，MMB 会照着大脑里记的回答。\n"
        "以后再说「运行 /mmb-caifang」就是普通采访——把模糊的想法问清楚，不再初始化。"
    )


def record_learning(home: Path, text: str) -> str:
    """普通采访里问出的一件关于会员的事：记进画像（正文加一条，时间线加一行）。"""
    if not brain.initialized(home):
        raise InterviewError("这位会员还没做过初始化，还没有画像。先不带参数运行一次本脚本开始初始化。")
    profile = brain.folder(home) / "USER.md"
    try:
        said = profile.read_text(encoding="utf-8")
    except OSError as error:
        raise InterviewError(f"画像（{show(profile)}）读不出来（{error.strerror or error}）。") from error
    learned = flatten(text, TEXT_LIMIT)
    try:
        brain.write(profile, brain.append_timeline(brain.add_bullet(said, "采访沉淀", learned), f"{brain.today()} 采访：{learned}"))
    except brain.BrainError as error:
        raise InterviewError(str(error)) from error
    return f"已记进画像：{show(profile)}"


USAGE = (
    "用法：python3 caifang.py                     开始或继续采访（第一次是初始化，之后是普通采访）\n"
    "      python3 caifang.py --answer \"回答\"     记下当前这一问的回答（会员说「就按推荐」也这样写）\n"
    "      python3 caifang.py --answer-file 文件  回答写在一个 UTF-8 文件里时（Windows 上、回答里有引号换行时用它）\n"
    "      python3 caifang.py --skip              当前这一问跳过，以后再补\n"
    "      python3 caifang.py --scan              初始化问完后：看一眼常见的素材文件夹（只看名字和类型），写完画像收尾\n"
    "      python3 caifang.py --finish            初始化问完后：不看素材，直接写完画像收尾\n"
    "      python3 caifang.py --learn \"一句话\"    普通采访里，把一件关于会员的事记进画像\n"
    "\n"
    "选项：\n"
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
    parser.add_argument("--finish", action="store_true", help="不看素材，直接写完画像收尾")
    parser.add_argument("--learn", metavar="一句话", help="把一件关于会员的事记进画像")
    return parser.parse_args(argv)


def read_answer_file(path: str) -> str:
    """回答写在一个文件里时读出来；读不出来说清楚。"""
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise InterviewError(f"回答的文件 {path} 读不出来（{error.strerror or error}）。") from error
    except ValueError as error:
        raise InterviewError(f"回答的文件 {path} 不是 UTF-8 编码，读不出来。把它另存为 UTF-8，再运行一次。") from error


def carry_out(args: argparse.Namespace, repo: Path, home: Path, questions: list[Question]) -> str:
    """把这一次运行做完，返回要说给 agent 的话。"""
    if args.learn is not None:
        return record_learning(home, args.learn)
    if args.scan:
        need_complete(home, questions)  # 先确认初始化问完了、还没初始化过
        report, material = scan_report(home, Path.cwd(), repo)
        return report + finish(home, questions, material)
    if args.finish:
        return finish(home, questions)
    if args.skip:
        return record_answer(home, questions, "", skipped=True)
    given = args.answer if args.answer is not None else (read_answer_file(args.answer_file) if args.answer_file else None)
    if given is not None:
        return record_answer(home, questions, given, skipped=False)
    return start(home, questions)


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """采访的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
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
    return 0
