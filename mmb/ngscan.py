"""全片重叠窗口 NG 扫描：在词时间轴上找出疑似要剪的地方，逐条成候选。

为什么非得是它：整段转写会把「所以我们所以我们」合成一遍（被吞的部分摊进前后的字里），
只读整段文字永远找不到重复。所以扫描在词时间轴上用重叠窗口做——相邻两串词比一比，
中间夹着不到 0.6 秒的语气词（「这个」「呃」）时跨过去比。

产出的是候选，不是决定：每条带着「建议」，「剪 / 不剪 / 待确认」由 agent 照 SKILL.md
看着转写逐条定。规则的一手来源是交接文档与苍述基座的剪辑规则（references/cut-rules.md）。

只用 Python 标准库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .edl import KIND_PAUSE, Word

# 比对用的窗口：2 到 8 个词。一个字的重复只认紧挨着的（「能把，能把」这种重起）；
# 正常叠词（「看看」「谢谢」）不报——它们在 REDUPLICATIONS 里。
WINDOW_MIN = 1
WINDOW_MAX = 8

# 合法的叠词：紧挨着出现两遍也不当重复报。
REDUPLICATIONS = (
    "谢谢", "看看", "试试", "想想", "听听", "说说", "问问", "等等", "走走", "坐坐",
    "人人", "天天", "年年", "个个", "处处", "事事", "时时", "条条", "件件", "点点",
    "慢慢", "快快", "好好", "早早", "多多", "少少", "久久", "远远", "深深", "浅浅",
    "轻轻", "悄悄", "偷偷", "刚刚", "常常", "往往", "渐渐", "白白", "明明", "万万",
)

# 两遍之间夹着的语气词（「这个」「呃」）不超过这么长，就跨过去比。
FILLER_GAP_MAX = 0.6

# 停顿超过这么长才算「长停顿」候选；以下的不动（情绪停顿保留）。
PAUSE_MIN = 0.4

# 一个字念了超过这么长，里面可能藏着被整段转写吞掉的音节。
LONG_WORD_MIN = 0.45

# 单独成段的语气词：前后各有这么长的安静，才标出来。
FILLER_QUIET = 0.2

# 会被当成语气词的词。
FILLERS = ("这个", "那个", "嗯", "呃", "啊", "唉")

# 显式的「说错重说」口头提示词：前面那句连同提示词多半是说错的试错版。
RETAKE_CUES = ("不对", "重来", "重说", "说错了", "讲错了", "再来一遍", "重新说", "搞错了", "念错了")
RETAKE_PREFIX = 2
RETAKE_GAP_MAX = 8.0
RETAKE_SPAN_MAX = 14
SENTENCE_END = re.compile(r"[。？！?!]$")
RETAKE_BREAK_GAP = 0.5

# 比对时只认字：标点、空白、符号都去掉；英文字母不分大小写。
LETTER = re.compile(r"[㐀-䶿一-鿿豈-﫿0-9A-Za-z]")

# 决定只可能是这三种；新扫出来的候选一律先空着（待确认）。
DECISIONS = ("剪", "不剪", "待确认")


@dataclass(frozen=True)
class Candidate:
    """一条 NG 候选：哪一类、原片时间线上的起止、原文、机器的建议与理由。decision 是 agent 定的。"""

    id: str
    kind: str
    start: float
    end: float
    text: str
    suggestion: str
    reason: str
    decision: str = "待确认"


def normalize(text: str) -> str:
    """比对用的样子：只留字，英文小写。"""
    return "".join(LETTER.findall(text)).lower()


def spoken(word: Word) -> str:
    return normalize(word.text)


def _filler_between(before: Word, after: Word, middle: list[Word]) -> bool:
    """两遍之间夹着的（如果有）是不是一小段语气词。"""
    if not middle:
        return True
    gap = after.start - before.end
    return gap <= FILLER_GAP_MAX and all(spoken(word) in FILLERS for word in middle)


def repeats(words: list[Word]) -> list[tuple[int, int, int]]:
    """疑似重复：（前一遍开头的下标，前一遍结尾的下标，窗口长度）。先大窗口，已盖住的不重复报。"""
    found: list[tuple[int, int, int]] = []
    covered: set[int] = set()
    for size in range(WINDOW_MAX, WINDOW_MIN - 1, -1):
        for head in range(0, len(words) - size):
            if head in covered or head + size in covered:
                continue
            first = words[head : head + size]
            target = [spoken(word) for word in first]
            if any(not piece for piece in target):
                continue  # 窗口里有不是字的词（纯标点），不比
            if size == 1:
                # 一个字的重复只认紧挨着的重起；正常的叠词不报
                if spoken(words[head + 1]) != target[0] or target[0] * 2 in REDUPLICATIONS or target[0] in REDUPLICATIONS:
                    continue
                found.append((head, head, 1))
                covered.update((head, head + 1))
                continue
            for skip in range(0, 3):  # 中间隔着 0–2 个词
                tail = head + size + skip
                if tail + size > len(words):
                    break
                if any(mark in covered for mark in range(tail, tail + size)):
                    continue
                if not _filler_between(first[-1], words[tail], words[head + size : tail]):
                    continue
                if [spoken(word) for word in words[tail : tail + size]] == target:
                    found.append((head, head + size - 1, size))
                    covered.update(range(head, head + size))
                    covered.update(range(tail, tail + size))
                    break
    return found


def restarts(words: list[Word], covered: set[int] | None = None) -> list[tuple[int, int, str, str]]:
    """疑似「说错重说」：（错句开头下标，错句结尾下标，建议，理由）。

    分两类：
    1) 带显式重说提示词（「不对」「重来」「说错了」等）——往前推回本句起头，整段建议「剪」；
    2) 没有提示词，但短时间内用同一开头（≥2 词、≥3 字）重起了一句——前面那遍标「待确认」等 AI 核对。
    """
    used = set(covered or ())
    found: list[tuple[int, int, str, str]] = []
    # 一、带显式重说提示词
    index = 0
    while index < len(words):
        if index in used:
            index += 1
            continue
        cue = ""
        cue_end = index
        one = spoken(words[index])
        if one in RETAKE_CUES:
            cue = one
        elif index + 1 < len(words) and index + 1 not in used and spoken(words[index]) + spoken(words[index + 1]) in RETAKE_CUES:
            cue = spoken(words[index]) + spoken(words[index + 1])
            cue_end = index + 1
        if not cue:
            index += 1
            continue
        head = index
        limit = max(0, index - RETAKE_SPAN_MAX)
        while head > limit and (head - 1) not in used:
            prev = words[head - 1]
            # 紧贴在「不对/重来」前面的一小段停顿或句号属于说错句子的收尾，跨过去再往前找上一句边界
            if head < index and (words[head].start - prev.end >= RETAKE_BREAK_GAP or SENTENCE_END.search(prev.text.strip())):
                break
            head -= 1
        # 如果提示词后面紧跟着重起，且开头 2 个词跟前面某处对上，就把 head 精准对齐到那句错句开头
        if cue_end + RETAKE_PREFIX < len(words):
            after_prefix = [spoken(w) for w in words[cue_end + 1 : cue_end + 1 + RETAKE_PREFIX]]
            if all(after_prefix):
                for probe in range(head, max(head, index - RETAKE_PREFIX + 1)):
                    if [spoken(w) for w in words[probe : probe + RETAKE_PREFIX]] == after_prefix:
                        head = probe
                        break
        found.append(
            (
                head,
                cue_end,
                "剪",
                f"检测到说错重说提示词「{cue}」——说错一句话后重新说一遍，前面那句错的连同提示词整段删掉，保留后面重说的完整版。",
            )
        )
        used.update(range(head, cue_end + 1))
        index = cue_end + 1

    # 二、同开头短句重起（无显式提示词，中间有实质词而非纯语气词）
    for head in range(0, max(0, len(words) - RETAKE_PREFIX * 2 + 1)):
        if head in used:
            continue
        prefix = [spoken(w) for w in words[head : head + RETAKE_PREFIX]]
        if any(not piece for piece in prefix) or len("".join(prefix)) < 3:
            continue
        upper = min(len(words) - RETAKE_PREFIX + 1, head + RETAKE_SPAN_MAX)
        for second in range(head + RETAKE_PREFIX + 1, upper):
            if words[second].start - words[head].start > RETAKE_GAP_MAX:
                break
            if any(mark in used for mark in range(head, second)):
                break
            if [spoken(w) for w in words[second : second + RETAKE_PREFIX]] == prefix:
                middle = words[head + RETAKE_PREFIX : second]
                if not any(spoken(w) and spoken(w) not in FILLERS for w in middle):
                    continue
                found.append(
                    (
                        head,
                        second - 1,
                        "待确认",
                        "这两段用同一开头重起了一遍，疑似「说错重说」——核对前面那句是不是说错的试错版：是的话整段标「剪」，保留后面重说的完整版。",
                    )
                )
                used.update(range(head, second))
                break
    return found


def scan(words: list[Word], pauses: list[tuple[float, float]]) -> list[Candidate]:
    """把整片扫一遍：疑似重复、说错重说、长停顿、拖长字、单独成段的语气词，按时间排好、编上号。

    words 是转写出的全部词（原片时间线）；pauses 是音频里量出来的安静段（起，止）。
    """
    found: list[Candidate] = []
    repeat_covered: set[int] = set()
    for head, tail, size in repeats(words):
        part = words[head : tail + 1]
        text = "".join(word.text for word in part)
        repeat_covered.update(range(head, tail + 1))
        repeat_covered.update(range(tail + 1, min(len(words), tail + 1 + size)))
        found.append(
            Candidate(
                "",
                "重复",
                round(part[0].start, 3),
                round(part[-1].end, 3),
                text.strip(),
                "剪",
                "后面紧挨着又说了一遍一样的——重复默认删前留后，剪掉前面这遍（试错的），留最后一遍。听一遍确认两遍真是同一个意思再定。",
            )
        )
    for head, tail, suggestion, reason in restarts(words, repeat_covered):
        part = words[head : tail + 1]
        text = "".join(word.text for word in part)
        found.append(
            Candidate(
                "",
                "说错重说",
                round(part[0].start, 3),
                round(part[-1].end, 3),
                text.strip(),
                suggestion,
                reason,
            )
        )
    for start, end in pauses:
        length = end - start
        if length > PAUSE_MIN:
            found.append(
                Candidate(
                    "",
                    KIND_PAUSE,
                    round(start, 3),
                    round(end, 3),
                    "",
                    "剪",
                    f"这里安静了 {length:.1f} 秒。情绪停顿、结论前的呼吸要留——先听一下这是换气停顿还是情绪停顿；"
                    "是多余的就剪（从中间压掉，前后各留一点），是情绪停顿就标「不剪」。",
                )
            )
    for index, word in enumerate(words):
        text = word.text.strip()
        if len(text) == 1 and word.end - word.start > LONG_WORD_MIN:
            found.append(
                Candidate(
                    "",
                    "拖长字",
                    round(word.start, 3),
                    round(word.end, 3),
                    text,
                    "待确认",
                    f"这一个字念了 {word.end - word.start:.1f} 秒。里面可能藏着被整段转写吞掉的音节（比如「出来」听成了一个字），"
                    "单听这一段核一下：真没藏着东西就标「不剪」。",
                )
            )
        if spoken(word) in FILLERS:
            quiet_before = index == 0 or word.start - words[index - 1].end >= FILLER_QUIET
            quiet_after = index == len(words) - 1 or words[index + 1].start - word.end >= FILLER_QUIET
            if quiet_before and quiet_after:
                found.append(
                    Candidate(
                        "",
                        "语气词",
                        round(word.start, 3),
                        round(word.end, 3),
                        text,
                        "待确认",
                        "单独成段的语气词，多半是废话。句子里正常的「这个」不剪——听一下前后，拿得准再定。",
                    )
                )
    found.sort(key=lambda candidate: (candidate.start, candidate.end))
    return [Candidate(f"NG-{number:02d}", c.kind, c.start, c.end, c.text, c.suggestion, c.reason) for number, c in enumerate(found, start=1)]
