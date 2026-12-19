"""剪辑表（EDL）：词边界落刀、不吞字、删前留后、保留情绪停顿、碎片删除。

接缝是转写结果（词级时间戳的 JSON）加 agent 的删除决定，不依赖真模型。
历史错误清单里的坑——吞字、剪错边、比例变了——在这里钉成回归测试。
"""

from __future__ import annotations

from mmb.edl import Removal, Word, build_edit


def words(*items: tuple[float, float, str]) -> list[Word]:
    return [Word(start, end, text) for start, end, text in items]


def keeps_of(edit: object) -> list[tuple[float, float]]:
    return [(keep.start, keep.end) for keep in edit.keeps]  # type: ignore[attr-defined]


def test_没有删除决定时_整段保留() -> None:
    edit = build_edit(10.0, words((0.5, 1.0, "大"), (1.0, 1.5, "家"), (1.5, 2.0, "好")), [])

    assert keeps_of(edit) == [(0.0, 10.0)]
    assert edit.removed == ()


def test_删除区间的边界正好落在词边界上_原样剪() -> None:
    ws = words((0.0, 1.0, "今天"), (1.0, 2.0, "我们"), (2.0, 3.0, "我们"), (3.0, 4.0, "今天"))
    edit = build_edit(10.0, ws, [Removal(2.0, 3.0, "重复", "我们")])

    assert keeps_of(edit) == [(0.0, 2.0), (3.0, 10.0)]
    assert [r.kind for r in edit.removed] == ["重复"]


def test_删除区间切在字中间_回扩到词边界_不吞字() -> None:
    """历史错误：野杰克第一轮压缩出现「的人而言」「地雷」等边界吞字。剪点不许落在词中间。"""
    ws = words((0.0, 1.0, "今天"), (1.0, 2.0, "我们"), (2.0, 3.0, "明天"))
    # 想删 1.5–2.5：两个词各切了一半。两个词的中心都在删除区间里 → 都整个删掉
    edit = build_edit(10.0, ws, [Removal(1.5, 2.5, "口误", "")])

    assert keeps_of(edit) == [(0.0, 1.0), (3.0, 10.0)]


def test_删除区间只蹭到词的一点点_那个词保住() -> None:
    """蹭到边、中心在区间外的词是要留下的：剪点挪到它的边上，不把它吞掉。"""
    ws = words((0.0, 1.0, "今天"), (1.0, 2.0, "我们"), (2.0, 3.0, "明天"))
    # 想删 1.9–4.0：「我们」的中心 1.5 在区间外 → 保住；「明天」的中心在区间内 → 删掉。
    # 删除区缩到词边界之后，不扩到没有词的地方：3 秒之后的部分照样留着。
    edit = build_edit(10.0, ws, [Removal(1.9, 4.0, "口误", "")])

    assert keeps_of(edit) == [(0.0, 2.0), (3.0, 10.0)]


def test_删除区间缩没了_不剪_说一声() -> None:
    ws = words((0.0, 1.0, "今天"))
    # 1.2–1.4 在两个词之间的空隙里，吸附之后什么也不剩
    edit = build_edit(10.0, ws, [Removal(1.2, 1.4, "口误", "")])

    assert keeps_of(edit) == [(0.0, 10.0)]
    assert edit.removed == ()
    assert any("没有剪" in note for note in edit.notes)


def test_重复删前留后_留的是最后一遍() -> None:
    """历史错误：重复句删过顺序反了，留下试错版。删前留后是固定策略。"""
    ws = words((0.0, 1.0, "我们"), (1.0, 2.0, "能把"), (2.0, 3.0, "我们"), (3.0, 4.0, "能把"), (4.0, 5.0, "做完"))
    edit = build_edit(10.0, ws, [Removal(0.0, 2.0, "重复", "我们能把")])

    assert keeps_of(edit) == [(2.0, 10.0)]


def test_长停顿压缩_前后各留一点_剩下的剪掉() -> None:
    """停顿从中间切开，剪点两侧合计留约 0.14 秒；不是整段停顿全删。"""
    ws = words((0.0, 1.0, "今天"), (3.0, 4.0, "明天"))
    edit = build_edit(10.0, ws, [Removal(1.0, 3.0, "长停顿", "", compress=True)])

    keeps = keeps_of(edit)
    assert len(keeps) == 2
    # 前一段留到停顿开始后 0.06，后一段从停顿结束前 0.08 起：中间剪掉 3.0-0.08 - (1.0+0.06)
    assert keeps[0] == (0.0, 1.06)
    assert keeps[1] == (2.92, 10.0)
    assert edit.removed[0].kind == "长停顿"


def test_短停顿不动_情绪停顿保留() -> None:
    """≤0.4 秒的停顿不剪：情绪停顿、转折和结论前的呼吸不能一起剪没。"""
    ws = words((0.0, 1.0, "今天"), (1.35, 2.0, "明天"))
    edit = build_edit(10.0, ws, [])

    assert keeps_of(edit) == [(0.0, 10.0)]


def test_开头说话之前的空白剪掉_开头第一帧就有声音() -> None:
    ws = words((3.0, 4.0, "今天"), (4.0, 5.0, "明天"))
    edit = build_edit(10.0, ws, [])

    keeps = keeps_of(edit)
    assert keeps[0][0] == 3.0 - 0.10
    assert [r.kind for r in edit.removed] == ["开头空白"]


def test_开头空白不到半秒就不动() -> None:
    ws = words((0.3, 1.0, "今天"))
    edit = build_edit(10.0, ws, [])

    assert keeps_of(edit) == [(0.0, 10.0)]
    assert edit.removed == ()


def test_剪剩不到零点三秒的碎片删掉() -> None:
    """历史错误：两刀之间漏下的 2 帧碎片（0.06 秒）在成片里一闪而过。"""
    ws = words((0.0, 1.0, "今天"), (1.0, 1.2, "呃"), (1.2, 2.0, "明天"))
    # 两刀夹出 1.0–1.2 这个 0.2 秒的小段
    edit = build_edit(10.0, ws, [Removal(0.0, 1.0, "口误", ""), Removal(1.2, 2.0, "口误", "")])

    assert keeps_of(edit) == [(2.0, 10.0)]
    # 碎片的两头本来就是词边界（剪辑表的边都由吸附保证）：删掉它是删整个词，不在字中间落刀
    fragment = next(r for r in edit.removed if r.kind == "碎片")
    assert (fragment.start, fragment.end) == (1.0, 1.2)


def test_只剩一个碎片时_留着它_不能全剪没() -> None:
    ws = words((0.0, 0.2, "喂"))
    edit = build_edit(0.2, ws, [])

    assert keeps_of(edit) == [(0.0, 0.2)]


def test_删除区间叠在一起_并成一段剪() -> None:
    ws = words((0.0, 1.0, "今天"), (1.0, 2.0, "我们"), (2.0, 3.0, "明天"))
    edit = build_edit(10.0, ws, [Removal(0.0, 1.5, "口误", ""), Removal(1.0, 2.0, "重复", "")])

    assert keeps_of(edit) == [(2.0, 10.0)]


def test_时间精确到毫秒() -> None:
    ws = words((0.0, 1.23456, "今天"), (2.0, 3.0, "明天"))
    edit = build_edit(10.0, ws, [Removal(0.0, 1.23456, "口误", "")])

    for keep in edit.keeps:
        assert round(keep.start, 3) == keep.start
        assert round(keep.end, 3) == keep.end
