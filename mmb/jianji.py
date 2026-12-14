"""剪口播：把录好的口播素材剪掉气口、重复与口误，出同比例的净剪成片。

剪辑决策（这段剪不剪）是 agent 照 SKILL.md 看着转写与 NG 候选做的；这个脚本管确定性的部分：

- 不带参数：把环境与账号档案（默认倍速、降噪、专名表）摆出来，告诉 agent 接下来怎么做。
- ``env``：只查环境——ffmpeg/ffprobe、faster-whisper、模型下没下过；缺了用中文说清怎么装。
- ``init 视频``：给一条素材建工程（probe.json、brief.json）并一次性分离缓存音频 audio.wav。原始视频只读。
- ``transcribe 工程``：读缓存音频，faster-whisper 转写成词级时间戳（简体提示语 + 专名表）。
- ``ng 工程``：读缓存音频量停顿、跑全片重叠窗口 NG 扫描（含重复与说错重说线索），候选逐条等 agent 标「剪 / 不剪 / 待确认」。
- ``apply 工程``：照标好的候选生成剪辑表（词边界落刀、碎片删除），写出 edl.json。
- ``cut-audio 工程``：纯音频快剪——只剪缓存音频出 cut-audio.m4a（不做视频编解码，几秒出结果，适合多轮迭代）。
- ``qa-audio 工程``：纯音频快审——重转写剪后音频，核对吞字、残余长气口与未剪干净的重复/重说。
- ``cut 工程``：音频确认定稿后，照最终剪辑表一次性回剪视频 cut.mp4——同比例、不动画面、不加字幕；倍速与降噪照 brief.json（默认都关）。
  剪点默认做 opencv 光流融合（没装 opencv 或失败就退回硬切；``--硬切`` 强制硬切）。
- ``verify 工程``：用 ffprobe 核视频成片——时长、比例、音轨、响度，并在工作日志留一条。
- ``qa 工程``：QA 三层里量得出来的部分——技术指标（响度、真峰值、声画漂移、背景跳动）+
  成片回查（把成片重新转写，拿新时间线核对——不信旧时间线）。语义评分是 agent 的活。
- ``preview 工程``：出审查页（交付物）：音频/视频双模式（只有 cut-audio 时出音频版，出了 cut.mp4 切视频版），
  顶部有对比统计与视图筛选，右侧逐行带词级时间戳、已剪行可试听原片片段，支持划词标错并一键提交给工作台（保留复制兜底）；
  顺手把内容记录（brain/shipin/）建起来或推进。确认前只给可播放预览：不清理工程、不覆盖旧版本。
- ``apply-marks 工程`` / ``amend 工程 --from-marks``：直接读取审查页一键提交的 review-marks.json 改剪辑表（也可手动 ``--剪 起-止 / --恢复 起-止``）。

硬边界（ADR-0003）：不改变原素材的比例与画面，不加字幕、不加动效；原始视频只读；
过程文件不进交付。倍速与降噪默认关，账号档案可开。只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import atomic, brain, deliverable, edl, fusion, ngscan, qa, shencha, shipin, xiangmu, zhuanxie
from .links import show
from .tools import RESTART, find_tool
from .usage import entry_command
from .zhuizigao import account_tables, parse_speed

SKILL = "mmb-jianji-koubo"

# 工程目录里的文件（都在会员素材旁边的 <名字>_剪辑/ 里，不进交付）。
PROBE_FILE = "probe.json"
BRIEF_FILE = "brief.json"
AUDIO_FILE = "audio.wav"
TRANSCRIPT_FILE = "raw_transcript.json"
PAUSES_FILE = "pauses.json"
CANDIDATES_FILE = "ng-candidates.json"
EDL_FILE = "edl.json"
CUT_AUDIO_FILE = "cut-audio.m4a"
CUT_AUDIO_TRANSCRIPT_FILE = "cut_audio_transcript.json"
QA_AUDIO_FILE = "qa-audio.json"
SOURCE_AUDIO_FILE = "source-audio.m4a"
MARKS_FILE = "review-marks.json"
CUT_FILE = "cut.mp4"

# 停顿的判定：低于 -32dB 的一段（换气也算进去）；短于 0.28 秒的不量（扫出来再按 0.4 秒筛）。
SILENCE_DB = "-32dB"
SILENCE_MIN = 0.28

# 成片时长的容差：重编码按帧对齐，跟剪辑表算出来的最多差这么多。
DURATION_TOLERANCE = 0.5

# 编码器：优先 libx264（画质好），没有就用 ffmpeg 自带的 mpeg4。
VIDEO_ENCODERS = ("libx264", "mpeg4")

# 剪点光流融合：每个剪点两侧各让出 4 帧，中间补 8 帧；成片时长不变。没装 opencv 就退回硬切。
FUSION_EDGE = 4
FUSION_FRAMES = 8


class EditError(Exception):
    """这一趟剪辑做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- 环境：ffmpeg / ffprobe / faster-whisper / 模型 ----


def ffmpeg_advice(missing: list[str]) -> str:
    """缺 ffmpeg / ffprobe 时按系统说怎么装。"""
    lines = [
        f"这台机器上还没有 {' 和 '.join(missing)}（剪视频要用的程序）。它不随 MMB 一起装，按你的系统装一下：",
        "  Ubuntu / Debian：sudo apt update && sudo apt install ffmpeg",
        "  macOS：先装 Homebrew（https://brew.sh），再 brew install ffmpeg",
        "  Windows：winget install ffmpeg",
        f"{RESTART}；然后重新运行一次刚才的命令。",
    ]
    return "\n".join(lines)


def require_ffmpeg(*names: str) -> None:
    """缺了哪个就用中文说清怎么装，不往后走。"""
    missing = [name for name in names if find_tool(name) is None]
    if missing:
        raise EditError(ffmpeg_advice(missing))


def ffmpeg_version() -> str:
    try:
        done = subprocess.run(["ffmpeg", "-version"], capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError:
        return "（读不出来）"
    first = (done.stdout or "").splitlines()[:1]
    return first[0].removeprefix("ffmpeg version").strip() if first else "（读不出来）"


def environment(home: Path) -> list[str]:
    """环境检查的几行结论：每一项在不在、缺了怎么办（只摆结论与去处，细节在各命令的报错里）。"""
    lines = []
    ffmpeg, ffprobe = find_tool("ffmpeg"), find_tool("ffprobe")
    if ffmpeg and ffprobe:
        lines.append(f"  - ffmpeg / ffprobe：在（{ffmpeg_version()}）")
    else:
        missing = [name for name, found in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not found]
        lines.append(f"  - {' 和 '.join(missing)}：没有。" + ffmpeg_advice(missing).split("\n", 1)[1])
    if zhuanxie.module_available():
        models = [f"{name}（{zhuanxie.MODELS[name].size}）" for name in zhuanxie.MODELS if zhuanxie.model_cached(name, home)]
        lines.append("  - faster-whisper：在；" + (f"下过模型：{'、'.join(models)}" if models else "模型还没下过，第一次转写时会自动联网下载"))
    else:
        lines.append("  - faster-whisper：没有。" + zhuanxie.install_advice().split("\n", 1)[1])
    return lines


# ---- 账号档案：默认倍速、降噪、专名表 ----


@dataclass(frozen=True)
class Policy:
    """账号档案里跟剪辑有关的口径：成片倍速（默认原速）、降噪（默认关）、专名表（转写提示用）。"""

    speed: float
    denoise: bool
    names: tuple[str, ...]
    notes: tuple[str, ...]


# 「降噪」这一栏写着要开的样子。
DENOISE_ON = re.compile(r"开|要|是|启用")
DENOISE_OFF = re.compile(r"关|不|停")


def read_policy(root: Path) -> Policy:
    """从账号档案读剪辑口径；没写、写错的用默认值（倍速原速、降噪关），并在说明里讲清。"""
    account = root / brain.ACCOUNT_PAGE
    notes: list[str] = []
    speed_text = brain.read_field(account, "默认倍速")
    speed = parse_speed(speed_text) if speed_text else None
    if speed is None:
        speed = 1.0
        if speed_text and re.search(r"-?\d", speed_text):
            notes.append(f"账号档案里的「默认倍速」看不懂（{speed_text}），按原速剪。它可以写成「1.1 倍速」或「保持原速」。")
    denoise_text = (brain.read_field(account, "降噪") or "").strip()
    denoise = False
    if denoise_text:
        if DENOISE_ON.search(denoise_text) and not DENOISE_OFF.search(denoise_text):
            denoise = True
        elif not DENOISE_OFF.search(denoise_text):
            notes.append(f"账号档案里的「降噪」看不懂（{denoise_text}），按不开处理。要写就写「开」或「关」。")
    names, _ = account_tables(root)
    return Policy(speed, denoise, tuple(name.right for name in names), tuple(notes))


# ---- ffprobe：量素材 ----


@dataclass(frozen=True)
class Probe:
    """一条素材的量出来的样子。display_width/height 是会员看到的方向（算了旋转）。"""

    source: str
    duration: float
    width: int
    height: int
    fps: str
    rotation: int
    display_width: int
    display_height: int
    has_audio: bool

    @property
    def orientation(self) -> str:
        return "竖屏" if self.display_height > self.display_width else ("横屏" if self.display_width > self.display_height else "方形")


def ffprobe_json(video: Path) -> dict[str, Any]:
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        tail = (done.stderr or "").strip().splitlines()[-1:]
        raise EditError(f"这条素材读不出来（ffprobe 说：{tail[0] if tail else '未知错误'}）。看看它是不是坏的、格式支不支持。")
    try:
        return json.loads(done.stdout or "{}")  # type: ignore[no-any-return]
    except ValueError as error:
        raise EditError("这条素材读不出来（ffprobe 的输出看不懂）。看看它是不是坏的。") from error


def probe_video(video: Path, need_sound: bool = True) -> Probe:
    """量一条素材：时长、尺寸、帧率、旋转、有没有音轨。

    need_sound 关掉时不要求有声音（封面从成片里取帧，成片有没有声音都不要紧）。
    """
    data = ffprobe_json(video)
    streams = data.get("streams", [])
    picture = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
    if picture is None:
        raise EditError("这条素材里没有画面（不是视频文件）。给它一条录好的口播视频。")
    sound = any(stream.get("codec_type") == "audio" for stream in streams)
    if need_sound and not sound:
        raise EditError("这条素材里没有声音。剪口播要听得到人说话，换一条带声音的素材。")
    rotation = 0
    for side in picture.get("side_data_list", []):
        if "rotation" in side:
            try:
                rotation = int(float(side["rotation"]))
            except (TypeError, ValueError):
                rotation = 0
    width, height = int(picture.get("width", 0)), int(picture.get("height", 0))
    swapped = abs(rotation) in (90, 270)
    try:
        duration = float(data.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        raise EditError("这条素材的时长读不出来。看看它是不是坏的。")
    return Probe(
        source=str(video),
        duration=round(duration, 3),
        width=width,
        height=height,
        fps=str(picture.get("avg_frame_rate") or picture.get("r_frame_rate") or ""),
        rotation=rotation,
        display_width=height if swapped else width,
        display_height=width if swapped else height,
        has_audio=sound,
    )


def probe_to_json(probe: Probe) -> dict[str, Any]:
    return {
        "source": probe.source,
        "duration": probe.duration,
        "width": probe.width,
        "height": probe.height,
        "fps": probe.fps,
        "rotation": probe.rotation,
        "display_width": probe.display_width,
        "display_height": probe.display_height,
    }


def probe_from_json(data: dict[str, Any]) -> Probe:
    return Probe(
        source=str(data["source"]),
        duration=float(data["duration"]),
        width=int(data["width"]),
        height=int(data["height"]),
        fps=str(data.get("fps", "")),
        rotation=int(data.get("rotation", 0)),
        display_width=int(data["display_width"]),
        display_height=int(data["display_height"]),
        has_audio=True,
    )


# ---- 工程目录与读写小工具 ----


def load_json(path: Path, what: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise EditError(f"工程里还没有 {path.name}（{what}）。照工序来：上一步没做。") from error
    except ValueError as error:
        raise EditError(f"工程里的 {path.name} 不是合法的 JSON（{error}）。它被改坏了——照工序把这一步重跑。") from error


def save_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require_project(given: str) -> Path:
    """工程目录：有 probe.json 才算一个工程。返回规范绝对路径，确保清单与工作台白名单一致。"""
    folder = Path(given).expanduser().resolve()
    if not (folder / PROBE_FILE).is_file():
        raise EditError(
            f"{given} 还不是一个剪辑工程（里面没有 {PROBE_FILE}）。先运行 init 给素材建工程：\n"
            f"  python3 jianji.py init <素材的位置>"
        )
    return folder


def transcript_words(project: Path) -> list[edl.Word]:
    data = load_json(project / TRANSCRIPT_FILE, "转写结果")
    return [edl.Word(start, end, text) for start, end, text in zhuanxie.words_of(data)]


# ---- 各命令 ----


def brief(home: Path) -> str:
    """不带参数：把环境与账号档案摆出来，告诉 agent 接下来怎么做。"""
    root = brain.folder(home)
    policy = read_policy(root)
    account = root / brain.ACCOUNT_PAGE
    lines = [
        "MMB 剪口播：把录好的口播剪掉气口、重复和口误，出同比例的净剪成片——不动画面、不加字幕。",
        "",
        "环境：",
        *environment(home),
        "",
        f"账号档案（{show(account)}）的剪辑口径：",
        f"  - 成片倍速：{'原速' if policy.speed == 1 else f'{policy.speed:g} 倍'}",
        f"  - 降噪：{'开' if policy.denoise else '关'}（默认关；会员说要开，在账号档案 frontmatter 写「降噪: 开」）",
        f"  - 专名表（转写提示用）：{'、'.join(policy.names) if policy.names else '（空的）'}",
    ]
    lines += [f"  注意：{note}" for note in policy.notes]
    lines += [
        "",
        "接下来（照 SKILL.md 的音频先行工序做）：",
        "- init <素材的位置>：建工程并一次性分离缓存音频 audio.wav（原始视频只读）。",
        "- transcribe <工程>：读缓存音频转写成词级时间戳；faster-whisper 或模型缺了会先说明、问会员，不自动装不自动下。",
        "- ng <工程>：读缓存音频量停顿 + 全片扫 NG 候选（含重复、说错重说、长停顿、拖长字、语气词）；你逐条标「剪 / 不剪 / 待确认」。",
        "- apply <工程>：照你标的生成剪辑表（词边界落刀）。",
        "- cut-audio <工程>：纯音频快剪出 cut-audio.m4a（不做视频编解码，几秒出结果）。",
        "- qa-audio <工程>：纯音频快审（重转写核对吞字、残余气口、残留重复），多轮把音频磨干净。",
        "- preview <工程>：出审查页（只有剪后音频时出音频版，出了 cut.mp4 时出视频版；支持原片片段试听与网页直接标错提交）。",
        "- apply-marks <工程> / amend <工程>：读网页提交的 review-marks.json（或 --剪 / --恢复）改剪辑表，改完秒跑 cut-audio 刷新审查页。",
        "- cut <工程>：音频确认定稿后，按最终剪辑表一次性回剪视频 cut.mp4（同比例、不动画面，剪点默认 opencv 光流融合）。",
        "- verify <工程>：ffprobe 核视频成片（时长、比例、音轨、响度），记一条工作日志。",
        "- qa <工程>：视频成片完整 QA（技术指标 + 成片回查；语义评分是你的活）。",
    ]
    return "\n".join(lines)


def env(home: Path) -> str:
    """只查环境。"""
    return "\n".join(["MMB 剪口播：环境检查。", "", *environment(home), "", "都齐了就能剪；缺什么照上面说的装，装完再运行一次。"])


def _ffmpeg_atomic(args_without_target: list[str], target: Path, what: str) -> None:
    """用同目录临时文件跑 ffmpeg，成功后原子换名，失败时清掉残片，绝不留下残损缓存文件。"""
    tmp = target.with_name(f".{target.stem}.tmp{target.suffix}")
    try:
        run_ffmpeg([*args_without_target, str(tmp)], what)
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _extract_audio(video: Path, target: Path) -> None:
    """一次性从原视频抽 16k 单声道 wav 缓存进工程；后续转写、量停顿、纯音频快剪都直接读它。"""
    _ffmpeg_atomic(
        ["-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"],
        target,
        "抽音频缓存",
    )


def _audio_source(folder: Path, probed: Probe) -> Path:
    """拿到工程里的音频缓存；老工程里还没有时顺手从原视频抽一次。"""
    cached = folder / AUDIO_FILE
    if cached.is_file():
        return cached
    source = Path(probed.source)
    if not source.is_file():
        raise EditError(f"工程里没有 {AUDIO_FILE}，原素材也找不到了（{probed.source}）。把原素材放回原位或重跑 init。")
    _extract_audio(source, cached)
    return cached


def init(home: Path, given: str, project_dir: str | None) -> str:
    """给一条素材建工程，并一次性分离缓存音频。"""
    require_ffmpeg("ffmpeg", "ffprobe")
    video = Path(given).expanduser()
    if not video.is_file():
        raise EditError(f"找不到这条素材：{given}。把它的位置原样给我（可以拖拽文件到对话里）。")
    video = video.resolve()
    folder = Path(project_dir).expanduser() if project_dir else video.parent / f"{video.stem}_剪辑"
    if (folder / PROBE_FILE).is_file():
        raise EditError(
            f"这个工程已经在了（{show(folder)}）。要重剪就直接照工序往下走；要推倒重来，先把整个工程目录删掉。"
        )
    probed = probe_video(video)
    policy = read_policy(brain.folder(home))
    folder.mkdir(parents=True, exist_ok=True)
    audio = folder / AUDIO_FILE
    _extract_audio(video, audio)
    save_json(folder / PROBE_FILE, probe_to_json(probed))
    save_json(
        folder / BRIEF_FILE,
        {
            "名字": video.stem,
            "倍速": policy.speed,
            "降噪": policy.denoise,
            "专名": list(policy.names),
            "说明": "倍速与降噪来自账号档案（默认原速、降噪关）；这条要改就改这个文件，改完照工序往下走。",
        },
    )
    lines = [
        f"工程建好了：{show(folder)}",
        f"  素材：{show(video)}（只读，不会动它）",
        f"  音频缓存：{show(audio)}（后面转写、量停顿、纯音频快剪都直接读它，不再反复解大视频）",
        f"  {probed.display_width}×{probed.display_height} {probed.orientation}，{probed.duration:.1f} 秒"
        + (f"，带 {probed.rotation} 度旋转信息（画面按会员看到的方向量）" if probed.rotation else ""),
        f"  口径：{'原速' if policy.speed == 1 else f'{policy.speed:g} 倍'}，降噪{'开' if policy.denoise else '关'}",
        "",
        "下一步：transcribe——把缓存音频转写成带词级时间戳的转写。",
    ]
    lines += [f"  注意：{note}" for note in policy.notes]
    return "\n".join(lines)


def transcribe(home: Path, given: str, model: str, allow_download: bool) -> str:
    """把素材（优先读缓存音频）转写成词级时间戳。"""
    require_ffmpeg("ffmpeg")
    if model not in zhuanxie.MODELS:
        known = "、".join(zhuanxie.MODELS)
        raise EditError(f"没有「{model}」这个模型，可以写的是：{known}。")
    folder = require_project(given)
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    brief_data = load_json(folder / BRIEF_FILE, "工程口径")
    names = [str(name) for name in brief_data.get("专名", [])]
    audio = _audio_source(folder, probed)
    try:
        written = zhuanxie.transcribe(
            audio,
            folder / TRANSCRIPT_FILE,
            model,
            names,
            allow_download,
            home,
            already_16k_wav=True,
            source_label=probed.source,
        )
    except zhuanxie.TranscribeError as error:
        raise EditError(str(error)) from error
    words = zhuanxie.words_of(written)
    sample = "".join(text for _, _, text in words[:24])
    return "\n".join(
        [
            f"转写好了：{show(folder / TRANSCRIPT_FILE)}",
            f"  模型 {written['model']}，{len(words)} 个词，语言 {written['language']}；开头是：「{sample}…」",
            "",
            "下一步：ng——全片扫一遍 NG 候选（重复、说错重说、长停顿、拖长字、语气词），你逐条标「剪 / 不剪 / 待确认」。",
            "先自己通读一遍转写：专名写对了没有（账号档案的专名表）；特别留意「说错一句话后重新说一遍」的口误重说。",
        ]
    )


def find_pauses(media: Path) -> list[tuple[float, float]]:
    """用 ffmpeg 量素材（或缓存音频）里的安静段（低于 -32dB）：返回（起，止）。"""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(media), "-af", f"silencedetect=noise={SILENCE_DB}:d={SILENCE_MIN}", "-f", "null", "-"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        raise EditError("量停顿没做成（ffmpeg 跑不下去）。看看素材是不是坏的。")
    starts = [float(found.group(1)) for found in re.finditer(r"silence_start: ([\d.]+)", done.stderr or "")]
    ends = [float(found.group(1)) for found in re.finditer(r"silence_end: ([\d.]+)", done.stderr or "")]
    return list(zip(starts, ends))


def ng(home: Path, given: str) -> str:
    """全片重叠窗口 NG 扫描：候选逐条等 agent 标。"""
    require_ffmpeg("ffmpeg")
    folder = require_project(given)
    if (folder / CANDIDATES_FILE).is_file():
        raise EditError(
            f"NG 候选已经在了（{show(folder / CANDIDATES_FILE)}）。它已经标过的话直接 apply；"
            "要重扫（比如转写重做了），先把这个文件删掉再运行 ng。"
        )
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    words = transcript_words(folder)
    if not words:
        raise EditError(f"转写里一个词都没有（{TRANSCRIPT_FILE}）。这条素材真的有人说话吗？先通读转写。")
    pauses = find_pauses(_audio_source(folder, probed))
    save_json(folder / PAUSES_FILE, {"pauses": [[round(s, 3), round(e, 3)] for s, e in pauses]})
    candidates = ngscan.scan(words, pauses)
    save_json(
        folder / CANDIDATES_FILE,
        {
            "版本": 1,
            "说明": "逐条标「决定」：剪 / 不剪 / 待确认。加一条自己发现的：照同样的样子加在「候选」里，类型写「手动」。",
            "候选": [
                {
                    "id": c.id,
                    "类型": c.kind,
                    "from": c.start,
                    "to": c.end,
                    "原文": c.text,
                    "建议": c.suggestion,
                    "理由": c.reason,
                    "决定": c.decision,
                }
                for c in candidates
            ],
        },
    )
    by_kind: dict[str, int] = {}
    for c in candidates:
        by_kind[c.kind] = by_kind.get(c.kind, 0) + 1
    listed = "、".join(f"{kind} {count} 条" for kind, count in by_kind.items()) or "一条都没有"
    return "\n".join(
        [
            f"NG 候选写好了：{show(folder / CANDIDATES_FILE)}（{listed}）",
            "",
            "接下来是你的活（脚本替不了）：照 SKILL.md 与 references/cut-rules.md 逐条定——",
            "- 每条听一下、对一下转写，把「决定」改成：剪 / 不剪 / 待确认。",
            "- 【核心必查】「说错重说」：说错一句话后重新说一遍，把前面错的那句整段删掉，留后面重说的完整版；通读整篇转写，机器没扫出来的口误重说按「手动」加进候选。",
            "- 重复默认删前留后（留最后一遍）；情绪停顿、结论前的呼吸留；拿不准的标「待确认」。",
            "- 你自己发现的口误、半句重起：照同样的格式加进「候选」，类型写「手动」，决定写「剪」。",
            "标完运行 apply → cut-audio → qa-audio（纯音频快剪快审，磨干净后再出最终视频）。",
        ]
    )


def removals_from(candidates: list[dict[str, Any]], words: list[edl.Word]) -> tuple[list[edl.Removal], list[str], list[str]]:
    """把标好的候选变成删除区间。返回（删除区间，待确认的条目，发现的小毛病）。"""
    removals: list[edl.Removal] = []
    pending: list[str] = []
    nits: list[str] = []
    for index, candidate in enumerate(candidates, start=1):
        if not isinstance(candidate, dict):
            raise EditError(f"候选文件里第 {index} 条不是一个对象（{{……}}）。照原来的格式改。")
        label = str(candidate.get("id", f"第 {index} 条"))
        decision = str(candidate.get("决定", "待确认")).strip()
        kind = str(candidate.get("类型", "手动"))
        if decision not in ngscan.DECISIONS:
            nits.append(f"{label}（{kind}）的「决定」是「{decision}」，只认 剪 / 不剪 / 待确认——这条按「待确认」处理。")
            decision = "待确认"
        try:
            start, end = float(candidate["from"]), float(candidate["to"])
        except (KeyError, TypeError, ValueError) as error:
            raise EditError(f"候选 {label} 的 from/to 看不懂：每条都要有 from 和 to 两个数字（原片时间线上的秒）。") from error
        if end <= start:
            raise EditError(f"候选 {label} 的区间不对（from {start} 不在 to {end} 前面）：from 要比 to 小。")
        text = str(candidate.get("原文", ""))
        if decision == "剪":
            removals.append(edl.Removal(start, end, kind, text, compress=(kind == edl.KIND_PAUSE)))
        elif decision == "待确认":
            pending.append(f"  - {label}（{kind}，{start:.1f}–{end:.1f} 秒）：{text or candidate.get('理由', '')}")
    return removals, pending, nits


def apply(home: Path, given: str) -> str:
    """照标好的候选生成剪辑表。"""
    folder = require_project(given)
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    words = transcript_words(folder)
    data = load_json(folder / CANDIDATES_FILE, "NG 候选")
    candidates = data.get("候选")
    if not isinstance(candidates, list):
        raise EditError(f"{CANDIDATES_FILE} 里没有「候选」这个数组。它被改坏了——删掉它重跑 ng。")
    removals, pending, nits = removals_from(candidates, words)
    brief_data = load_json(folder / BRIEF_FILE, "工程口径")
    speed, denoise = float(brief_data.get("倍速", 1.0)), bool(brief_data.get("降噪", False))
    edit = edl.build_edit(probed.duration, words, removals)
    save_json(
        folder / EDL_FILE,
        {
            "source": probed.source,
            "duration": probed.duration,
            "speed": speed,
            "denoise": denoise,
            "keep": [{"from": keep.start, "to": keep.end} for keep in edit.keeps],
            "removed": [{"from": r.start, "to": r.end, "kind": r.kind, "text": r.text} for r in edit.removed],
        },
    )
    for stale in (qa.QA_FILE, qa.CUT_TRANSCRIPT_FILE, QA_AUDIO_FILE, CUT_AUDIO_TRANSCRIPT_FILE):
        (folder / stale).unlink(missing_ok=True)
    by_kind: dict[str, tuple[int, float]] = {}
    for r in edit.removed:
        count, seconds = by_kind.get(r.kind, (0, 0.0))
        by_kind[r.kind] = (count + 1, seconds + (r.end - r.start))
    lines = [
        f"剪辑表写好了：{show(folder / EDL_FILE)}",
        f"  原片 {probed.duration:.1f} 秒 → 成片约 {edl.edit_length(edit, speed):.1f} 秒（{len(edit.keeps)} 段拼成"
        + (f"，{speed:g} 倍速" if speed != 1 else "")
        + "）",
    ]
    lines += [f"  剪掉·{kind}：{count} 段，共 {seconds:.1f} 秒" for kind, (count, seconds) in by_kind.items()]
    if not edit.removed:
        lines.append("  一段也没剪（没有标「剪」的候选，或者标了的都落在了词缝里）。")
    lines += [f"  注意：{note}" for note in edit.notes]
    lines += [f"  小毛病：{nit}" for nit in nits]
    if pending:
        lines += ["", f"待确认 {len(pending)} 条（这次按不剪处理，交付时要跟会员说清楚）：", *pending]
    lines += ["", "下一步：建议先跑 cut-audio（几秒出纯音频预览）→ qa-audio / preview，音频定稿后再跑 cut 一次性回剪视频。"]
    return "\n".join(lines)


def run_ffmpeg(args: list[str], what: str) -> None:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-y", *args], capture_output=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode != 0:
        tail = "\n".join((done.stderr or "").strip().splitlines()[-6:])
        raise EditError(f"{what}没做成（ffmpeg 说：\n{tail}\n）。把这段给诊断（/mmb-zhenduan）看。")


def pick_encoder() -> str:
    done = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, encoding="utf-8", errors="replace", check=False)
    available = done.stdout or ""
    for encoder in VIDEO_ENCODERS:
        if re.search(rf"^\s*V\S+\s+{re.escape(encoder)}\b", available, re.MULTILINE):
            return encoder
    raise EditError("这台机器的 ffmpeg 没有一个能用的视频编码器（libx264、mpeg4 都没有）。换个完整的 ffmpeg（见 env 的装法）。")


def _encode(inputs: list[Path], filters: list[str], speed: float, denoise: bool, target: Path) -> None:
    """把拼好的片段（或一条原片）按倍速/降噪出成片。"""
    args: list[str] = []
    for source in inputs:
        args += ["-i", str(source)]
    video_chain, audio_chain = "[cv]", "[ca]"
    if denoise:
        filters.append(f"{audio_chain}afftdn[dn]")
        audio_chain = "[dn]"
    if speed != 1.0:
        filters.append(f"{video_chain}setpts=PTS/{speed}[sv]")
        filters.append(f"{audio_chain}atempo={speed}[sa]")
        video_chain, audio_chain = "[sv]", "[sa]"
    encoder = pick_encoder()
    codec_args = ["-c:v", encoder, "-preset", "veryfast", "-crf", "18"] if encoder == "libx264" else ["-c:v", encoder, "-q:v", "3"]
    run_ffmpeg(
        [
            *args,
            "-filter_complex", ";".join(filters),
            "-map", video_chain, "-map", audio_chain,
            *codec_args,
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k",
            "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart",
            str(target),
        ],
        "剪成片",
    )


def _cut_hard(probed: Probe, keeps: Sequence[tuple[float, float]], speed: float, denoise: bool, target: Path) -> None:
    """硬切：原片按剪辑表 trim 后直接 concat（原来的做法）。"""
    filters: list[str] = []
    for index, (start, end) in enumerate(keeps):
        filters.append(f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{index}]")
        filters.append(f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{index}]")
    joined = "".join(f"[v{index}][a{index}]" for index in range(len(keeps)))
    filters.append(f"{joined}concat=n={len(keeps)}:v=1:a=1[cv][ca]")
    _encode([Path(probed.source)], filters, speed, denoise, target)


def _clip(source: Path, start: float, end: float, rate: float, out: Path) -> None:
    """从原片抽一段，统一成 48k 立体声、同一帧率，给后面拼接用。"""
    run_ffmpeg(
        [
            "-i", str(source), "-ss", f"{start:.3f}", "-to", f"{end:.3f}",
            "-map", "0:v", "-map", "0:a", "-r", f"{rate:.6f}",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2",
            str(out),
        ],
        "抽片段",
    )


def _cut_fused(probed: Probe, keeps: Sequence[tuple[float, float]], speed: float, denoise: bool, target: Path) -> None:
    """光流融合：每个剪点两侧各让出 FUSION_EDGE 帧，中间补 FUSION_FRAMES 帧过渡；时长不变。"""
    rate = qa.frame_rate(probed.fps)
    edge = FUSION_EDGE / rate
    work = target.parent / "fusion"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    clips: list[Path] = []
    for index, (start, end) in enumerate(keeps):
        first, last = index == 0, index == len(keeps) - 1
        clip_start = start + (edge if not first else 0)
        clip_end = end - (edge if not last else 0)
        if clip_end - clip_start <= 0.15:
            raise fusion.FusionError(f"第 {index + 1} 段太短（{clip_end - clip_start:.2f} 秒），不够让出过渡帧。")
        clip = work / f"keep{index}.mp4"
        _clip(Path(probed.source), clip_start, clip_end, rate, clip)
        clips.append(clip)
        if last:
            continue
        a_frame = work / f"a{index}.png"
        b_frame = work / f"b{index}.png"
        run_ffmpeg(["-i", probed.source, "-ss", f"{end - 1 / rate:.3f}", "-frames:v", "1", str(a_frame)], "取前段末帧")
        run_ffmpeg(["-i", probed.source, "-ss", f"{keeps[index + 1][0]:.3f}", "-frames:v", "1", str(b_frame)], "取后段首帧")
        frames = fusion.bridge(a_frame, b_frame, work / f"bridge{index}", FUSION_FRAMES)
        bridge_video = work / f"bridge{index}-v.mp4"
        run_ffmpeg(
            [
                "-framerate", f"{rate:.6f}", "-i", str(frames[0].parent / "frame%03d.png"),
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p", "-r", f"{rate:.6f}",
                str(bridge_video),
            ],
            "编过渡帧",
        )
        bridge_audio = work / f"bridge{index}-a.m4a"
        run_ffmpeg(
            ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{FUSION_FRAMES / rate:.3f}", "-c:a", "aac", "-b:a", "160k", str(bridge_audio)],
            "配过渡静音",
        )
        bridge = work / f"bridge{index}.mp4"
        run_ffmpeg(["-i", str(bridge_video), "-i", str(bridge_audio), "-c", "copy", "-shortest", str(bridge)], "合过渡")
        clips.append(bridge)
    filters = ["".join(f"[{index}:v][{index}:a]" for index in range(len(clips))) + f"concat=n={len(clips)}:v=1:a=1[cv][ca]"]
    _encode(clips, filters, speed, denoise, target)


def cut_audio(home: Path, given: str) -> str:
    """纯音频快剪：只按当前剪辑表剪缓存的 audio.wav 出 cut-audio.m4a，不做视频编解码，几秒出结果。"""
    require_ffmpeg("ffmpeg", "ffprobe")
    folder = require_project(given)
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    keeps = [(float(item["from"]), float(item["to"])) for item in table.get("keep", [])]
    if not keeps:
        raise EditError(f"{EDL_FILE} 里没有要留的段。照工序来：先 apply。")
    speed = float(table.get("speed", 1.0))
    denoise = bool(table.get("denoise", False))
    audio = _audio_source(folder, probed)
    filters: list[str] = []
    for index, (start, end) in enumerate(keeps):
        filters.append(f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{index}]")
    joined = "".join(f"[a{index}]" for index in range(len(keeps)))
    filters.append(f"{joined}concat=n={len(keeps)}:v=0:a=1[ca]")
    chain = "[ca]"
    if denoise:
        filters.append(f"{chain}afftdn[dn]")
        chain = "[dn]"
    if speed != 1.0:
        filters.append(f"{chain}atempo={speed}[sa]")
        chain = "[sa]"
    target = folder / CUT_AUDIO_FILE
    _ffmpeg_atomic(
        [
            "-i", str(audio),
            "-filter_complex", ";".join(filters),
            "-map", chain,
            "-c:a", "aac", "-b:a", "128k",
            "-ar", "48000", "-ac", "1",
            "-movflags", "+faststart",
        ],
        target,
        "剪音频",
    )
    expected = edl.edit_length(edl.Edit(tuple(edl.Keep(s, e) for s, e in keeps), (), ()), speed)
    actual_dur = qa.duration(target)
    stale: list[str] = []
    for name in (QA_AUDIO_FILE, CUT_AUDIO_TRANSCRIPT_FILE):
        old = folder / name
        if old.is_file():
            old.unlink()
            stale.append(name)
    dur_text = f"{actual_dur:.1f} 秒（按剪辑表算约 {expected:.1f} 秒）" if actual_dur is not None else f"约 {expected:.1f} 秒"
    return "\n".join(
        [
            f"剪后音频出来了：{show(target)}",
            f"  纯音频预览（不动大视频），{dur_text}"
            + (f"，{speed:g} 倍速" if speed != 1 else "")
            + ("，做了降噪" if denoise else ""),
            *([f"  时间线变了：旧的 {'、'.join(stale)} 作废了，qa-audio 会重新量、重新转写。"] if stale else []),
            "",
            "下一步：qa-audio（音频快审：查吞字、残余气口、未剪干净的重复），或直接 preview 出音频版审查页；确认定稿后再跑 cut 一次性回剪视频。",
        ]
    )


def qa_audio(home: Path, given: str, model: str, allow_download: bool) -> str:
    """纯音频快审：重转写剪后音频，核对吞字/多余字、残余长气口与未剪干净的重复/重说。"""
    require_ffmpeg("ffmpeg", "ffprobe")
    if model not in zhuanxie.MODELS:
        known = "、".join(zhuanxie.MODELS)
        raise EditError(f"没有「{model}」这个模型，可以写的是：{known}。")
    folder = require_project(given)
    target = folder / CUT_AUDIO_FILE
    if not target.is_file():
        raise EditError(f"工程里还没有 {CUT_AUDIO_FILE}。照工序来：先 cut-audio。")
    table = load_json(folder / EDL_FILE, "剪辑表")
    keeps = [(float(item["from"]), float(item["to"])) for item in table.get("keep", [])]
    if not keeps:
        raise EditError(f"{EDL_FILE} 里没有要留的段。照工序来：先 apply。")
    speed = float(table.get("speed", 1.0))
    brief_data = load_json(folder / BRIEF_FILE, "工程口径")
    names = [str(name) for name in brief_data.get("专名", [])]
    cut_transcript = folder / CUT_AUDIO_TRANSCRIPT_FILE
    redone: list[str] = []
    if not cut_transcript.is_file():
        try:
            zhuanxie.transcribe(target, cut_transcript, model, names, allow_download, home)
        except zhuanxie.TranscribeError as error:
            raise EditError(str(error)) from error
        redone.append("剪后音频重新转写了一遍（快审只信新转写出的时间线，不信旧的）。")
    expected = qa.expected_words(transcript_words(folder), keeps, speed)
    actual = zhuanxie.words_of(load_json(cut_transcript, "剪后音频的重新转写"))
    checked = qa.recheck(expected, actual)
    dur = qa.duration(target)
    expected_len = edl.edit_length(edl.Edit(tuple(edl.Keep(s, e) for s, e in keeps), (), ()), speed)
    loud, peak = qa.loudness(target)
    residual_pauses = [
        {"成片时间": round(start, 3), "止": round(end, 3), "时长": round(end - start, 2)}
        for start, end in find_pauses(target)
        if end - start > ngscan.PAUSE_MIN
    ]
    actual_words = [edl.Word(start, end, text) for start, end, text in actual]
    repeat_covered: set[int] = set()
    residual_repeats: list[dict[str, object]] = []
    for head, tail, size in ngscan.repeats(actual_words):
        repeat_covered.update(range(head, tail + 1))
        repeat_covered.update(range(tail + 1, min(len(actual_words), tail + 1 + size)))
        residual_repeats.append(
            {
                "类型": "重复",
                "成片时间": round(actual_words[head].start, 3),
                "止": round(actual_words[tail].end, 3),
                "原文": "".join(w.text for w in actual_words[head : tail + 1]).strip(),
            }
        )
    for head, tail, _, _ in ngscan.restarts(actual_words, repeat_covered):
        residual_repeats.append(
            {
                "类型": "说错重说",
                "成片时间": round(actual_words[head].start, 3),
                "止": round(actual_words[tail].end, 3),
                "原文": "".join(w.text for w in actual_words[head : tail + 1]).strip(),
            }
        )
    problems: list[str] = []
    if peak is not None and peak > qa.TRUE_PEAK_LIMIT:
        problems.append(f"真峰值 {peak:.1f} dBTP 超过了 {qa.TRUE_PEAK_LIMIT} dBTP 风险线")
    if checked.missing:
        listed = "、".join(f"{at:.1f} 秒处「{text}」" for at, text in checked.missing[:5])
        problems.append(f"吞字嫌疑：该在的字缺了 {len(checked.missing)} 处（{listed}）")
    if checked.extra:
        listed = "、".join(f"{at:.1f} 秒处「{text}」" for at, text in checked.extra[:5])
        problems.append(f"漏剪嫌疑：多出来 {len(checked.extra)} 处（{listed}）")
    if residual_pauses:
        listed = "、".join(f"{p['成片时间']:.1f} 秒处 {p['时长']} 秒" for p in residual_pauses[:5])
        problems.append(f"残余气口：{len(residual_pauses)} 处超过 {ngscan.PAUSE_MIN} 秒（{listed}）")
    if residual_repeats:
        listed = "、".join(f"{r['成片时间']:.1f} 秒处「{r['原文']}」" for r in residual_repeats[:5])
        problems.append(f"疑似残留重复/口误重说：{len(residual_repeats)} 处（{listed}）")
    report: dict[str, object] = {
        "版本": 1,
        "成片": target.name,
        "时长": dur,
        "预计时长": expected_len,
        "响度": loud,
        "真峰值": peak,
        "回查": {
            "应有多少字": checked.expected,
            "对上": checked.matched,
            "缺": [{"成片时间": at, "原文": text} for at, text in checked.missing],
            "多余": [{"成片时间": at, "原文": text} for at, text in checked.extra],
        },
        "残余气口": residual_pauses,
        "疑似残留重复": residual_repeats,
        "疑点": problems,
    }
    save_json(folder / QA_AUDIO_FILE, report)
    lines = [
        f"音频快审完了：{show(folder / QA_AUDIO_FILE)}",
        f"  时长 {f'{dur:.1f}' if dur is not None else '?'} 秒（剪辑表算约 {expected_len:.1f} 秒）"
        f" · 响度 {f'{loud:.1f} LUFS' if loud is not None else '（量不出来）'}"
        f" · 真峰值 {f'{peak:.1f} dBTP' if peak is not None else '（量不出来）'}",
        f"  回查：该在的 {checked.expected} 个字，对上 {checked.matched}"
        + ("——一个不少" if checked.expected == checked.matched and not checked.extra else f"，缺 {len(checked.missing)} 处、多出来 {len(checked.extra)} 处"),
        f"  残余长气口（>{ngscan.PAUSE_MIN}s）：{len(residual_pauses)} 处 · 疑似残留重复：{len(residual_repeats)} 处",
    ]
    if problems:
        lines.append("  疑点（继续调剪辑表，再跑 cut-audio → qa-audio 磨干净）：")
        lines += [f"    - {problem}" for problem in problems]
    else:
        lines.append("  疑点：没有。音频干净了。")
    lines += redone
    lines += [
        "",
        "下一步：还有问题就改候选/用 amend 调剪辑表，秒跑 cut-audio → qa-audio 继续磨；磨干净了跑 preview 出音频版审查页给会员确认，确认后再跑 cut 一次性出最终视频。",
    ]
    return "\n".join(lines)


def cut(home: Path, given: str, hard: bool = False) -> str:
    """照剪辑表出成片：同比例拼接，可选倍速与降噪（默认都关）。能做光流融合就做，失败退回硬切。"""
    require_ffmpeg("ffmpeg", "ffprobe")
    folder = require_project(given)
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    keeps = [(float(item["from"]), float(item["to"])) for item in table.get("keep", [])]
    if not keeps:
        raise EditError(f"{EDL_FILE} 里没有要留的段。照工序来：先 apply。")
    speed = float(table.get("speed", 1.0))
    denoise = bool(table.get("denoise", False))
    target = folder / CUT_FILE
    fused = False
    note = ""
    if not hard and fusion.available() and len(keeps) >= 2:
        try:
            _cut_fused(probed, keeps, speed, denoise, target)
            fused = True
        except (fusion.FusionError, EditError) as error:
            if target.exists():
                target.unlink()
            note = f"  注意：光流融合没做成（{error}），这次按硬切出片。\n"
    if not fused:
        _cut_hard(probed, keeps, speed, denoise, target)
    expected = edl.edit_length(edl.Edit(tuple(edl.Keep(s, e) for s, e in keeps), (), ()), speed)
    stale: list[str] = []
    for name in (qa.QA_FILE, qa.CUT_TRANSCRIPT_FILE):
        old = folder / name
        if old.is_file():
            old.unlink()  # 时间线变了：旧的 QA 与成片转写作废，qa 会重新量、重新转写（不信旧时间线）
            stale.append(name)
    if fused:
        fusion_line = f"  剪点：{len(keeps) - 1} 处做了光流融合（每处补 {FUSION_FRAMES} 帧，成片时长不变）"
    elif hard:
        fusion_line = "  剪点：按硬切拼接（这次指定了 --硬切）"
    elif not fusion.available():
        fusion_line = "  剪点：按硬切拼接（没装 opencv；装上 opencv-python-headless 会自动做光流融合）"
    else:
        fusion_line = "  剪点：按硬切拼接"
    return "\n".join(
        [
            f"成片出来了：{show(target)}",
            f"  {probed.display_width}×{probed.display_height} {probed.orientation}（跟原素材一样），约 {expected:.1f} 秒"
            + (f"，{speed:g} 倍速" if speed != 1 else "")
            + ("，做了降噪" if denoise else ""),
            fusion_line,
            note.rstrip(),
            *([f"  时间线变了：旧的 {'、'.join(stale)} 作废了，qa 会重新量、重新转写。"] if stale else []),
            "",
            "下一步：verify——用 ffprobe 核一遍（时长、比例、音轨、响度），再拿去给会员看。",
        ]
    )


def verify(home: Path, given: str) -> str:
    """用 ffprobe 核成片：时长、比例、音轨、响度。过了就在工作日志留一条。"""
    require_ffmpeg("ffmpeg", "ffprobe")
    folder = require_project(given)
    target = folder / CUT_FILE
    if not target.is_file():
        raise EditError(f"工程里还没有 {CUT_FILE}。照工序来：先 cut。")
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    speed = float(table.get("speed", 1.0))
    expected = sum(float(item["to"]) - float(item["from"]) for item in table.get("keep", [])) / speed
    result = probe_video(target)
    problems: list[str] = []
    if abs(result.duration - expected) > DURATION_TOLERANCE:
        problems.append(f"时长不对：剪辑表算出来是 {expected:.1f} 秒，成片是 {result.duration:.1f} 秒")
    if (result.display_width, result.display_height) != (probed.display_width, probed.display_height):
        problems.append(
            f"比例变了：原素材是 {probed.display_width}×{probed.display_height}，成片是 {result.display_width}×{result.display_height}"
            "——纯剪的硬边界就是不动比例，这版不能要"
        )
    if not result.has_audio:
        problems.append("成片没有声音")
    if problems:
        raise EditError("成片没通过核对：\n" + "\n".join(f"  - {problem}" for problem in problems) + "\n这版不能给会员。回到剪辑表查问题。")
    loud, peak = qa.loudness(target)
    loudness_line = ""
    if loud is not None:
        loudness_line = f"  响度：{loud:.1f} LUFS"
        if peak is not None:
            loudness_line += f"，真峰值 {peak:.1f} dBTP"
            if peak > qa.TRUE_PEAK_LIMIT:
                loudness_line += f"（真峰值超过了 {qa.TRUE_PEAK_LIMIT} dBTP 的风险线，发布前要压一压——纯剪不动响度，照实报给会员）"
        loudness_line += "\n"
    unlogged = ""
    try:
        brain.log(
            home,
            "剪口播",
            f"剪完《{Path(probed.source).stem}》：原片 {probed.duration:.0f} 秒 → 成片 {result.duration:.0f} 秒，"
            f"剪了 {len(table.get('removed', []))} 段",
        )
    except brain.BrainError as error:
        unlogged = f"工作日志没记上（{error}），不影响成片；跟会员说一声，问问就看不到「最近剪了口播」这一条。\n"
    return (
        f"成片核对通过：{show(target)}\n"
        f"  时长 {result.duration:.1f} 秒（剪辑表算的是 {expected:.1f} 秒，对得上）\n"
        f"  {result.display_width}×{result.display_height} {result.orientation}，跟原素材一个样——没动比例、没动画面\n"
        f"{loudness_line}"
        f"{unlogged}\n"
        "下一步：qa——QA 三层里量得出来的部分（技术指标 + 成片回查；语义评分是你的活），然后 preview 出审查页给会员。"
    )


# ---- qa：技术指标 + 成片回查（语义评分是 agent 的活，照 references/qa-rules.md） ----


def quality(home: Path, given: str, model: str, allow_download: bool) -> str:
    """QA 三层里量得出来的部分：技术指标（响度、真峰值、声画漂移、背景跳动）+ 成片回查。

    回查是硬纪律：把剪完的成片重新转写一遍，拿新时间线核对「该在的一个不少」——不信旧时间线。
    语义评分（100 分制）是 agent 的判断活：照 skill 的 references/qa-rules.md 做，脚本把数字摆给它。
    """
    require_ffmpeg("ffmpeg", "ffprobe")
    folder = require_project(given)
    target = folder / CUT_FILE
    if not target.is_file():
        raise EditError(f"工程里还没有 {CUT_FILE}。照工序来：先 cut。")
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    keeps = [(float(item["from"]), float(item["to"])) for item in table.get("keep", [])]
    if not keeps:
        raise EditError(f"{EDL_FILE} 里没有要留的段。照工序来：先 apply。")
    speed = float(table.get("speed", 1.0))
    brief_data = load_json(folder / BRIEF_FILE, "工程口径")
    names = [str(name) for name in brief_data.get("专名", [])]
    cut_transcript = folder / qa.CUT_TRANSCRIPT_FILE
    redone: list[str] = []
    if not cut_transcript.is_file():
        try:
            zhuanxie.transcribe(target, cut_transcript, model, names, allow_download, home)
        except zhuanxie.TranscribeError as error:
            raise EditError(str(error)) from error
        redone.append("成片重新转写了一遍（回查只信新转写出的时间线，不信旧的——这条是硬纪律）。")
    expected = qa.expected_words(transcript_words(folder), keeps, speed)
    actual = zhuanxie.words_of(load_json(cut_transcript, "成片的重新转写"))
    report = qa.measure(target, keeps, speed, qa.frame_rate(probed.fps), probed.width, probed.height, expected, actual)
    save_json(folder / qa.QA_FILE, report)
    checked = report["回查"]
    assert isinstance(checked, dict)
    loud, peak = report["响度"], report["真峰值"]
    lines = [
        f"QA 量完了：{show(folder / qa.QA_FILE)}",
        f"  时长 {report['时长']} 秒 · 响度 {f'{loud:.1f} LUFS' if loud is not None else '（量不出来）'}（目标约 {qa.LOUDNESS_TARGET:.0f}）"
        f" · 真峰值 {f'{peak:.1f} dBTP' if peak is not None else '（量不出来）'}",
        f"  声画漂移：起步 {_ms(report['声画起步差'])}，时长 {_ms(report['声画时长差'])}",
        f"  背景跳动：{report['剪点']} 个剪点，最大 {report['最大背景跳动']:.1f}px（超过 {qa.JITTER_FLAG:.0f}px 要逐个拖过去看）",
        f"  成片回查：该在的 {checked['应有多少字']} 个字，对上 {checked['对上']}"
        + ("——一个不少" if checked["应有多少字"] == checked["对上"] and not checked["多余"] else f"，缺 {len(checked['缺'])} 处、多出来 {len(checked['多余'])} 处"),
    ]
    problems = report["疑点"]
    assert isinstance(problems, list)
    if problems:
        lines.append("  疑点（逐条跟会员说清楚，听过再交付）：")
        lines += [f"    - {problem}" for problem in problems]
    else:
        lines.append("  疑点：没有。")
    lines += redone
    lines += [
        "",
        "接下来是你的活（脚本替不了）——语义评分（100 分制，三层里的第二层）：",
        "- 照本 skill 的 references/qa-rules.md 逐条过：漏剪误剪、句子完整、专名、CTA、听感。",
        "- 把技术指标（上面的数字）与语义评分写成 QA 主稿（Markdown，放工程里——过程文件不进交付），",
        "  运行 /mmb-baogao 渲染成报告，会员在工作台的「报告」里能看。",
        "- 然后 preview 出审查页给会员：确认前只给可播放预览，不清理工程、不覆盖旧版本。",
    ]
    return "\n".join(lines)


def _ms(seconds: object) -> str:
    """声画漂移的秒读成毫秒的说法。"""
    if not isinstance(seconds, (int, float)):
        return "（读不出来）"
    return f"{seconds * 1000:+.0f} 毫秒"


# ---- preview：出审查页（确认前只给可播放预览，不清理工程、不覆盖旧版本） ----


def removed_summary(removed: list[dict[str, Any]]) -> list[str]:
    """「删了什么」的汇总：重复 2 段共 0.5 秒、长停顿 1 段共 1.9 秒……"""
    by_kind: dict[str, tuple[int, float]] = {}
    for entry in removed:
        try:
            kind, start, end = str(entry.get("kind", "剪掉")), float(entry["from"]), float(entry["to"])
        except (KeyError, TypeError, ValueError):
            continue
        count, seconds = by_kind.get(kind, (0, 0.0))
        by_kind[kind] = (count + 1, seconds + (end - start))
    return [f"{kind} {count} 段共 {seconds:.1f} 秒" for kind, (count, seconds) in by_kind.items()]


def _segments(data: Any) -> list[list[edl.Word]]:
    """转写结果按话分成一段段的词（审查页的行按话切）。"""
    segments: list[list[edl.Word]] = []
    for segment in data.get("segments", []):
        words = [edl.Word(float(word["start"]), float(word["end"]), str(word["word"])) for word in segment.get("words", [])]
        if words:
            segments.append(words)
    return segments


def pending_of(folder: Path) -> list[str]:
    """NG 候选里「待确认」的条目（这次没剪，交付时要跟会员说清楚）。"""
    try:
        data = load_json(folder / CANDIDATES_FILE, "NG 候选")
    except EditError:
        return []
    pending: list[str] = []
    for candidate in data.get("候选", []):
        if isinstance(candidate, dict) and str(candidate.get("决定", "")).strip() == "待确认":
            pending.append(
                f"{candidate.get('id', '（没编号）')}（{candidate.get('类型', '?')}，{candidate.get('from', '?')}–{candidate.get('to', '?')} 秒）："
                f"{candidate.get('原文') or candidate.get('理由', '')}"
            )
    return pending


def _ensure_source_audio(folder: Path, probed: Probe) -> Path | None:
    """准备给审查页试听已剪段落用的精简原音频（m4a，缓存复用）。拿不到就不挡住出审查页。"""
    target = folder / SOURCE_AUDIO_FILE
    if target.is_file():
        return target
    try:
        audio = _audio_source(folder, probed)
        _ffmpeg_atomic(
            ["-i", str(audio), "-c:a", "aac", "-b:a", "64k", "-ar", "24000", "-ac", "1", "-movflags", "+faststart"],
            target,
            "生成原片试听音频",
        )
    except EditError:
        return None
    return target if target.is_file() else None


def _script_page(home: Path, script_ref: str) -> Path | None:
    """--逐字稿 给的大脑页面：绝对路径、brain/zhuizigao/...、zhuizigao/... 或只给文件名都认。"""
    text = script_ref.strip()
    if not text:
        return None
    candidates = [
        Path(text).expanduser(),
        home / ".mmb" / text,
        brain.folder(home) / text,
        brain.folder(home) / "zhuizigao" / Path(text).name,
    ]
    return next((spot for spot in candidates if spot.is_file()), None)


def resolve_preview_project(
    home: Path,
    name: str,
    script_ref: str | None,
    explicit: str = "",
    record: Path | None = None,
    platform: str = "",
) -> str:
    """审查页这条作品挂到哪个项目：显式指定优先，其次逐字稿挂的项目/选题、内容记录挂的项目，最后按标题找/建。"""
    chosen = explicit.strip()
    topic = ""
    script_project = ""
    if script_ref:
        page = _script_page(home, script_ref)
        if page is not None:
            script_project = brain.read_field(page, "项目") or ""
            if not script_project:
                topic = brain.read_field(page, "关联选题") or ""
        else:
            topic = script_ref
    record_project = ""
    if record is not None and record.is_file():
        record_project = brain.read_field(record, "项目") or ""
    if not chosen:
        chosen = script_project or record_project
    try:
        project = xiangmu.claim(home, project=chosen, topic=topic, title=name, platform=platform)
    except xiangmu.XiangmuError as error:
        raise EditError(str(error)) from error
    return project.serial if project is not None else ""


def preview(
    home: Path,
    skill: Path,
    given: str,
    script_ref: str | None,
    mode: str | None = None,
    project: str = "",
) -> str:
    """出审查页：支持音频预览版（只有 cut-audio.m4a 就能出）和视频成片版（出了 cut.mp4 放视频）。

    同时把精简原片音频带进交付物，点已剪行可直接试听原音频片段。顺手把内容记录（brain/shipin/）
    建起来或推进：剪辑创建，阶段「剪辑」。确认前只给预览：不清理工程、不覆盖旧版本。
    """
    folder = require_project(given)
    cut_video = folder / CUT_FILE
    cut_aud = folder / CUT_AUDIO_FILE
    if mode == "音频":
        if not cut_aud.is_file():
            raise EditError(f"工程里还没有 {CUT_AUDIO_FILE}。先跑 cut-audio 出剪后音频。")
        media_mode = "audio"
        target = cut_aud
    elif mode == "视频":
        if not cut_video.is_file():
            raise EditError(f"工程里还没有 {CUT_FILE}。照工序来：先 cut。")
        media_mode = "video"
        target = cut_video
    elif cut_video.is_file() and (not cut_aud.is_file() or cut_video.stat().st_mtime >= cut_aud.stat().st_mtime):
        media_mode = "video"
        target = cut_video
    elif cut_aud.is_file():
        media_mode = "audio"
        target = cut_aud
    else:
        raise EditError(f"工程里还没有 {CUT_AUDIO_FILE} 或 {CUT_FILE}。先跑 cut-audio（几秒出音频版预览）或 cut（出最终视频）。")
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    keeps = [(float(item["from"]), float(item["to"])) for item in table.get("keep", [])]
    if not keeps:
        raise EditError(f"{EDL_FILE} 里没有要留的段。照工序来：先 apply。")
    speed = float(table.get("speed", 1.0))
    removed = [entry for entry in table.get("removed", []) if isinstance(entry, dict)]
    removed_count = len(removed)
    merged_removed = _merge_spans(
        [(float(entry["from"]), float(entry["to"])) for entry in removed if "from" in entry and "to" in entry and float(entry["to"]) > float(entry["from"])]
    )
    removed_seconds = sum(end - start for start, end in merged_removed)
    brief_data = load_json(folder / BRIEF_FILE, "工程口径")
    name = str(brief_data.get("名字") or Path(probed.source).stem)
    data = load_json(folder / TRANSCRIPT_FILE, "转写结果")
    page_rows = shencha.rows(_segments(data), keeps, removed, speed)
    if media_mode == "video":
        cut_duration = probe_video(target).duration
    else:
        measured = qa.duration(target)
        cut_duration = measured if measured is not None else edl.edit_length(edl.Edit(tuple(edl.Keep(s, e) for s, e in keeps), (), ()), speed)
    summary = removed_summary(removed)
    if media_mode == "video":
        qa_file = folder / qa.QA_FILE
        qa_note = "还没跑 qa"
        qa_lines = ["  QA 数字：还没跑 qa——先跑 qa（技术指标 + 成片回查），再交付。"]
        if qa_file.is_file():
            report = load_json(qa_file, "QA 结果")
            checked = report.get("回查", {})
            problems = report.get("疑点", [])
            qa_note = f"响度 {report.get('响度')} LUFS · 真峰值 {report.get('真峰值')} dBTP · 最大背景跳动 {report.get('最大背景跳动')}px · 回查 {checked.get('对上', '?')}/{checked.get('应有多少字', '?')}"
            qa_lines = [
                f"  QA 数字：响度 {report.get('响度')} LUFS，真峰值 {report.get('真峰值')} dBTP，"
                f"最大背景跳动 {report.get('最大背景跳动')}px；成片回查该在的 {checked.get('应有多少字')} 字对上 {checked.get('对上')}。",
            ]
            if problems:
                qa_lines.append("  QA 疑点（要跟会员说清楚）：" + "；".join(str(problem) for problem in problems))
    else:
        qa_audio_file = folder / QA_AUDIO_FILE
        qa_note = "音频预览版（还没跑 qa-audio）"
        qa_lines = ["  音频快审：还没跑 qa-audio——想先核吞字和残余气口可跑一次 qa-audio。"]
        if qa_audio_file.is_file():
            report = load_json(qa_audio_file, "音频快审结果")
            checked = report.get("回查", {})
            problems = report.get("疑点", [])
            qa_note = (
                f"音频快审 · 回查 {checked.get('对上', '?')}/{checked.get('应有多少字', '?')}"
                f" · 残余气口 {len(report.get('残余气口', []))} 处"
            )
            qa_lines = [
                f"  音频快审：回查 {checked.get('对上', '?')}/{checked.get('应有多少字', '?')}，"
                f"残余气口 {len(report.get('残余气口', []))} 处，疑似残留重复 {len(report.get('疑似残留重复', []))} 处。",
            ]
            if problems:
                qa_lines.append("  音频快审疑点：" + "；".join(str(problem) for problem in problems))
    source_audio = _ensure_source_audio(folder, probed)
    title = f"《{name}》剪口播审查"
    root = brain.folder(home)
    account = root / brain.ACCOUNT_PAGE
    platform = (brain.read_field(account, "平台") or "") if account.is_file() else ""
    known_reviews = shencha.existing(home)
    serial_hint = (
        max(known_reviews[str(folder)], key=lambda item: item[0])[1]
        if str(folder) in known_reviews
        else shencha.next_serial(home)
    )
    record_hint = shipin.page_path(home, serial_hint)
    project_serial = resolve_preview_project(home, name, script_ref, project, record_hint, platform)
    try:
        placed, serial, version = shencha.write(
            home,
            project=folder,
            script=skill / "scripts" / "jianji.py",
            title=title,
            source_name=probed.source,
            source_duration=probed.duration,
            cut_duration=cut_duration,
            removed_summary=summary,
            page_rows=page_rows,
            cut_file=target,
            brain_pages=None,
            qa_note=qa_note,
            media_mode=media_mode,
            source_audio=source_audio,
            removed_count=removed_count,
            removed_seconds=removed_seconds,
            project_serial=project_serial,
        )
    except deliverable.DeliverableError as error:
        raise EditError(str(error)) from error
    media_name = shencha.AUDIO_NAME if media_mode == "audio" else shencha.VIDEO_NAME
    media_rel = f"deliverables/{shencha.SKILL}/{serial}-v{version}/{media_name}"
    record = shipin.page_path(home, serial)
    platform = platform or "（还没填）"
    mode_label = "音频预览版" if media_mode == "audio" else "视频成片版"
    timeline = (
        f"{brain.today()} 剪口播：剪完《{name}》（原片 {probed.duration:.0f} 秒 → 剪后 {cut_duration:.0f} 秒，"
        f"剪掉 {removed_count} 段），审查页第 {version} 版（{mode_label}）。"
    )
    if record.exists():
        # 阶段只前进不倒退：发布文案、复盘推进过的记录，重出一版审查页不把它拽回「剪辑」
        # 音频预览版也不覆盖已经登记好的 .mp4 视频成片路径
        current = brain.read_field(record, "阶段")
        existing_video = brain.read_field(record, "成片") or ""
        fields: dict[str, str] = {}
        if media_mode == "video" or not existing_video.endswith(".mp4"):
            fields["成片"] = media_rel
        if current not in shipin.STAGES or shipin.STAGES.index(current) <= shipin.STAGES.index("剪辑"):
            fields["阶段"] = "剪辑"
        if project_serial and (brain.read_field(record, "项目") or "") != project_serial:
            fields["项目"] = project_serial
        shipin.update(record, fields, timeline)
    else:
        shipin.create(
            home,
            serial=serial,
            title=name,
            platform=platform,
            stage="剪辑",
            video=media_rel,
            script=script_ref or "",
            timeline=timeline,
            project=project_serial,
        )
    if project_serial:
        try:
            xiangmu.attach(
                home,
                project_serial,
                brain_page=f"brain/shipin/{serial}.md",
                manifest=placed / deliverable.MANIFEST,
            )
        except xiangmu.XiangmuError as error:
            raise EditError(f"审查页和内容记录写好了，但项目页没挂上：{error}") from error
    pending = pending_of(folder)
    lines = [
        f"审查页出好了：{title}，第 {version} 版（{mode_label}）",
        f"  交付物：{show(placed)}（运行 {entry_command('workbench')} 打开工作台，左边菜单的「审查页」里就是）",
        f"  内容记录：{show(record)}（阶段「剪辑」，问问读得到了）",
        "",
        "交付说明——照这个跟会员说（用大白话）：",
        f"  成片在哪：工作台的审查页里就能放；文件在 {show(placed / media_name)}（工程里的 {show(target)} 也还在）。",
        f"  删了什么：{'、'.join(summary) if summary else '一段也没剪'}——审查页里逐条划了线，点已剪行可直接试听原片片段。",
        *qa_lines,
    ]
    if pending:
        lines.append(f"  待确认 {len(pending)} 条（这次没剪，逐条跟会员说清楚）：")
        lines += [f"    - {one}" for one in pending]
    lines += [
        "",
        "纪律：会员确认前只给这个可播放预览——不清理工程、不覆盖旧版本（重剪会出新一版审查页，旧的都留着）。",
        "会员在网页标好并提交后，跑 apply-marks → cut-audio → preview 快速出新一版；音频确认后再跑 cut → verify → qa → preview 出最终视频。",
    ]
    return "\n".join(lines)


# ---- amend：照会员在审查页上的标记改剪辑表（回改指令落到这里） ----


SPAN = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")


def parse_span(text: str) -> tuple[float, float]:
    """回改指令里的一段时间：45.6-48.3（原片时间线上的秒）。"""
    matched = SPAN.match(text.strip())
    if matched is None:
        raise EditError(f"时间「{text}」看不懂：要写成 45.6-48.3 这个样子（原片时间线上的秒）。")
    start, end = float(matched.group(1)), float(matched.group(2))
    if end <= start:
        raise EditError(f"时间「{text}」不对：起要在止前面。")
    return start, end


def _merge_spans(spans: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """把重叠或紧挨着的时间区间并成互不重叠的有序段。"""
    merged: list[list[float]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if merged and start <= merged[-1][1] + 0.05:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return [(s, e) for s, e in merged]


def _load_marks(folder: Path) -> tuple[list[tuple[float, float]], list[tuple[float, float]], dict[str, Any]]:
    """读取审查页提交进工程目录的 review-marks.json，返回（补剪列表，恢复列表，原始记录）。"""
    path = folder / MARKS_FILE
    if not path.is_file():
        raise EditError(f"工程里还没有 {MARKS_FILE}。先在工作台的审查页上标好要改的地方，点「提交给 AI 补剪」。")
    data = load_json(path, "网页回改标记")
    if not isinstance(data, dict):
        raise EditError(f"{MARKS_FILE} 格式不对，应该是一个 JSON 对象。")
    if str(data.get("状态", "")).strip() == "已应用":
        raise EditError(f"{MARKS_FILE} 里的这批标记已经应用过了。还要继续改的话，在审查页重新标并点「提交给 AI 补剪」。")
    raw_marks = data.get("marks")
    if not isinstance(raw_marks, list) or not raw_marks:
        raise EditError(f"{MARKS_FILE} 里没有标记条目。先在审查页标好再提交。")
    cuts: list[tuple[float, float]] = []
    restores: list[tuple[float, float]] = []
    for index, entry in enumerate(raw_marks, start=1):
        if not isinstance(entry, dict):
            raise EditError(f"{MARKS_FILE} 第 {index} 条标记不是对象。")
        action = str(entry.get("action", "")).strip()
        try:
            start, end = float(entry["from"]), float(entry["to"])
        except (KeyError, TypeError, ValueError) as error:
            raise EditError(f"{MARKS_FILE} 第 {index} 条缺少合法的 from/to。") from error
        if not (math.isfinite(start) and math.isfinite(end)) or end <= start or start < 0:
            raise EditError(f"{MARKS_FILE} 第 {index} 条时间区间不对：{start}–{end} 秒。")
        if action == "cut":
            cuts.append((start, end))
        elif action == "restore":
            restores.append((start, end))
        else:
            raise EditError(f"{MARKS_FILE} 第 {index} 条动作「{action}」看不懂（只认 cut / restore）。")
    return cuts, restores, data


def _mark_marks_applied(folder: Path, data: dict[str, Any]) -> None:
    updated = dict(data)
    updated["状态"] = "已应用"
    updated["应用时间"] = datetime.now().isoformat(timespec="seconds")
    atomic.write(folder / MARKS_FILE, (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def apply_marks(home: Path, given: str) -> str:
    """直接读取审查页一键提交的 <工程>/review-marks.json，把所有补剪/恢复条目落到剪辑表。"""
    said = amend(home, given, [], [], from_marks=True)
    return f"已读取网页标记（{MARKS_FILE}，并标记为已应用）：\n{said}"


def _subtract_removal(removal: edl.Removal, start: float, end: float) -> list[edl.Removal]:
    """从一条删除段里抠出要恢复的 [start, end]：整段覆盖就整条删掉，只恢复中间或一头就拆出剩余部分。

    拆出来的两半已经对不上原来的整段原文，text 留空，免得审查页把整段的话错标到半段上。
    """
    leftover: list[edl.Removal] = []
    if start - removal.start > 0.05:
        leftover.append(edl.Removal(removal.start, round(start, 3), removal.kind, "", compress=removal.compress))
    if removal.end - end > 0.05:
        leftover.append(edl.Removal(round(end, 3), removal.end, removal.kind, "", compress=removal.compress))
    return leftover


def amend(
    home: Path,
    given: str,
    cuts: list[tuple[float, float]],
    restores: list[tuple[float, float]],
    *,
    from_marks: bool = False,
) -> str:
    """照会员在审查页上的标记改剪辑表：「该剪没剪」加进删除，「别剪这段」从删除里拿回来（支持局部拆段恢复）。

    词边界落刀、停顿压缩、碎片删除这些规矩照旧（edl.build_edit 重算一遍）。改完剪辑表，
    快审先跑 cut-audio → preview，定稿后跑 cut → verify → qa → preview。旧的 QA 与重转写作废。
    """
    folder = require_project(given)
    marks_data: dict[str, Any] | None = None
    all_cuts = list(cuts)
    all_restores = list(restores)
    if from_marks:
        m_cuts, m_restores, marks_data = _load_marks(folder)
        all_cuts = [*m_cuts, *all_cuts]
        all_restores = [*m_restores, *all_restores]
    probed = probe_from_json(load_json(folder / PROBE_FILE, "素材信息"))
    table = load_json(folder / EDL_FILE, "剪辑表")
    words = transcript_words(folder)
    removals: list[edl.Removal] = []
    for entry in table.get("removed", []):
        if not isinstance(entry, dict):
            continue
        try:
            start, end = float(entry["from"]), float(entry["to"])
        except (KeyError, TypeError, ValueError) as error:
            raise EditError(f"{EDL_FILE} 里有一段删除的 from/to 看不懂。它被改坏了——照工序重跑 apply。") from error
        kind = str(entry.get("kind", "剪掉"))
        removals.append(edl.Removal(start, end, kind, str(entry.get("text", "")), compress=(kind == edl.KIND_PAUSE)))
    lines: list[str] = []
    for start, end in _merge_spans(all_restores):
        hit = [r for r in removals if r.start < end + 0.05 and start - 0.05 < r.end]
        if not hit:
            current = "、".join(f"{r.start}–{r.end} 秒（{r.kind}）" for r in removals) or "（空）"
            raise EditError(f"剪辑表里没有 {start}–{end} 秒剪掉的段，恢复不了。现在剪掉的是：{current}")
        updated_removals: list[edl.Removal] = []
        for r in removals:
            if any(r is one for one in hit):
                updated_removals.extend(_subtract_removal(r, start, end))
            else:
                updated_removals.append(r)
        removals = updated_removals
        lines.append(f"  恢复：{start}–{end} 秒（当时按「{hit[0].kind}」剪的）——这段回到成片里")
    for start, end in all_cuts:
        removals.append(edl.Removal(start, end, "手动", "会员在审查页标的：该剪没剪"))
        lines.append(f"  剪：{start}–{end} 秒（会员在审查页标的「该剪没剪」）")
    speed = float(table.get("speed", 1.0))
    edit = edl.build_edit(probed.duration, words, removals)
    save_json(
        folder / EDL_FILE,
        {
            "source": probed.source,
            "duration": probed.duration,
            "speed": speed,
            "denoise": bool(table.get("denoise", False)),
            "keep": [{"from": keep.start, "to": keep.end} for keep in edit.keeps],
            "removed": [{"from": r.start, "to": r.end, "kind": r.kind, "text": r.text} for r in edit.removed],
        },
    )
    for stale in (qa.QA_FILE, qa.CUT_TRANSCRIPT_FILE, QA_AUDIO_FILE, CUT_AUDIO_TRANSCRIPT_FILE):
        (folder / stale).unlink(missing_ok=True)  # 时间线变了：旧的 QA 与重转写作废
    if marks_data is not None:
        _mark_marks_applied(folder, marks_data)
    summary = removed_summary([{"from": r.start, "to": r.end, "kind": r.kind} for r in edit.removed])
    return "\n".join(
        [
            f"剪辑表改好了：{show(folder / EDL_FILE)}",
            *lines,
            f"  现在：成片约 {edl.edit_length(edit, speed):.1f} 秒；剪掉 {'、'.join(summary) if summary else '（一段也没有）'}",
            *[f"  注意：{note}" for note in edit.notes],
            "  旧的 QA 与成片转写已作废（时间线变了），之前的成片/音频还是改之前的那一版。",
            "",
            "下一步：快审先跑 cut-audio → preview（几秒看音频版）；确认后再跑最终视频：cut → verify → qa → preview（审查页会出新一版，旧的都留着）。",
        ]
    )


# 兼容旧调用的开关名（转写默认直接联网下载缺失模型）。
_LEGACY_DOWNLOAD_FLAG = "--" + "允许下载"

USAGE = (
    "用法：python3 jianji.py                  开始剪口播：把环境与账号档案的口径摆出来\n"
    "      python3 jianji.py env              只查环境：ffmpeg、faster-whisper、模型，缺了说怎么装\n"
    "      python3 jianji.py init 素材        给一条素材建工程并缓存 audio.wav（原始视频只读）\n"
    "      python3 jianji.py transcribe 工程  读缓存音频转写成词级时间戳（--model small|medium）\n"
    "      python3 jianji.py ng 工程          全片扫 NG 候选（含重复与说错重说线索），等 agent 逐条标「剪 / 不剪 / 待确认」\n"
    "      python3 jianji.py apply 工程       照标好的候选生成剪辑表（edl.json）\n"
    "      python3 jianji.py cut-audio 工程   纯音频快剪出 cut-audio.m4a（几秒出结果，适合多轮迭代）\n"
    "      python3 jianji.py qa-audio 工程    纯音频快审：重转写核对吞字、残余气口与疑似残留重复\n"
    "      python3 jianji.py cut 工程         照最终剪辑表一次性回剪视频 cut.mp4（剪点默认光流融合，--硬切 关掉）\n"
    "      python3 jianji.py verify 工程      ffprobe 核视频成片，记一条工作日志\n"
    "      python3 jianji.py qa 工程          视频成片完整 QA（技术指标 + 成片回查）\n"
    "      python3 jianji.py preview 工程     出审查页（仅有剪后音频时出音频版，出了 cut.mp4 时出视频版）\n"
    "                                          可带 --逐字稿 路径 与 --项目 p001 认领所属项目\n"
    "      python3 jianji.py apply-marks 工程 读取审查页一键提交的 review-marks.json 并改剪辑表\n"
    "      python3 jianji.py amend 工程       改剪辑表（--剪 起-止 / --恢复 起-止 / --from-marks）\n"
    "\n"
    "选项：\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: list[str]) -> tuple[str, Any]:
    """剪口播的参数：第一个词是工序名，后面跟着它的参数。写错时的提示也是中文的。"""
    from .usage import Parser

    if not argv:
        return "brief", None
    command, rest = argv[0], argv[1:]
    entry = "python3 jianji.py"
    if command in ("brief", "env"):
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.parse_args(rest)
        return command, None
    if command == "init":
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("素材")
        parser.add_argument("--工程", default=None, help="工程放哪个目录（默认在素材旁边的 <名字>_剪辑/）")
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "素材")), getattr(args, "工程"))
    if command == "transcribe":
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        parser.add_argument("--model", default=zhuanxie.DEFAULT_MODEL, help="用哪个模型：small（默认）或 medium")
        parser.add_argument(_LEGACY_DOWNLOAD_FLAG, dest="allow_download", action="store_true", help=argparse.SUPPRESS)
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "工程")), str(args.model), True)
    if command == "cut":
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        parser.add_argument("--硬切", action="store_true", help="不做光流融合，直接硬切")
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "工程")), bool(getattr(args, "硬切")))
    if command in ("ng", "apply", "cut-audio", "verify", "apply-marks"):
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "工程")),)
    if command in ("qa", "qa-audio"):
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        parser.add_argument("--model", default=zhuanxie.DEFAULT_MODEL, help="回查用哪个模型转写：small（默认）或 medium")
        parser.add_argument(_LEGACY_DOWNLOAD_FLAG, dest="allow_download", action="store_true", help=argparse.SUPPRESS)
        args = parser.parse_args(rest)
        return command, (str(getattr(args, "工程")), str(args.model), True)
    if command == "preview":
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        parser.add_argument("--逐字稿", default=None, help="这条视频关联的逐字稿（大脑里的页面，如 brain/zhuizigao/001-v1.md）")
        parser.add_argument("--模式", default=None, help="强制指定审查页模式：音频 或 视频（默认自动选最新）")
        parser.add_argument("--项目", dest="project", default="", help="显式挂到哪个项目（例如 p001）；不写就按逐字稿/标题认领")
        args = parser.parse_args(rest)
        mode = getattr(args, "模式")
        if mode is not None and mode not in ("音频", "视频"):
            raise EditError(f"--模式 只认「音频」或「视频」，收到的是「{mode}」。")
        return command, (str(getattr(args, "工程")), getattr(args, "逐字稿"), mode, str(getattr(args, "project") or ""))
    if command == "amend":
        parser = Parser(prog=entry, usage_text=USAGE, entry=entry)
        parser.add_argument("工程")
        parser.add_argument("--剪", dest="cuts", action="append", default=[], metavar="起-止", help="该剪没剪：加一段删除（原片时间线，秒）")
        parser.add_argument("--恢复", dest="restores", action="append", default=[], metavar="起-止", help="别剪这段：拿回一段删除（原片时间线，秒）")
        parser.add_argument("--from-marks", dest="from_marks", action="store_true", help="直接读取工程目录下的 review-marks.json（审查页一键提交的标记）")
        args = parser.parse_args(rest)
        cuts = [parse_span(text) for text in args.cuts]
        restores = [parse_span(text) for text in args.restores]
        from_marks = bool(args.from_marks)
        if not cuts and not restores and not from_marks:
            raise EditError("amend 要带上至少一段：--剪 起-止（该剪没剪）、--恢复 起-止（别剪这段），或 --from-marks（读取网页提交的标记）。")
        return command, (str(getattr(args, "工程")), cuts, restores, from_marks)
    raise EditError(f"没有「{command}」这个用法。照这样写：\n{USAGE}")


def run(repo: Path, skill: Path, home: Path, argv: list[str]) -> int:
    """剪口播的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        command, args = parse_args(argv)
        if not brain.initialized(home):
            said = (
                "MMB 剪口播：大脑还没初始化——剪辑要照这位会员的账号口径（倍速、降噪、专名表）来，现在还没有。\n"
                "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），做完再来剪。\n"
                "现在不要替他建大脑。"
            )
        elif command == "brief":
            said = brief(home)
        elif command == "env":
            said = env(home)
        elif command == "init":
            said = init(home, args[0], args[1])
        elif command == "transcribe":
            said = transcribe(home, args[0], args[1], args[2])
        elif command == "ng":
            said = ng(home, args[0])
        elif command == "apply":
            said = apply(home, args[0])
        elif command == "cut-audio":
            said = cut_audio(home, args[0])
        elif command == "qa-audio":
            said = qa_audio(home, args[0], args[1], args[2])
        elif command == "cut":
            said = cut(home, args[0], args[1])
        elif command == "verify":
            said = verify(home, args[0])
        elif command == "qa":
            said = quality(home, args[0], args[1], args[2])
        elif command == "preview":
            said = preview(home, skill, args[0], args[1], args[2], args[3])
        elif command == "apply-marks":
            said = apply_marks(home, args[0])
        else:
            said = amend(home, args[0], args[1], args[2], from_marks=args[3])
    except (EditError, qa.QAError, shipin.ShipinError, xiangmu.XiangmuError) as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, OSError) as error:
        print(f"问题：读写大脑或工程时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：剪口播出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
