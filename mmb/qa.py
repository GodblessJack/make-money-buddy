"""QA：剪完的成片要过三层——技术指标、语义评分、成片回查。这个模块管量得出来的部分。

三层的一手来源是剪辑交接文档（docs/research/2026-12-10-三商业号剪辑交接说明.md）：

- **技术指标**：响度（LUFS）、真峰值（dBTP）、声画漂移（音轨与画面的起步差、时长差）、
  背景跳动（每个剪点处前后两帧的平移，像素）。都用 ffprobe/ffmpeg 量；纯剪不动响度，
  超了照实报（ADR-0003）。
- **成片回查**：不信旧时间线——把剪完的成片重新转写一遍，拿新时间线核对「该在的一个不少」。
  转写是上游（jianji 的 qa 命令做），这里只管比对。
- **语义评分**：100 分制，是 agent 照 skill 的 references/qa-rules.md 做的判断活，脚本把数字
  与材料摆给它（jianji 的 qa 命令打印），不替它打分。

背景跳动没有用 opencv（发布包的依赖只有 faster-whisper）：把剪点前后两帧缩成小灰度图，
按行、列两条投影找平移——固定机位的口播，剪点处的画面跳主要是整幅平移，这就量得出来。

只用 Python 标准库 + ffmpeg/ffprobe，提示全部是中文。
"""

from __future__ import annotations

import difflib
import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import edl, ngscan

# 工程目录里的 QA 文件：量出来的数字与回查结果（过程文件，不进交付）。
QA_FILE = "qa.json"

# 成片重新转写的结果（回查用的新时间线）。
CUT_TRANSCRIPT_FILE = "cut_transcript.json"

# 交接文档的口径：目标约 -16 LUFS，真峰值不高于 -0.7 dBTP（纯剪不动响度，只量出来报）。
LOUDNESS_TARGET = -16.0
TRUE_PEAK_LIMIT = -0.7

# 背景跳动超过这么多像素要逐个看（交接文档：正常固定机位修完一般在 4px 以内，>6px 报出来）。
JITTER_FLAG = 6.0

# 声画漂移超过这么多毫秒要报（约一帧半 @25fps；交接文档的抽检是 0ms 量级）。
DRIFT_FLAG_MS = 40.0

# 量背景跳动时把帧缩成这么小：量的是整幅平移，小图够使，还快。
GRAY_W, GRAY_H = 96, 54

# 平移往两边各找这么远（小图上的像素）。
SHIFT_LIMIT = 12


class QAError(Exception):
    """QA 量不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Join:
    """一个剪点处的背景跳动：成片时间线上的位置，前后两帧的平移（原片分辨率的像素）。"""

    at: float
    dx: float
    dy: float

    @property
    def magnitude(self) -> float:
        return round(math.hypot(self.dx, self.dy), 1)


@dataclass(frozen=True)
class Recheck:
    """成片回查的结果：该在的字有多少、对上了多少、缺的与多出来的是哪几处（成片时间 + 原文）。"""

    expected: int
    matched: int
    missing: tuple[tuple[float, str], ...]  # 该在没在的（吞字的口子）
    extra: tuple[tuple[float, str], ...]  # 多出来的（漏剪的口子：该剪的还在）

    @property
    def ratio(self) -> float:
        return self.matched / self.expected if self.expected else 1.0


# ---- ffprobe / ffmpeg：量 ----


def loudness(video: Path) -> tuple[float | None, float | None]:
    """量成片的响度：（整体响度 LUFS，真峰值 dBTP）。量不出来就是（None, None）。"""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(video), "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = done.stderr or ""
    integrated = re.findall(r"I:\s*(-?[\d.]+) LUFS", output)
    peaks = re.findall(r"Peak:\s*(-?[\d.]+) dBFS", output)
    loud = float(integrated[-1]) if integrated else None
    peak = float(peaks[-1]) if peaks else None
    return loud, peak


def _streams(video: Path) -> list[dict[str, object]]:
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", str(video)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        raise QAError("这条成片读不出来（ffprobe 跑不下去）。看看它是不是坏的。")
    try:
        data = json.loads(done.stdout or "{}")
    except ValueError as error:
        raise QAError("这条成片读不出来（ffprobe 的输出看不懂）。") from error
    streams = data.get("streams", [])
    if not isinstance(streams, list):
        return []
    return [stream for stream in streams if isinstance(stream, dict)]


def duration(video: Path) -> float | None:
    """成片的时长，秒；读不出来是 None。"""
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", str(video)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        return None
    try:
        return round(float(json.loads(done.stdout or "{}").get("format", {}).get("duration", 0)), 3)
    except (TypeError, ValueError):
        return None


def av_sync(video: Path) -> tuple[float | None, float | None]:
    """声画漂移：（音轨与画面的起步差，时长差），秒，带符号（音减画）。读不出来是 None。

    量化得了的是这两样；逐点口型对齐由成片回查与语义评分兜住（响度、转写都从声音来，
    画面跟声音差多少，看这两个数）。
    """
    streams = _streams(video)
    picture = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    sound = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    if picture is None or sound is None:
        return None, None

    def pair(stream: dict[str, object]) -> tuple[float | None, float | None]:
        def number(value: object) -> float | None:
            if value is None:
                return None
            try:
                return float(str(value))
            except (TypeError, ValueError):
                return None

        start = number(stream.get("start_time"))
        length = number(stream.get("duration"))
        return (0.0 if start is None else start), (length or None)

    v_start, v_length = pair(picture)
    a_start, a_length = pair(sound)
    start_diff = None if v_start is None or a_start is None else round(a_start - v_start, 4)
    length_diff = None if not v_length or not a_length else round(a_length - v_length, 4)
    return start_diff, length_diff


def gray_frame(video: Path, at: float, width: int = GRAY_W, height: int = GRAY_H) -> bytes:
    """抽 at 秒处的一帧，缩成小灰度图的原始字节（量背景跳动用）。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-ss", f"{at:.3f}", "-i", str(video),
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{width}x{height}", "-",
        ],
        capture_output=True,
        check=False,
    )
    if done.returncode != 0 or len(done.stdout) < width * height:
        tail = "\n".join((done.stderr or b"").decode("utf-8", errors="replace").strip().splitlines()[-4:])
        raise QAError(f"抽 {at:.2f} 秒处的帧没做成（ffmpeg 说：\n{tail}\n）。看看成片是不是坏的。")
    return bytes(done.stdout[: width * height])


# ---- 背景跳动：剪点前后两帧的整幅平移 ----


def _projection(frame: bytes, width: int, height: int) -> tuple[list[int], list[int]]:
    """一帧灰度图的列投影与行投影（每列/每行的亮度合计）。"""
    columns = [0] * width
    rows = [0] * height
    for y in range(height):
        base = y * width
        row_total = 0
        for x in range(width):
            value = frame[base + x]
            columns[x] += value
            row_total += value
        rows[y] = row_total
    return columns, rows


def _best_shift(before: list[int], after: list[int], limit: int) -> int:
    """两条投影之间的整幅平移：在 ±limit 里找平均差最小的那个；一样小时取平移小的。"""
    best_shift, best_cost = 0, float("inf")
    for shift in range(-limit, limit + 1):
        total, count = 0, 0
        for index, value in enumerate(before):
            other = index + shift
            if 0 <= other < len(after):
                total += abs(value - after[other])
                count += 1
        if not count:
            continue
        cost = total / count
        if cost < best_cost - 1e-9 or (abs(cost - best_cost) <= 1e-9 and abs(shift) < abs(best_shift)):
            best_shift, best_cost = shift, cost
    return best_shift


def projection_shift(before: bytes, after: bytes, width: int, height: int, limit: int = SHIFT_LIMIT) -> tuple[int, int]:
    """两帧小灰度图之间的整幅平移（水平，垂直），小图上的像素。"""
    before_col, before_row = _projection(before, width, height)
    after_col, after_row = _projection(after, width, height)
    return _best_shift(before_col, after_col, limit), _best_shift(before_row, after_row, limit)


def cut_points(keeps: list[tuple[float, float]], speed: float) -> list[float]:
    """成片时间线上的剪点（两段拼起来的接缝），秒。"""
    points: list[float] = []
    acc = 0.0
    for start, end in keeps[:-1]:
        acc += (end - start) / speed
        points.append(round(acc, 3))
    return points


def frame_rate(text: str) -> float:
    """probe.json 里的帧率（"30000/1001" 或 "25"）读成数字；读不出来按 25。"""
    try:
        if "/" in text:
            top, bottom = text.split("/", 1)
            rate = float(top) / float(bottom)
        else:
            rate = float(text)
    except (TypeError, ValueError, ZeroDivisionError):
        return 25.0
    return rate if rate > 0 else 25.0


def background_jitter(video: Path, joins: list[float], fps: float, width: int, height: int) -> list[Join]:
    """逐个剪点量背景跳动：接缝前后一帧的整幅平移，换算回原片分辨率的像素。"""
    if not joins:
        return []
    frame = 1.0 / fps
    found: list[Join] = []
    for at in joins:
        before = gray_frame(video, max(at - frame, 0.0))
        after = gray_frame(video, at)
        dx, dy = projection_shift(before, after, GRAY_W, GRAY_H)
        found.append(Join(at, round(dx * width / GRAY_W, 1), round(dy * height / GRAY_H, 1)))
    return found


# ---- 成片回查：重新转写出的新时间线，核对「该在的一个不少」 ----


def output_position(keeps: list[tuple[float, float]], speed: float, at: float) -> float | None:
    """原片时间线上的 at，在成片时间线上是第几秒；落在剪掉的段里返回 None。"""
    acc = 0.0  # 前面几段的原片长度合计（最后再一起照倍速缩）
    for start, end in keeps:
        if start <= at <= end:
            return round((acc + (at - start)) / speed, 3)
        acc += end - start
    return None


def expected_words(words: list[edl.Word], keeps: list[tuple[float, float]], speed: float) -> list[tuple[float, str]]:
    """剪完应该还在的词，带着它们在成片时间线上的位置（按词的中间时刻归段，跟落刀一个规矩）。"""
    expected: list[tuple[float, str]] = []
    for word in words:
        where = output_position(keeps, speed, word.middle)
        if where is not None and ngscan.spoken(word):
            expected.append((where, word.text))
    return expected


def _chars(pieces: list[str]) -> tuple[str, list[int]]:
    """把一串词连成一串字（标点不算），记下每个字是第几个词的。"""
    chars: list[str] = []
    owners: list[int] = []
    for index, text in enumerate(pieces):
        for char in ngscan.normalize(text):
            chars.append(char)
            owners.append(index)
    return "".join(chars), owners


def recheck(expected: list[tuple[float, str]], actual: list[tuple[float, float, str]]) -> Recheck:
    """拿成片重新转写出的词核对：该在的一个不少吗；多出来的（漏剪）也报。

    actual 是重新转写（新时间线）出的全部词（起，止，原文）。比对不看词怎么切（两次转写
    切词不一定一样），把两边各自连成一串字（标点不算），用 difflib 找对上多少；
    缺的（吞字的口子）与多出来的（漏剪的口子：该剪的还在）都按位置报出来，逐处听过才算完。
    """
    wanted, owners = _chars([text for _, text in expected])
    got, got_owners = _chars([text for _, _, text in actual])
    matched_chars = 0
    missing: list[tuple[float, str]] = []
    extra: list[tuple[float, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, wanted, got, autojunk=False).get_opcodes():
        if tag == "equal":
            matched_chars += i2 - i1
            continue
        if i2 > i1:  # 该在没在的
            missing.append((expected[owners[i1]][0], wanted[i1:i2]))
        if j2 > j1:  # 多出来的
            extra.append((actual[got_owners[j1]][0], got[j1:j2]))
    return Recheck(len(wanted), matched_chars, tuple(missing), tuple(extra))


# ---- 汇总：量完全部指标，写成 qa.json 要的内容 ----


def measure(
    video: Path,
    keeps: list[tuple[float, float]],
    speed: float,
    fps: float,
    width: int,
    height: int,
    expected: list[tuple[float, str]],
    actual: list[tuple[float, float, str]],
) -> dict[str, object]:
    """把技术指标与成片回查量全，返回 qa.json 要写的内容（疑点也列在里面）。"""
    loud, peak = loudness(video)
    start_diff, length_diff = av_sync(video)
    joins = background_jitter(video, cut_points(keeps, speed), fps, width, height)
    checked = recheck(expected, actual)
    problems: list[str] = []
    if peak is not None and peak > TRUE_PEAK_LIMIT:
        problems.append(f"真峰值 {peak:.1f} dBTP 超过了 {TRUE_PEAK_LIMIT} dBTP 的风险线（纯剪不动响度，发布前要压一压）")
    for name, diff in (("起步", start_diff), ("时长", length_diff)):
        if diff is not None and abs(diff) * 1000 > DRIFT_FLAG_MS:
            problems.append(f"声画{name}差了 {diff * 1000:.0f} 毫秒，超过 {DRIFT_FLAG_MS:.0f} 毫秒的线——听着可能口型对不上")
    worst = max((join.magnitude for join in joins), default=0.0)
    flagged = [join for join in joins if join.magnitude > JITTER_FLAG]
    if flagged:
        listed = "、".join(f"{join.at:.1f} 秒处 {join.magnitude:.0f}px" for join in flagged[:5])
        problems.append(f"{len(flagged)} 个剪点的背景跳动超过 {JITTER_FLAG:.0f}px：{listed}——逐个拖过去看一眼")
    if checked.missing:
        listed = "、".join(f"{at:.1f} 秒处「{text}」" for at, text in checked.missing[:5])
        problems.append(f"成片回查：该在的字缺了 {len(checked.missing)} 处：{listed}——重新转写出的新时间线上找不到它们，逐处听过再定")
    if checked.extra:
        listed = "、".join(f"{at:.1f} 秒处「{text}」" for at, text in checked.extra[:5])
        problems.append(f"成片回查：多出来 {len(checked.extra)} 处：{listed}——可能是漏剪（该剪的还在成片里），逐处听过再定")
    return {
        "版本": 1,
        "成片": video.name,
        "时长": duration(video),
        "响度": loud,
        "真峰值": peak,
        "目标响度": LOUDNESS_TARGET,
        "声画起步差": start_diff,
        "声画时长差": length_diff,
        "剪点": len(joins),
        "背景跳动": [{"成片时间": join.at, "水平": join.dx, "垂直": join.dy, "跳动": join.magnitude} for join in joins],
        "最大背景跳动": worst,
        "回查": {
            "应有多少字": checked.expected,
            "对上": checked.matched,
            "缺": [{"成片时间": at, "原文": text} for at, text in checked.missing],
            "多余": [{"成片时间": at, "原文": text} for at, text in checked.extra],
        },
        "疑点": problems,
    }
