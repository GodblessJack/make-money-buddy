"""剪辑表（EDL）：把 agent 的删除决定变成词边界的保留段清单。

接缝是转写结果（词级时间戳）加删除决定，不依赖真模型——真模型的转写是这个模块的上游，
这里的每一条规则都能在合成的词时间轴上测。规则的一手来源是交接文档（docs/research/
2026-12-10-三商业号剪辑交接说明.md 与苍述基座的剪辑规则）：

- 不在字中间、词中间落刀：删除区间的边界吸附到词边界，蹭到边的词（中心在区间外）保住，
  中心在区间里的词整个删掉——不吞字，也不留半个字。
- 重复内容删前留后：删哪一遍是 agent 的决定，这里只管照做；但「删掉的是前面那遍」这个事实
  会写进 removed 里，回头查得到。
- 停顿 ≤0.4 秒不动（情绪停顿保留）；标了「长停顿」的删除不是整段删，是从中间压掉，
  剪点两侧合计留约 0.14 秒（前 0.06、后 0.08）。
- 说话之前的开头空白（超过 0.5 秒）剪掉，开头第一帧就有声音。
- 剪剩不到 0.3 秒的碎片删掉（两刀之间漏下的几帧会在成片里一闪而过）。

时间一律是原片时间线，精确到毫秒；原始视频只读。只用 Python 标准库。
"""

from __future__ import annotations

from dataclasses import dataclass

# 停顿压缩后留在剪点两侧的空白：段尾声音后留 0.06，段头声音前留 0.08，合计约 0.14 秒。
PAUSE_BEFORE = 0.06
PAUSE_AFTER = 0.08

# 开头空白超过这么长才剪：说话之前的时间全部剪掉，留 0.10 秒贴到开口前。
LEADER_MIN = 0.5
LEADER_PAD = 0.10

# 剪剩不到这么长的小段是碎片，删掉（除非整片只剩它）。
FRAGMENT_MIN = 0.3

# 停顿压缩的正当理由；别的一律按词边界吸附。
KIND_PAUSE = "长停顿"


@dataclass(frozen=True)
class Word:
    """转写里的一个词：起止秒（原片时间线）与原文。"""

    start: float
    end: float
    text: str

    @property
    def middle(self) -> float:
        return (self.start + self.end) / 2


@dataclass(frozen=True)
class Removal:
    """一段要删的区间（原片时间线）。compress 是「长停顿压缩」：不整段删，只从中间压掉。"""

    start: float
    end: float
    kind: str
    text: str = ""
    compress: bool = False


@dataclass(frozen=True)
class Keep:
    """一段要留的区间（原片时间线），成片就由这些段顺次拼成。"""

    start: float
    end: float


@dataclass(frozen=True)
class Edit:
    """一份剪辑表的全部结果：留哪几段、删了哪些（带着为什么）、过程里要跟人说的几句话。"""

    keeps: tuple[Keep, ...]
    removed: tuple[Removal, ...]
    notes: tuple[str, ...]


def _round(seconds: float) -> float:
    """时间精确到毫秒：写进剪辑表、交给 ffmpeg 的都是这个精度。"""
    return round(seconds, 3)


def snap(removal: Removal, words: list[Word]) -> Removal | None:
    """把一段删除区间吸附到词边界：与区间相交的词，中心在里面的整个删，中心在外面的整个保住。

    长停顿压缩不吸附（停顿里本来就没有词）。吸附之后什么也不剩（区间落在词缝里了）返回 None。
    """
    if removal.compress:
        start = _round(removal.start + PAUSE_BEFORE)
        end = _round(removal.end - PAUSE_AFTER)
        if end - start <= 0:
            return None
        return Removal(start, end, removal.kind, removal.text, compress=True)
    inside = [word for word in words if word.start < removal.end and removal.start < word.end and removal.start <= word.middle <= removal.end]
    if not inside:
        return None
    return Removal(_round(min(word.start for word in inside)), _round(max(word.end for word in inside)), removal.kind, removal.text)


def _merge(ranges: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """叠在一起、挨在一起的区间并成一段。"""
    merged: list[list[float]] = []
    for start, end in sorted(ranges):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(start, end) for start, end in merged]


def build_edit(duration: float, words: list[Word], removals: list[Removal]) -> Edit:
    """从删除决定出发，算出留哪几段、删了哪些。

    duration 是原片总长（秒）；words 是转写出的全部词（按时间顺序）。删除决定里长停顿压缩
    （compress=True）不吸附词边界，其余一律吸附。返回的 notes 是过程里跟人说的几句话
    （哪段落空没剪、剪了多少碎片），由调用方摆出来。
    """
    notes: list[str] = []
    cut: list[Removal] = []
    for removal in removals:
        snapped = snap(removal, words)
        if snapped is None:
            notes.append(f"有一段要删的（{removal.kind}，{_round(removal.start)}–{_round(removal.end)} 秒）落在词缝里，吸附之后什么也不剩，没有剪。")
        else:
            cut.append(snapped)
    if words and words[0].start > LEADER_MIN:
        cut.append(Removal(0.0, _round(words[0].start - LEADER_PAD), "开头空白", f"说话之前的 {words[0].start:.1f} 秒"))
        notes.append(f"开头说话之前的 {_round(words[0].start)} 秒剪掉了，成片开口就有声音。")
    spans = _merge([(item.start, item.end) for item in cut])
    keeps: list[Keep] = []
    cursor = 0.0
    for start, end in spans:
        if start > cursor:
            keeps.append(Keep(_round(cursor), _round(start)))
        cursor = max(cursor, end)
    if cursor < duration:
        keeps.append(Keep(_round(cursor), _round(duration)))
    keeps = [keep for keep in keeps if keep.end > keep.start]
    if len(keeps) > 1:
        full = keeps
        # 碎片的两头都是词边界（keep 的边都由吸附保证）：删掉它是删掉整个词，不在字中间落刀
        keeps = [keep for keep in keeps if keep.end - keep.start >= FRAGMENT_MIN]
        for keep in full:
            if keep not in keeps:
                cut.append(Removal(keep.start, keep.end, "碎片", f"剪剩的 {keep.end - keep.start:.2f} 秒"))
        dropped = len(full) - len(keeps)
        if dropped:
            notes.append(f"删掉 {dropped} 段剪剩不到 {FRAGMENT_MIN} 秒的碎片：一闪而过的几帧，留着观众会觉得画面跳。")
    if not keeps:
        keeps = [Keep(0.0, _round(duration))]
        cut = [item for item in cut if item.kind != "碎片"]
        notes.append("照这些决定整片都会被剪没，这不对——这次一段也没剪。回去把删除决定改小再运行。")
    return Edit(tuple(keeps), tuple(sorted(cut, key=lambda item: (item.start, item.end))), tuple(notes))


def edit_length(edit: Edit, speed: float = 1.0) -> float:
    """剪完（并按倍速）的成片时长，秒。"""
    return _round(sum(keep.end - keep.start for keep in edit.keeps) / speed)
