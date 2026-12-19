"""QA：技术指标（响度、真峰值、声画漂移、背景跳动）+ 成片回查的量化口径。

量化的核心（投影平移、剪点位置、词到成片时间线的映射、回查比对）用纯数据测，不依赖真模型；
ffmpeg/ffprobe 真量的部分用现场合成的样本（这台机器没有 ffmpeg 就跳过）。不发网络请求、不下载模型。
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from mmb import edl, qa

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
ffmpeg_required = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")


def frame(width: int, height: int, fill: int = 0, box: tuple[int, int, int, int] | None = None, shade: int = 255) -> bytes:
    """造一张小灰度图：fill 底色，box（左，上，右，下）里填 shade。"""
    data = bytearray([fill] * (width * height))
    if box:
        left, top, right, bottom = box
        for y in range(top, bottom):
            for x in range(left, right):
                data[y * width + x] = shade
    return bytes(data)


def test_投影平移_一模一样的两帧_没有平移() -> None:
    one = frame(96, 54, 30, (20, 10, 40, 30))
    assert qa.projection_shift(one, one, 96, 54) == (0, 0)


def test_投影平移_往右挪了三格_量得出来() -> None:
    before = frame(96, 54, 30, (20, 10, 40, 30))
    after = frame(96, 54, 30, (23, 10, 43, 30))  # 整个往右挪 3
    dx, dy = qa.projection_shift(before, after, 96, 54)
    assert dx == 3 and dy == 0


def test_投影平移_往上挪了两格_量得出来() -> None:
    before = frame(96, 54, 30, (20, 10, 40, 30))
    after = frame(96, 54, 30, (20, 8, 40, 28))  # 整个往上挪 2
    dx, dy = qa.projection_shift(before, after, 96, 54)
    assert dx == 0 and dy == -2


def test_剪点位置_相邻两段的接缝_照倍速算() -> None:
    keeps = [(0.0, 2.0), (4.0, 8.0), (9.0, 10.0)]
    assert qa.cut_points(keeps, 1.0) == [2.0, 6.0]
    assert qa.cut_points(keeps, 2.0) == [1.0, 3.0]
    assert qa.cut_points([(0.0, 10.0)], 1.0) == []  # 没剪就没有剪点


def test_帧率_分数与小数都读得出_读不出按25() -> None:
    assert qa.frame_rate("30000/1001") == pytest.approx(29.97, abs=0.01)
    assert qa.frame_rate("25") == 25.0
    assert qa.frame_rate("") == 25.0
    assert qa.frame_rate("0/0") == 25.0


def test_成片时间线映射_留着的词带上新位置_剪掉的不在() -> None:
    words = [edl.Word(0.0, 1.0, "开头"), edl.Word(4.2, 4.5, "重复"), edl.Word(5.0, 6.0, "留着")]
    keeps = [(0.0, 2.0), (4.6, 8.0)]  # 4.2–4.5 那遍剪掉了

    expected = qa.expected_words(words, keeps, 1.0)

    assert expected == [(0.5, "开头"), (2.9, "留着")]  # 词的中间时刻落进哪段、就照那段拼出来的新位置
    assert qa.output_position(keeps, 1.0, 4.3) is None  # 剪掉的段里
    assert qa.output_position(keeps, 2.0, 5.0) == 1.2  # 倍速：位置也照倍速缩


def test_成片回查_一个不少_全对上() -> None:
    expected = [(0.0, "今天聊进货账"), (2.4, "就这么简单")]
    actual = [(0.0, 1.0, "今天"), (1.0, 2.0, "聊进货账"), (2.4, 3.0, "就这么简单")]  # 切词不一样，字是一样的

    checked = qa.recheck(expected, actual)

    assert checked.expected == 11 and checked.matched == 11 and checked.missing == () and checked.extra == ()


def test_成片回查_缺了的按位置报出来() -> None:
    expected = [(0.0, "今天聊进货账"), (2.4, "就这么简单")]
    actual = [(0.0, 1.0, "今天聊进货账"), (2.4, 3.0, "这么简单")]  # 「就」没了（吞字）

    checked = qa.recheck(expected, actual)

    assert checked.matched == 10
    assert len(checked.missing) == 1
    at, text = checked.missing[0]
    assert at == 2.4 and "就" in text


def test_成片回查_标点不算字() -> None:
    expected = [(0.0, "好，就这么办。")]
    actual = [(0.0, 1.0, "好就这么办")]

    checked = qa.recheck(expected, actual)

    assert checked.matched == checked.expected and checked.missing == ()


def test_成片回查_多出来的也报_漏剪的口子() -> None:
    expected = [(0.0, "今天聊进货账"), (2.4, "就这么简单")]
    actual = [(0.0, 1.0, "今天聊进货账"), (1.2, 2.0, "我们能把"), (2.4, 3.0, "就这么简单")]  # 剪掉的那遍还在（漏剪）

    checked = qa.recheck(expected, actual)

    assert checked.matched == 11 and checked.missing == ()
    assert len(checked.extra) == 1
    at, text = checked.extra[0]
    assert at == 1.2 and text == "我们能把"


@ffmpeg_required
def test_量一条真的成片_指标都在_静态画面的剪点没有跳动(tmp_path: Path) -> None:
    """现场合成一条 4 秒的样本（静态色块 + 正弦音）：loudness / av_sync / duration / jitter 都量得出来。"""
    video = tmp_path / "样本.mp4"
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "lavfi", "-i", "color=c=teal:s=320x568:r=25:d=4",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(video),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr

    loud, peak = qa.loudness(video)
    assert loud is not None and peak is not None
    start_diff, length_diff = qa.av_sync(video)
    assert start_diff is not None and abs(start_diff) < 0.05
    assert length_diff is not None and abs(length_diff) < 0.2
    assert qa.duration(video) == pytest.approx(4, abs=0.3)

    # 两个 keep 拼出一个剪点：静态色块，剪点处不该有跳动
    report = qa.measure(video, [(0.0, 1.5), (2.5, 4.0)], 1.0, 25.0, 320, 568, [(0.0, "话")], [(0.0, 0.5, "话")])
    assert report["剪点"] == 1
    assert isinstance(report["最大背景跳动"], float)
    assert report["最大背景跳动"] <= 6.0
    assert report["回查"] == {"应有多少字": 1, "对上": 1, "缺": [], "多余": []}
    assert isinstance(report["疑点"], list)


@ffmpeg_required
def test_真峰值太高的样本_疑点里有它(tmp_path: Path) -> None:
    """音量拉满的样本：真峰值超标要进疑点（纯剪不动响度，照实报）。"""
    video = tmp_path / "响.mp4"
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "lavfi", "-i", "color=c=teal:s=160x120:r=12:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-af", "volume=20.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(video),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr

    _, peak = qa.loudness(video)
    assert peak is not None and peak > qa.TRUE_PEAK_LIMIT
    report = qa.measure(video, [(0.0, 2.0)], 1.0, 12.0, 160, 120, [], [])
    problems = report["疑点"]
    assert isinstance(problems, list)
    assert any("真峰值" in str(problem) for problem in problems), report
