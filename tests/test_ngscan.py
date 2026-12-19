"""全片重叠窗口 NG 扫描：疑似重复、长停顿、拖长字、单独成段的语气词，逐条成候选。

历史错误：整段转写会把「所以我们所以我们」合成一遍，只看整段转写找不到重复——
所以扫描在词时间轴上用重叠窗口做，不靠整段文字。候选只标「建议」，
「剪 / 不剪 / 待确认」是 agent 照 SKILL.md 逐条定的。
"""

from __future__ import annotations

from mmb.edl import Word
from mmb.ngscan import Candidate, scan


def words(*items: tuple[float, float, str]) -> list[Word]:
    return [Word(start, end, text) for start, end, text in items]


def kinds_of(candidates: list[Candidate]) -> list[str]:
    return [candidate.kind for candidate in candidates]


def test_没有可疑的地方_没有候选() -> None:
    ws = words((0.0, 0.5, "今天"), (0.5, 1.0, "我们"), (1.0, 1.5, "聊一下"), (1.5, 2.0, "开店"), (2.0, 2.5, "记账"))
    assert scan(ws, []) == []


def test_相邻两遍说的一样_前面那遍是候选_建议剪() -> None:
    """重复删前留后：标出来的是前面那遍（试错版），留最后一遍。"""
    ws = words(
        (0.0, 0.5, "我们"), (0.5, 1.0, "能把"), (1.0, 1.5, "账理好"),
        (1.6, 2.1, "我们"), (2.1, 2.6, "能把"), (2.6, 3.1, "账理好"),
    )
    candidates = scan(ws, [])

    assert kinds_of(candidates) == ["重复"]
    found = candidates[0]
    assert (found.start, found.end) == (0.0, 1.5)  # 前面那遍
    assert found.suggestion == "剪"
    assert "删前留后" in found.reason
    assert found.text == "我们能把账理好"


def test_整段转写吞了重复_词时间轴上照样找出来() -> None:
    """历史错误：「能把，能把」被整段转写合成一遍——词级别的窗口比对能认出相邻两遍。"""
    ws = words((0.0, 0.4, "能把"), (0.4, 0.8, "能把"), (0.8, 1.2, "账理好"))
    candidates = scan(ws, [])

    assert kinds_of(candidates) == ["重复"]
    assert (candidates[0].start, candidates[0].end) == (0.0, 0.4)


def test_中间夹着不到0点6秒的语气词_跨过去比() -> None:
    """两遍之间夹着「这个」「呃」（不到 0.6 秒）时跨过去比。"""
    ws = words(
        (0.0, 0.5, "我们"), (0.5, 1.0, "能把"),
        (1.0, 1.4, "这个"),
        (1.4, 1.9, "我们"), (1.9, 2.4, "能把"),
    )
    candidates = scan(ws, [])

    assert "重复" in kinds_of(candidates)
    repeat = next(c for c in candidates if c.kind == "重复")
    assert (repeat.start, repeat.end) == (0.0, 1.0)


def test_中间夹的语气词太长_不算同一处重复() -> None:
    ws = words(
        (0.0, 0.5, "我们"), (0.5, 1.0, "能把"),
        (1.0, 2.5, "这个"),
        (2.5, 3.0, "我们"), (3.0, 3.5, "能把"),
    )
    candidates = scan(ws, [])

    assert "重复" not in kinds_of(candidates)


def test_长得不一样的相邻两段_不是重复() -> None:
    ws = words((0.0, 0.5, "我们"), (0.5, 1.0, "能把"), (1.0, 1.5, "今天"), (1.5, 2.0, "天气"))
    assert "重复" not in kinds_of(scan(ws, []))


def test_一处重复只报一次_不叠着报() -> None:
    """同一遍被大小不同的窗口同时命中时，只留最大的那条候选。"""
    ws = words(
        (0.0, 0.4, "我们"), (0.4, 0.8, "能把"), (0.8, 1.2, "账理好"),
        (1.2, 1.6, "我们"), (1.6, 2.0, "能把"), (2.0, 2.4, "账理好"),
    )
    candidates = [c for c in scan(ws, []) if c.kind == "重复"]

    assert len(candidates) == 1


def test_长停顿是候选_建议压缩_标出多长() -> None:
    ws = words((0.0, 1.0, "今天"), (3.0, 4.0, "明天"))
    candidates = scan(ws, [(1.0, 3.0)])

    pauses = [c for c in candidates if c.kind == "长停顿"]
    assert len(pauses) == 1
    assert (pauses[0].start, pauses[0].end) == (1.0, 3.0)
    assert pauses[0].suggestion == "剪"
    assert "2.0" in pauses[0].reason or "2 秒" in pauses[0].reason


def test_不到0点4秒的停顿不报_情绪停顿保留() -> None:
    ws = words((0.0, 1.0, "今天"), (1.39, 2.0, "明天"))
    candidates = scan(ws, [(1.0, 1.39)])

    assert "长停顿" not in kinds_of(candidates)


def test_拖长的字是候选_建议待确认() -> None:
    """一个字念了超过 0.45 秒：里面可能藏着被整段转写吞掉的音节，逐条核。"""
    ws = words((0.0, 0.4, "今"), (0.4, 1.3, "天"), (1.3, 1.7, "好"))
    candidates = scan(ws, [])

    long_ = [c for c in candidates if c.kind == "拖长字"]
    assert len(long_) == 1
    assert long_[0].text == "天"
    assert long_[0].suggestion == "待确认"


def test_两个字的词念再久也不算拖长字() -> None:
    ws = words((0.0, 0.4, "今天"), (0.4, 1.2, "明天"))
    assert "拖长字" not in kinds_of(scan(ws, []))


def test_前后都有停顿的语气词是候选() -> None:
    """单独成段的「这个」「嗯」多半是废话；句子里正常的不报。"""
    ws = words((0.0, 0.5, "我们"), (1.0, 1.4, "这个"), (1.9, 2.4, "能把"))
    candidates = scan(ws, [])

    fillers = [c for c in candidates if c.kind == "语气词"]
    assert len(fillers) == 1
    assert fillers[0].text == "这个"
    assert fillers[0].suggestion == "待确认"


def test_句子中间的语气词前后没停顿_不报() -> None:
    ws = words((0.0, 0.5, "我们"), (0.5, 0.9, "这个"), (0.9, 1.4, "能把"), (1.4, 1.9, "账"))
    assert "语气词" not in kinds_of(scan(ws, []))


def test_候选按时间排_带着编号_决定一律先空着() -> None:
    ws = words((0.0, 0.4, "能把"), (0.4, 0.8, "能把"), (3.0, 4.0, "明天"))
    candidates = scan(ws, [(2.0, 3.0)])

    assert candidates[0].start <= candidates[-1].start
    assert all(c.decision == "待确认" for c in candidates)
    assert [c.id for c in candidates] == [f"NG-{i:02d}" for i in range(1, len(candidates) + 1)]


def test_正常的叠词不当重复报() -> None:
    """「你看看」「谢谢你」是正常说法，不是重起。"""
    ws = words((0.0, 0.4, "你"), (0.4, 0.8, "看"), (0.8, 1.2, "看"), (1.2, 1.6, "谢谢"), (1.6, 2.0, "谢谢"))
    assert "重复" not in kinds_of(scan(ws, []))


def test_说错重说_带不对重来提示词_把前面那句错的整段标成候选() -> None:
    """「说错一句话后重新说一遍」是核心必查项：带重说词的直接把错句连同提示词标成建议剪。"""
    ws = words(
        (0.0, 0.4, "今天"), (0.4, 0.8, "我们"), (0.8, 1.2, "聊"), (1.2, 1.6, "做菜"),
        (1.7, 2.1, "不对"),
        (2.3, 2.7, "今天"), (2.7, 3.1, "我们"), (3.1, 3.5, "聊"), (3.5, 3.9, "开店"),
    )
    candidates = scan(ws, [])

    retakes = [c for c in candidates if c.kind == "说错重说"]
    assert len(retakes) == 1, candidates
    assert (retakes[0].start, retakes[0].end) == (0.0, 2.1)
    assert retakes[0].suggestion == "剪"
    assert "说错重说" in retakes[0].reason or "前面那句" in retakes[0].reason


def test_说错重说_同开头短句重起_把前面那遍标成待确认() -> None:
    """没有「不对/重来」口头禅，但用同一开头重写了半句：标出前面那遍让 AI 核对。"""
    ws = words(
        (0.0, 0.4, "今天"), (0.4, 0.8, "我们"), (0.8, 1.2, "聊一下"), (1.2, 1.6, "进货"), (1.6, 2.0, "坑"),
        (2.3, 2.7, "今天"), (2.7, 3.1, "我们"), (3.1, 3.5, "分享"), (3.5, 3.9, "省钱"),
    )
    candidates = scan(ws, [])

    retakes = [c for c in candidates if c.kind == "说错重说"]
    assert len(retakes) == 1, candidates
    assert (retakes[0].start, retakes[0].end) == (0.0, 2.0)
    assert retakes[0].suggestion == "待确认"
    assert retakes[0].text == "今天我们聊一下进货坑"


def test_说错重说_说错后停了一下再改口_仍把前面错句整段标出() -> None:
    """「说错了……（停 1 秒）不对，重来」：紧贴在重说词前的停顿与句号不能被当成错句开头。"""
    ws = words(
        (0.0, 0.4, "今天"), (0.4, 0.8, "我们"), (0.8, 1.2, "聊"), (1.2, 1.6, "做菜。"),
        (2.6, 3.0, "不对，"),
        (3.2, 3.6, "今天"), (3.6, 4.0, "我们"), (4.0, 4.4, "聊"), (4.4, 4.8, "开店"),
    )
    candidates = scan(ws, [])

    retakes = [c for c in candidates if c.kind == "说错重说"]
    assert len(retakes) == 1, candidates
    assert (retakes[0].start, retakes[0].end) == (0.0, 3.0)


