"""配音：用火山方舟 SeedAudio 1.5 克隆会员自己的声音，把一版稿子读成配音 WAV。

一手方法来自交接文档（``01_完整交接文档.md`` 第 6 节、``03_OpenFilm口播动效片_制作方法与踩坑.md``、
``05_9x16竖屏片_从头剪辑交接文档.md`` 的 ``tools/tts_blocks.py``），这几个值写死，不改：

- 接口：``POST https://ark.cn-beijing.volces.com/api/v3/contents/generations``；
- 模型：``doubao-seed-audio-1-5-261128``；
- 参考音：会员本人 3–40 秒干净人声，以 ``data:audio/...;base64,`` 内嵌；
- 语速指令：``用该音色朗读,语速稍快、保持情绪饱满:``（不加只有 3.9 字/秒，人物画面会被放慢）；
- 输出：48kHz 双声道，整体 −16 ~ −14 LUFS，真峰值 ≤ −1 dBTP。

这个模块管确定性的那几步：key 读写、参考音提取、长稿分段与标注、四段式 prompt、同步调用与
退避重试、逐段断点续跑、拼接与统一响度、交付物与工作日志。写稿与改稿不是它的事。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from pathlib import Path
from typing import Any, cast

from . import atomic, brain, deliverable, theme, tools, xiangmu
from .links import show
from .text import flatten

# 这个 skill 的名字；交付物按它分目录。
SKILL = "mmb-peiyin"

# 交付物的类型：工作台左菜单里的分组名。
KIND = "配音"

# 写死的成功调用法（交接文档实测值，不许改）。
MODEL = "doubao-seed-audio-1-5-261128"
ENDPOINT = "https://ark.cn-beijing.volces.com/api/v3/contents/generations"
SPEED_PREFIX = "用该音色朗读,语速稍快、保持情绪饱满:"

# key：先看环境变量，再看会员家目录里的配置文件。
ENV_KEY = "ARK_API_KEY"
CONFIG = Path(".mmb") / "peiyin.json"
CONFIG_KEY = "ark_api_key"

# 参考音：会员给的原声或原视频至少要有这么长；从中取 3–40 秒，默认取中段 15 秒。
SOURCE_MIN = 10.0
REF_MIN = 3.0
REF_MAX = 40.0
REF_TARGET = 15.0

# 语速：带上面的指令后本机实测约 4.5 字/秒（不加只有 3.9）。分段与时长估算都照这个数。
RATE = 4.5

# 长稿分段：按句边界切，每段尽量落在 30–60 秒。
SEG_MIN = 30.0
SEG_MAX = 60.0

# 响度：成片目标 −16 ~ −14 LUFS，真峰值 ≤ −1 dBTP；单遍 loudnorm 取中间值 −15。
TARGET_LUFS = -15.0
TARGET_TP = -1.0
LUFS_RANGE = (-16.0, -14.0)
FINAL_LOUDNORM = f"loudnorm=I={TARGET_LUFS:g}:TP={TARGET_TP:.1f}:LRA=11"

# 参考音整理：高/低通 + 轻度 EQ + 响度统一（交接文档的成功做法）。
REF_FILTER = (
    "highpass=f=80,lowpass=f=10000,"
    "equalizer=f=250:t=q:w=1:g=-2,equalizer=f=3200:t=q:w=1:g=2,"
    "loudnorm=I=-16:TP=-1.5:LRA=11"
)

# 接口偶尔回 400（同文本重试即过）与 429（批量时限流）：退避重试，别让长批量裸死。
RETRY_STATUS = frozenset({400, 429, 500, 502, 503, 504})
ATTEMPTS = 6

# 回来的音频太小当作失败：真的一段口播至少几十 KB。
MIN_AUDIO = 2000

# 分段中间件与工作目录。
WORK = Path(".mmb") / "work" / "peiyin"

# blocks.json 的文件名与两种状态。
BLOCKS = "blocks.json"
STATE_WAIT = "等会员确认"
STATE_CONFIRMED = "已确认"
BLOCK_DONE = "完成"
BLOCK_FAILED = "失败"
BLOCK_PENDING = "待生成"

# 交付物目录名的样子：<编号>-v<版本>。
PAGE_NAME = re.compile(r"^(\d+)-v(\d+)$")

# 段号：B01、B02……
BLOCK_ID = re.compile(r"^B\d{2,}$")

# 文件名里不能有的字符；标题还要把空白换成下划线。
UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')

# 一个口播字：一个汉字、一个数字算一个；连续的英文字母算一个词、算一个。
SPOKEN = re.compile(r"[㐀-䶿一-鿿豈-﫿]|[0-9０-９]|[A-Za-z]+")

# 按句号、问号、感叹号、分号和换行切句（保留标点）。
SENTENCE = re.compile(r"[^。！？!?；;\n]+[。！？!?；;]?")

# 句子里按逗号再切（只在单句超过 60 秒时用）。
CLAUSE = re.compile(r"[^，,、]+[，,、]?")

# 常见的音频后缀与 MIME。
MIME = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
}

# 跑一条外部命令的约定：返回（退出码，标准输出，标准错误）。测试拿假的换掉。
RunCommand = Callable[[Sequence[str]], tuple[int, str, str]]

# 打开一个网址的约定：返回带 read() 的东西。测试拿假的换掉。
OpenUrl = Callable[..., Any]

# 等一会儿的约定（退避重试用）。
Sleep = Callable[[float], None]


class PeiyinError(Exception):
    """这一趟配音做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


# ---- key ----


def key_path(home: Path) -> Path:
    """会员的 SeedAudio key 放在哪：~/.mmb/peiyin.json。"""
    return home / CONFIG


def read_key(home: Path, env: Mapping[str, str] | None = None) -> str | None:
    """取 ARK API key：先看环境变量 ARK_API_KEY，再看 ~/.mmb/peiyin.json 的 ark_api_key。"""
    source = os.environ if env is None else env
    from_env = source.get(ENV_KEY, "").strip()
    if from_env:
        return from_env
    path = key_path(home)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise PeiyinError(
            f"读不出 key 文件 {show(path)}（{error}）。把这一行写回去就行："
            '{"ark_api_key": "你的 key"}；不会写就删掉这个文件重新来。'
        ) from error
    if not isinstance(data, Mapping):
        raise PeiyinError(f"key 文件 {show(path)} 的内容不对，要是一个对象，例如：" '{"ark_api_key": "你的 key"}。')
    value = data.get(CONFIG_KEY)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def save_key(home: Path, key: str) -> Path:
    """把 key 存进 ~/.mmb/peiyin.json（只存本机，不打印）。返回文件位置。"""
    cleaned = key.strip()
    if not cleaned:
        raise PeiyinError("key 是空的。把火山方舟的 ARK API key 原样粘进来。")
    path = key_path(home)
    body = json.dumps({CONFIG_KEY: cleaned}, ensure_ascii=False, indent=2) + "\n"
    atomic.write(path, body.encode("utf-8"))
    try:
        os.chmod(path, 0o600)  # 只让自己读
    except OSError:
        pass  # Windows 上不一定支持；存进去就算成功
    return path


def missing_key_message(home: Path) -> str:
    """没有 key 时对会员说的话：去哪拿、粘到哪、存哪。"""
    return (
        "还没有火山方舟的 ARK API key，配音生成要用它。\n"
        "1. 打开火山方舟控制台 https://console.volcengine.com/ark 的「API Key 管理」，创建一个 key。\n"
        "2. 把 key 发给我，我帮你存；也可以自己存进这个文件：\n"
        f"   {show(key_path(home))}\n"
        '   内容写一行：{"ark_api_key": "你的 key"}\n'
        "存一次以后都用。key 只留在这台电脑的这一个文件里，不会打印、不会上传。"
    )


# ---- 外部命令与小工具 ----


def run_command(argv: Sequence[str]) -> tuple[int, str, str]:
    """跑一条外部命令，收好输出。不抛异常，由调用方按退出码说人话。"""
    done = subprocess.run(
        list(argv),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return done.returncode, done.stdout or "", done.stderr or ""


def ffmpeg(name: str) -> str:
    """找本机的 ffmpeg / ffprobe；找不到就按裸名字交给系统（它会报找不到）。"""
    return tools.find_tool(name) or name


def spoken_length(text: str) -> int:
    """一段话有多少个口播字。"""
    return len(SPOKEN.findall(text))


def seconds_of(chars: int) -> float:
    """这么多口播字，按实测语速要念多少秒。"""
    return chars / RATE


def safe_title(title: str) -> str:
    """把一个标题变成能当目录名、文件名的一段字：去掉路径符号，空白换成下划线。"""
    cleaned = UNSAFE.sub("", title)
    cleaned = re.sub(r"\s+", "_", cleaned).strip().strip("._ ")
    return cleaned or "未命名"


def clock(seconds: float) -> str:
    """秒数写成时间码：00:05、01:02。"""
    whole = max(0, int(round(seconds)))
    minutes, rest = divmod(whole, 60)
    return f"{minutes:02d}:{rest:02d}"


def mime_of(path: Path) -> str:
    """参考音的 MIME：按后缀认，认不出按 WAV。"""
    return MIME.get(path.suffix.lower(), "audio/wav")


# ---- 参考音 ----


def probe_duration(path: Path, run: RunCommand = run_command) -> float:
    """用 ffprobe 量一段素材多长（秒）。"""
    code, out, err = run(
        [
            "ffprobe",
            "-v",
            "quiet",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ]
    )
    if code != 0:
        tail = flatten(err, 300) if err else "没有更多说明"
        raise PeiyinError(f"量不出 {show(path)} 有多长（ffprobe 说：{tail}）。看看这个文件是不是坏的就打不开。")
    try:
        return float(out.strip().splitlines()[0])
    except (ValueError, IndexError) as error:
        raise PeiyinError(f"量不出 {show(path)} 有多长（ffprobe 回了看不懂的内容）。") from error


def pick_reference(duration: float, start: float | None = None, dur: float | None = None) -> tuple[float, float]:
    """从这么长的一段原声里取哪一段做参考音：默认中段 15 秒；可以手动指起点与时长。"""
    if duration < SOURCE_MIN:
        raise PeiyinError(
            f"这段原声只有 {duration:.1f} 秒，太短了。参考音至少要 {SOURCE_MIN:.0f} 秒本人连续说话，"
            "请换一段更长的原声或原视频。"
        )
    wanted_start = 0.0 if start is None else float(start)
    wanted_dur = REF_TARGET if dur is None else float(dur)
    if wanted_start < 0:
        raise PeiyinError("参考音的起点不能是负数。--ref-start 写从第几秒开始，例如 5。")
    if wanted_start >= duration:
        raise PeiyinError(f"参考音的起点 {wanted_start:.1f} 秒已经超过素材长度 {duration:.1f} 秒了。")
    limit = min(REF_MAX, max(0.0, duration - wanted_start))
    chosen = min(wanted_dur, limit)
    if chosen < REF_MIN:
        raise PeiyinError(
            f"从第 {wanted_start:.1f} 秒起只剩 {limit:.1f} 秒，不够 {REF_MIN:.0f} 秒。"
            "把起点往前挪，或者换一段更长的原声。"
        )
    if start is None and dur is None:
        chosen = min(REF_TARGET, duration)
        wanted_start = max(0.0, (duration - chosen) / 2)
    return round(wanted_start, 3), round(chosen, 3)


def reference_command(source: Path, out: Path, start: float, dur: float, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """把原声/原视频抽成一段干净参考音的 ffmpeg 命令：高/低通 + 轻度 EQ + 响度统一，单声道 44.1kHz WAV。"""
    return [
        ffmpeg_bin,
        "-hide_banner",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{dur:.3f}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "44100",
        "-af",
        REF_FILTER,
        "-c:a",
        "pcm_s16le",
        str(out),
    ]


def extract_reference(
    source: Path,
    out: Path,
    start: float,
    dur: float,
    run: RunCommand = run_command,
    ffmpeg_bin: str | None = None,
) -> list[str]:
    """按命令抽出参考音，返回跑过的命令。失败时说清是 ffmpeg 哪一步没成。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    argv = reference_command(source, out, start, dur, ffmpeg_bin or ffmpeg("ffmpeg"))
    code, _, err = run(argv)
    if code != 0 or not out.is_file():
        tail = flatten(err, 500) if err else "ffmpeg 没说是哪一步"
        raise PeiyinError(
            f"抽参考音没做成（ffmpeg 说：{tail}）。看看原声或原视频能不能正常播放；"
            "这台电脑没装 ffmpeg 的话，先装上再把 AI 软件关了重开。"
        )
    return argv


# ---- 分段与标注 ----


@dataclass(frozen=True)
class Block:
    """一段要生成配音的稿子：文本、预计时长，以及给模型看的情绪、重音、停顿、换气标注。"""

    number: int
    text: str
    seconds: float
    emotion: str
    stress: str
    pause: str
    breath: str

    @property
    def id(self) -> str:
        """段号，例如 B01。"""
        return f"B{self.number:02d}"

    @property
    def file_name(self) -> str:
        """这一段生成的 WAV 文件名，例如 b01.wav。"""
        return f"b{self.number:02d}.wav"


def sentence_parts(text: str) -> list[str]:
    """按句边界切；单句超过 60 秒的再按逗号切块，免得一段永远超长。"""
    max_chars = int(SEG_MAX * RATE)
    parts: list[str] = []
    for sentence in SENTENCE.findall(text):
        here = sentence.strip()
        if not here:
            continue
        if spoken_length(here) <= max_chars:
            parts.append(here)
            continue
        for clause in CLAUSE.findall(here):
            piece = clause.strip()
            if piece:
                parts.append(piece)
    # 逗号也切不开的超长句：按字数硬切（只在极端情况下发生）。
    pieces: list[str] = []
    for part in parts:
        if spoken_length(part) <= max_chars:
            pieces.append(part)
            continue
        rest = part
        while spoken_length(rest) > max_chars:
            pieces.append(rest[:max_chars])
            rest = rest[max_chars:]
        if rest:
            pieces.append(rest)
    return pieces or ([text.strip()] if text.strip() else [])


def split_blocks(text: str) -> list[str]:
    """把稿子按句边界拆成 30–60 秒的段；整稿不到 60 秒就保持一段。"""
    clean = text.strip()
    if not clean:
        return []
    total = seconds_of(spoken_length(clean))
    if total <= SEG_MAX:
        return [clean]
    parts = sentence_parts(clean)
    if not parts:
        return [clean]
    count = max(1, int(total // SEG_MAX) + (1 if total % SEG_MAX else 0))
    target = total / count
    groups: list[str] = []
    current = ""
    for part in parts:
        if current and seconds_of(spoken_length(current)) >= target:
            groups.append(current)
            current = ""
        current += part
    if current:
        groups.append(current)
    return groups


def annotate(text: str) -> tuple[str, str, str, str]:
    """给一段稿子写机械的默认标注：情绪、重音、停顿、换气。agent 会按内容再改细。"""
    question = "？" in text or "?" in text
    exclaim = "！" in text or "!" in text
    if question:
        emotion = "疑问、带一点好奇，像在跟朋友确认"
    elif exclaim:
        emotion = "有劲、收得住，不要喊"
    else:
        emotion = "自然陈述，像在房间里跟朋友讲话"
    stress = "数字、对比词与句尾关键词稍重"
    pause = "逗号处短停，句号后停一下再换气"
    longest = max((spoken_length(part) for part in SENTENCE.findall(text)), default=0)
    breath = "长句中间在逗号处自然换气，不憋气" if longest > 25 else "句间自然换气"
    return emotion, stress, pause, breath


def plan_blocks(text: str) -> list[Block]:
    """把稿子拆段并加上默认标注。"""
    blocks: list[Block] = []
    for number, part in enumerate(split_blocks(text), start=1):
        emotion, stress, pause, breath = annotate(part)
        blocks.append(
            Block(
                number=number,
                text=part,
                seconds=round(seconds_of(spoken_length(part)), 1),
                emotion=emotion,
                stress=stress,
                pause=pause,
                breath=breath,
            )
        )
    return blocks


def render_plan(title: str, blocks: Sequence[Block]) -> str:
    """把带标注的分段稿摆出来给会员看（生成前必须让他点头）。"""
    total = sum(block.seconds for block in blocks)
    lines = [f"配音分段稿：《{title}》共 {len(blocks)} 段，预计 {clock(total)}。"]
    for block in blocks:
        lines.append("")
        lines.append(f"[{block.id}] 约 {block.seconds:.0f} 秒")
        lines.append(f"  情绪：{block.emotion}")
        lines.append(f"  重音：{block.stress}")
        lines.append(f"  停顿：{block.pause}")
        lines.append(f"  换气：{block.breath}")
        lines.append(f"  “{block.text}”")
    return "\n".join(lines)


# ---- blocks.json：分段清单与断点续跑 ----


def work_path(home: Path, title: str) -> Path:
    """这一份配音的工作目录：~/.mmb/work/peiyin/<标题>/。"""
    return home / WORK / safe_title(title)


def _state_block(block: Block) -> dict[str, object]:
    return {
        "段号": block.id,
        "文本": block.text,
        "预计秒数": block.seconds,
        "情绪": block.emotion,
        "重音": block.stress,
        "停顿": block.pause,
        "换气": block.breath,
        "文件": block.file_name,
        "状态": BLOCK_PENDING,
    }


def write_blocks(
    home: Path,
    title: str,
    reference: str,
    reference_seconds: float,
    blocks: Sequence[Block],
    project: str = "",
) -> Path:
    """把分段清单写成 blocks.json：还没确认，等会员点头。"""
    path = work_path(home, title) / BLOCKS
    total = round(sum(block.seconds for block in blocks), 1)
    payload: dict[str, object] = {
        "标题": title,
        "参考音": reference,
        "参考音时长": round(reference_seconds, 2),
        "整稿字数": sum(spoken_length(block.text) for block in blocks),
        "预计总时长": total,
        "语速": RATE,
        "状态": STATE_WAIT,
        "分段": [_state_block(block) for block in blocks],
    }
    if project.strip():
        payload["项目"] = project.strip()
    atomic.write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return path


def read_blocks(workdir: Path) -> dict[str, Any]:
    """读 blocks.json；读不出、形状不对时说清是哪个文件。"""
    path = workdir / BLOCKS
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise PeiyinError(f"这个目录里没有 {BLOCKS}：{show(path)}。先用 --plan 出一份分段稿。") from error
    except (OSError, ValueError) as error:
        raise PeiyinError(f"读不出 {show(path)}（{error}）。重新用 --plan 出一份分段稿。") from error
    if not isinstance(data, dict) or not isinstance(data.get("分段"), list):
        raise PeiyinError(f"{show(path)} 的内容不对，里面应该有「分段」这个数组。重新用 --plan 出一份。")
    return data


def save_blocks(workdir: Path, data: Mapping[str, object]) -> None:
    """把改过的分段清单写回去（原子写）。"""
    path = workdir / BLOCKS
    atomic.write(path, (json.dumps(dict(data), ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def confirm(workdir: Path) -> str:
    """会员点头之后，把分段稿标成已确认。没确认就生成会被拒绝。"""
    data = read_blocks(workdir)
    if data.get("状态") == STATE_CONFIRMED:
        return f"这份分段稿已经确认过了：{show(workdir / BLOCKS)}。可以直接 --generate。"
    data["状态"] = STATE_CONFIRMED
    save_blocks(workdir, data)
    return (
        f"已把《{data.get('标题', '未命名')}》的分段稿标成已确认：{show(workdir / BLOCKS)}。\n"
        f"下一步运行：--generate {show(workdir)}"
    )


# ---- 四段式 prompt ----


def timeline_lines(block: Block) -> list[str]:
    """把一段稿子按句分配时间码：时间码 + 台词 + 情绪/重音/停顿。"""
    parts = SENTENCE.findall(block.text) or [block.text]
    weights = [max(1, spoken_length(part)) for part in parts]
    total = sum(weights)
    cursor = 0.0
    lines: list[str] = []
    for part, weight in zip(parts, weights):
        span = max(0.5, block.seconds * weight / total)
        start = cursor
        end = cursor + span
        cursor = end
        text = part.strip()
        if not text:
            continue
        lines.append(
            f"{clock(start)}–{clock(end)} 人物（{block.emotion}；{block.stress}；{block.pause}）：“{text}”"
        )
    if not lines:
        lines.append(f"00:00–{clock(block.seconds)} 人物（{block.emotion}）：“{block.text}”")
    return lines


def build_prompt(block: Block, total: int) -> str:
    """四段式 prompt：整体要求 / Speakers / Timeline / 输出要求。"""
    return "\n".join(
        [
            "[整体要求]",
            f"这是一段约 {block.seconds:.0f} 秒的中文口播配音（第 {block.number} 段，共 {total} 段）。"
            "请像创作者在自己房间里，对着镜头把真实经验讲给朋友听。",
            "不要播音腔、广告腔、字正腔圆的念稿，也不要每一句都一样用力。",
            "保留自然换气、轻微鼻息和近场胸声。只朗读引号里的台词，不朗读分段标题、时间码、表演说明或制作提示。",
            "不要背景音乐，不要持续环境噪声，不要罐头掌声。",
            "",
            "[Speakers]",
            "人物：参考音频中的本人。延续音色、年龄感、普通话口音和发声习惯。",
            "近场手机或领夹麦收音，声音偏胸声，清晰但有真实口腔细节。",
            "语速稍快、保持情绪饱满；句首偶尔轻吸气，长句中间允许自然换气。",
            "",
            "[Timeline]",
            *timeline_lines(block),
            "",
            "[输出要求]",
            "只输出声音，不要多余音乐、持续噪声或罐头掌声。",
            "48kHz 双声道 WAV，人声清楚，人声始终最清楚。",
            "整体响度约 -16 至 -14 LUFS，真峰值不高于 -1 dBTP。",
        ]
    )


def request_payload(prompt: str, reference: bytes, mime: str = "audio/wav", sample_rate: int = 44100) -> dict[str, object]:
    """一次配音请求的请求体：模型、语速指令 + 四段式 prompt、内嵌参考音、WAV 输出（交接文档实测形状）。"""
    data_uri = f"data:{mime};base64," + base64.b64encode(reference).decode("ascii")
    content: list[dict[str, object]] = [
        {"type": "text", "text": SPEED_PREFIX + prompt},
        {"type": "audio_url", "role": "reference_audio", "audio_url": {"url": data_uri}},
    ]
    return {
        "model": MODEL,
        "content": content,
        "output_format": "wav",
        "audio_config": {"sample_rate": sample_rate},
        "watermark": False,
    }


# ---- 同步调用与重试 ----


def _open(opener: OpenUrl | None, target: str | urllib.request.Request, timeout: float = 300) -> Any:
    """打开一个网址或发一个请求：默认走 urllib，测试换成假的。"""
    return (opener or urllib.request.urlopen)(target, timeout=timeout)


def _json_body(handle: Any) -> dict[str, Any]:
    """把一个接口回应读成对象；读不懂时说清是接口的问题。"""
    try:
        data = json.loads(handle.read())
    except (OSError, ValueError) as error:
        raise PeiyinError(f"配音接口回了看不懂的内容（{error}）。过一会儿再试一次。") from error
    if not isinstance(data, dict):
        raise PeiyinError("配音接口回的不是一个对象。过一会儿再试一次。")
    return data


def _decode_audio_text(value: str) -> bytes:
    """把 base64 或 data URI 里的音频解出来。"""
    body = value.split(",", 1)[1] if value.startswith("data:") and "," in value else value
    try:
        return base64.b64decode(body)
    except ValueError as error:
        raise PeiyinError("配音接口回的音频不是合法的 base64。过一会儿再试一次。") from error


def audio_bytes(response: Mapping[str, Any], opener: OpenUrl | None = None) -> bytes:
    """从接口回应里拿到音频：优先下载 audios[0].url（交接文档实测），也认直接给 base64 的形状。"""
    content = response.get("content")
    audios = content.get("audios") if isinstance(content, Mapping) else None
    if isinstance(audios, list) and audios:
        first = audios[0]
        if isinstance(first, Mapping):
            url = first.get("url")
            if isinstance(url, str) and url.strip():
                return cast(bytes, _open(opener, url.strip()).read())
            for key in ("b64_json", "base64", "data", "audio"):
                value = first.get(key)
                if isinstance(value, str) and value.strip():
                    return _decode_audio_text(value)
                if isinstance(value, Mapping):
                    inner = value.get("data")
                    if isinstance(inner, str) and inner.strip():
                        return _decode_audio_text(inner)
    for key in ("b64_json", "base64", "data"):
        value = response.get(key)
        if isinstance(value, str) and value.strip():
            return _decode_audio_text(value)
    raise PeiyinError("配音接口没有回音频。过一会儿再试一次；还不行就看一眼 key 有没有欠费或没开通这个模型。")


def _http_reason(error: urllib.error.HTTPError) -> str:
    """把 HTTP 错误里的回应正文截一小段，给 agent 看。"""
    try:
        body = error.read().decode("utf-8", "replace")
    except OSError:
        body = ""
    tail = flatten(body, 300)
    return f"HTTP {error.code}" + (f"（{tail}）" if tail else "")


def synthesize(
    prompt: str,
    reference: Path,
    out: Path,
    key: str,
    opener: OpenUrl | None = None,
    sleep: Sleep = time.sleep,
    attempts: int = ATTEMPTS,
    run: RunCommand = run_command,
) -> float:
    """生成一段配音：同步调用、退避重试、把音频原子地写进 out，返回秒数。"""
    payload = request_payload(prompt, reference.read_bytes(), mime_of(reference))
    body = json.dumps(payload).encode("utf-8")
    last = "不知道"
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                ENDPOINT,
                data=body,
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
            )
            response = _json_body(_open(opener, request))
            audio = audio_bytes(response, opener)
            if len(audio) < MIN_AUDIO:
                raise PeiyinError(f"配音接口回的音频太小（{len(audio)} 字节），当作没生成成功。")
            atomic.write(out, audio)
            usage = response.get("usage")
            if isinstance(usage, Mapping):
                millis = usage.get("final_duration_ms")
                if isinstance(millis, (int, float)) and millis > 0:
                    return float(millis) / 1000
            return probe_duration(out, run)
        except urllib.error.HTTPError as error:
            last = _http_reason(error)
            if error.code not in RETRY_STATUS:
                raise PeiyinError(
                    f"配音接口回了 {last}。这一段没法生成：看看 key 对不对、这个模型有没有开通。"
                ) from error
        except PeiyinError:
            raise
        except (OSError, ValueError) as error:
            last = f"{type(error).__name__}: {error}"
        if attempt + 1 < attempts:
            sleep(min(60.0, 5.0 * (attempt + 1)))
    raise PeiyinError(f"这一段试了 {attempts} 次都没生成成功（最后一次：{last}）。过一会儿用 --only 单独重做这一段。")


# ---- 拼接与统一响度 ----


def concat_list(paths: Sequence[Path], listing: Path) -> Path:
    """写 ffmpeg concat 用的清单：一行一个 file '路径'。"""
    lines = [f"file '{path.as_posix()}'" for path in paths]
    atomic.write(listing, ("\n".join(lines) + "\n").encode("utf-8"))
    return listing


def concat_command(listing: Path, out: Path, ffmpeg_bin: str = "ffmpeg") -> list[str]:
    """把各段拼成整轨并做最终响度统一的 ffmpeg 命令。"""
    return [
        ffmpeg_bin,
        "-hide_banner",
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(listing),
        "-af",
        FINAL_LOUDNORM,
        "-ar",
        "48000",
        "-ac",
        "2",
        "-c:a",
        "pcm_s16le",
        str(out),
    ]


def assemble(workdir: Path, segments: Sequence[Path], out: Path, run: RunCommand = run_command, ffmpeg_bin: str | None = None) -> Path:
    """把各段拼成整轨：拼接 + 统一响度到 −16 ~ −14 LUFS、真峰值 ≤ −1 dBTP。"""
    missing = [show(path) for path in segments if not path.is_file()]
    if missing:
        raise PeiyinError(f"还缺这些段没生成：{'、'.join(missing)}。先把它们补上再拼。")
    listing = concat_list(segments, workdir / "concat.txt")
    argv = concat_command(listing, out, ffmpeg_bin or ffmpeg("ffmpeg"))
    code, _, err = run(argv)
    if code != 0 or not out.is_file():
        tail = flatten(err, 500) if err else "ffmpeg 没说是哪一步"
        raise PeiyinError(f"拼接没做成（ffmpeg 说：{tail}）。看看各段 WAV 是不是都在。")
    return out


# ---- 转写核对 ----


def coverage(expected: str, heard: str) -> float:
    """转写核对：原稿里的口播字有多少在听到的转写里出现了（0–1）。"""
    wanted = Counter(SPOKEN.findall(expected))
    if not wanted:
        return 1.0
    got = Counter(SPOKEN.findall(heard))
    matched = sum(min(count, got[char]) for char, count in wanted.items())
    return matched / sum(wanted.values())


def transcribe_check(wav: Path, home: Path) -> str | None:
    """有 faster-whisper 就把这一段听一遍；没有就跳过（不挡生成）。"""
    try:
        from . import zhuanxie
    except ImportError:
        return None
    if not zhuanxie.module_available():
        return None
    out_json = wav.with_suffix(".json")
    try:
        written = zhuanxie.transcribe(wav, out_json, "small", [], allow_download=True, home=home)
    except zhuanxie.TranscribeError:
        return None
    pieces: list[str] = []
    segments = written.get("segments")
    if isinstance(segments, list):
        for segment in segments:
            if isinstance(segment, Mapping) and isinstance(segment.get("text"), str):
                pieces.append(str(segment["text"]))
    out_json.unlink(missing_ok=True)  # 中间件只留 WAV，核对用的转写用完就删
    return "".join(pieces)


# ---- 生成整趟 ----


def _string(item: Mapping[str, Any], key: str) -> str:
    value = item.get(key)
    return value if isinstance(value, str) else ""


def _only_set(value: str | None) -> set[str]:
    if not value:
        return set()
    chosen = {part.strip().upper() for part in value.split(",") if part.strip()}
    bad = [part for part in chosen if BLOCK_ID.match(part) is None]
    if bad:
        raise PeiyinError(f"段号写成 B01、B02 这样。这些看不懂：{'、'.join(bad)}。")
    return chosen


def generate(
    home: Path,
    workdir: Path,
    only: str | None = None,
    key: str | None = None,
    opener: OpenUrl | None = None,
    sleep: Sleep = time.sleep,
    run: RunCommand = run_command,
    verify: bool = True,
    project: str = "",
) -> str:
    """按 blocks.json 逐段生成、拼接、出交付物。已完成的段跳过；--only 只重做指定的段。"""
    data = read_blocks(workdir)
    chosen_project = project.strip() or str(data.get("项目") or "").strip()
    if data.get("状态") != STATE_CONFIRMED:
        raise PeiyinError(
            "这份分段稿还没给会员看过、也没确认。先把上面的分段稿给会员看，他点头之后再运行 "
            f"--confirm {show(workdir)}，然后才生成。"
        )
    if chosen_project and data.get("项目") != chosen_project:
        data["项目"] = chosen_project
        save_blocks(workdir, data)
    resolved_key = key or read_key(home)
    if not resolved_key:
        raise PeiyinError(missing_key_message(home))
    reference_name = data.get("参考音")
    if not isinstance(reference_name, str) or not reference_name:
        raise PeiyinError(f"{show(workdir / BLOCKS)} 里没写参考音。重新用 --plan 出一份分段稿。")
    reference = workdir / reference_name
    if not reference.is_file():
        raise PeiyinError(f"找不到参考音 {show(reference)}。重新用 --plan 抽一次。")
    items = data.get("分段")
    if not isinstance(items, list) or not items:
        raise PeiyinError(f"{show(workdir / BLOCKS)} 里没有分段。重新用 --plan 出一份分段稿。")
    chosen = _only_set(only)
    known = {_string(item, "段号") for item in items if isinstance(item, Mapping)}
    unknown = chosen - known
    if unknown:
        raise PeiyinError(f"没有这些段：{'、'.join(sorted(unknown))}。这份分段稿里有：{'、'.join(sorted(known))}。")
    segments_dir = workdir / "segments"
    segments_dir.mkdir(parents=True, exist_ok=True)
    total = len(items)
    said: list[str] = []
    for index, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            raise PeiyinError(f"{show(workdir / BLOCKS)} 的第 {index} 段不是对象。重新用 --plan 出一份。")
        block_id = _string(item, "段号")
        if not block_id:
            raise PeiyinError(f"{show(workdir / BLOCKS)} 的第 {index} 段没有段号。重新用 --plan 出一份。")
        if chosen and block_id not in chosen:
            continue
        out = segments_dir / (_string(item, "文件") or f"{block_id.lower()}.wav")
        done_before = out.is_file() and item.get("状态") == BLOCK_DONE
        if done_before and not chosen:
            said.append(f"[{block_id}] 已经生成过，跳过。")
            continue
        text = _string(item, "文本")
        if not text:
            raise PeiyinError(f"{block_id} 没有台词。重新用 --plan 出一份分段稿。")
        block = Block(
            number=index,
            text=text,
            seconds=float(item.get("预计秒数", 0.0) or 0.0),
            emotion=_string(item, "情绪"),
            stress=_string(item, "重音"),
            pause=_string(item, "停顿"),
            breath=_string(item, "换气"),
        )
        prompt = build_prompt(block, total)
        item["状态"] = BLOCK_PENDING
        save_blocks(workdir, data)
        said.append(f"[{block_id}] 生成中……")
        try:
            duration = synthesize(prompt, reference, out, resolved_key, opener=opener, sleep=sleep, run=run)
        except PeiyinError as error:
            item["状态"] = BLOCK_FAILED
            item["说明"] = str(error)
            save_blocks(workdir, data)
            raise
        item["状态"] = BLOCK_DONE
        item["实际秒数"] = round(duration, 2)
        if verify:
            heard = transcribe_check(out, home)
            if heard is not None:
                item["转写核对"] = round(coverage(text, heard), 3)
                if float(item["转写核对"]) < 0.7:
                    said.append(
                        f"[{block_id}] 转写核对只有 {item['转写核对']:.0%}，可能漏读了整句；"
                        f"听过之后可以用 --only {block_id} 重做这一段。"
                    )
        save_blocks(workdir, data)
        said.append(f"[{block_id}] 好了，{duration:.1f} 秒。")
    pending = [
        _string(item, "段号")
        for item in items
        if isinstance(item, Mapping) and item.get("状态") != BLOCK_DONE
    ]
    if pending:
        said.append(f"还有没生成的段：{'、'.join(pending)}。补齐之后再运行一次 --generate。")
        return "\n".join(said)
    segments = [segments_dir / (_string(item, "文件") or "") for item in items if isinstance(item, Mapping)]
    title = str(data.get("标题") or "未命名")
    final = workdir / f"配音-{safe_title(title)}.wav"
    assemble(workdir, segments, final, run=run)
    said.append(f"整轨拼好了：{show(final)}")
    placed = publish(home, title, final, data, run=run, project=chosen_project)
    said.append(f"也放进工作台了：{show(placed)}（类型「{KIND}」）。")
    try:
        brain.log(home, "配音", f"为《{title}》生成配音（{len(items)} 段）")
    except brain.BrainError as error:
        said.append(f"工作日志没记上（{error}），不影响这份配音；跟会员说一声。")
    return "\n".join(said)


# ---- 交付物 ----


def _page_history(home: Path) -> list[dict[str, Any]]:
    """这个 skill 已经出过哪些配音交付物（读各目录的清单）。读不出的目录跳过。"""
    folder = deliverable.folder(home) / SKILL
    found: list[dict[str, Any]] = []
    if not folder.is_dir():
        return found
    for child in sorted(folder.iterdir()):
        if not child.is_dir() or PAGE_NAME.match(child.name) is None:
            continue
        try:
            data = json.loads((child / deliverable.MANIFEST).read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            found.append(data)
    return found


def next_page(home: Path, title: str) -> tuple[str, int]:
    """同一标题沿用同一个编号、版本加一；新标题取下一个编号。"""
    history = _page_history(home)
    same = [item for item in history if str(item.get("标题", "")) == title]
    if same:
        serial = str(same[0].get("编号", "001"))
        version = max(int(item.get("版本", 0)) for item in same) + 1
        return serial, version
    numbers = []
    for item in history:
        raw = str(item.get("编号", ""))
        if raw.isdigit():
            numbers.append(int(raw))
    return f"{max(numbers, default=0) + 1:03d}", 1


def render_page(title: str, audio_name: str, data: Mapping[str, Any], *, version: int = 1, date_text: str = "") -> str:
    """交付物入口页：一个音频播放器 + 带标注的分段稿。自包含，不引用外部资源。"""
    rows: list[str] = []
    items = data.get("分段")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, Mapping):
                continue
            rows.append(
                "<tr>"
                f"<td>{escape(str(item.get('段号', '')))}</td>"
                f"<td>{float(item.get('实际秒数', item.get('预计秒数', 0)) or 0):.1f}s</td>"
                f"<td>{escape(str(item.get('情绪', '')))}</td>"
                f"<td>{escape(str(item.get('重音', '')))}</td>"
                f"<td>{escape(str(item.get('停顿', '')))}</td>"
                f"<td>{escape(str(item.get('换气', '')))}</td>"
                f"<td>{escape(str(item.get('文本', '')))}</td>"
                "</tr>"
            )
    total = float(data.get("实际总时长", data.get("预计总时长", 0)) or 0)
    shown_date = date_text or brain.today()
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="{theme.logo_data_uri()}">
<title>{escape(title)} · 配音</title>
<style>{theme.css(True)}{CARD_CSS}</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="{theme.logo_data_uri()}" alt="">
<b>Make Money Buddy</b><em>配音</em></div><div class="spacer"></div>
<span class="meta">第 {version} 版 · {shown_date}</span></header>
<main class="sheet">
<p class="eyebrow">配音</p>
<h1>{escape(title)}</h1>
<p class="meta-line">共 {len(rows)} 段 · {clock(total)} · 克隆本人音色 · 响度已统一</p>
<div class="player"><audio controls preload="metadata" src="{escape(audio_name)}"></audio></div>
<h2>分段稿</h2>
<div class="table-wrap"><table>
<thead><tr><th>段</th><th>时长</th><th>情绪</th><th>重音</th><th>停顿</th><th>换气</th><th>台词</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody>
</table></div>
<p class="note">这份配音不持有状态：要改稿或重做某一段，回到对话里说；确认后的改动会重新生成一版。</p>
</main>
</body>
</html>
"""


CARD_CSS = """
main.sheet{max-width:1060px;margin:30px auto 64px;padding:38px 42px 34px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
main.sheet::before{content:"";position:absolute;left:42px;right:42px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.eyebrow{margin:0 0 8px}
h1{margin:0 0 6px;font-size:clamp(29px,4vw,38px);line-height:1.18}
.meta-line{color:var(--muted);margin:0 0 18px;font-size:13.5px}
.player{background:var(--paper);border:1.5px solid var(--line-strong);border-radius:14px;padding:14px 16px;margin:0 0 22px;box-shadow:var(--shadow-hard)}
audio{width:100%;display:block;accent-color:var(--moss)}
h2{margin:0 0 12px;font-size:23px;line-height:1.25}
.table-wrap{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);box-shadow:var(--shadow-hard);overflow:auto}
table{width:100%;border-collapse:collapse;font-size:14px;min-width:760px}
th{font-family:var(--mono);font-size:11px;letter-spacing:.06em;color:var(--muted);text-align:left;padding:11px 13px;border-bottom:1.5px solid var(--line-strong);white-space:nowrap}
td{text-align:left;vertical-align:top;padding:11px 13px;border-bottom:1px solid var(--line)}
tbody tr:last-child td{border-bottom:0}
tbody tr:nth-child(odd){background:rgba(232,176,46,.06)}
td:last-child{min-width:240px}
.note{color:var(--muted);font-size:13px;margin:22px 0 0;line-height:1.7}
@media (max-width:720px){main.sheet{margin:0;padding:22px 16px 28px;border:0;border-radius:0;box-shadow:none}main.sheet::before{display:none}h1{font-size:27px}h2{font-size:20px}}
"""


def publish(
    home: Path,
    title: str,
    audio: Path,
    data: Mapping[str, Any],
    run: RunCommand = run_command,
    project: str = "",
) -> Path:
    """把整轨 WAV 作为交付物放进工作台：编号沿用同一标题，版本加一；清单带上所属项目的编号。"""
    serial, version = next_page(home, title)
    name = f"{serial}-v{version}"
    audio_name = f"配音-{safe_title(title)}.wav"
    seconds = probe_duration(audio, run)
    account = brain.folder(home) / brain.ACCOUNT_PAGE
    platform = (brain.read_field(account, "平台") or "") if account.is_file() else ""
    chosen = project.strip() or str(data.get("项目") or "").strip()
    try:
        claimed = xiangmu.claim(home, project=chosen, title=title, platform=platform)
    except xiangmu.XiangmuError as error:
        raise PeiyinError(str(error)) from error
    project_serial = claimed.serial if claimed is not None else ""
    manifest: dict[str, object] = {
        "标题": title,
        "类型": KIND,
        "日期": date.today().isoformat(),
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": [],
        "摘要": f"{len(data.get('分段', [])) if isinstance(data.get('分段'), list) else 0} 段，{clock(seconds)}，克隆本人音色",
        "音频文件": audio_name,
        "时长": round(seconds, 2),
        "响度目标": f"{LUFS_RANGE[0]:g} ~ {LUFS_RANGE[1]:g} LUFS，真峰值 ≤ {TARGET_TP:g} dBTP",
    }
    if project_serial:
        manifest["项目"] = project_serial
    placed = deliverable.write(
        home,
        SKILL,
        name,
        manifest,
        render_page(title, audio_name, data, version=version, date_text=date.today().isoformat()),
        files={audio_name: audio},
    )
    if project_serial:
        try:
            xiangmu.attach(home, project_serial, manifest=placed / deliverable.MANIFEST)
        except xiangmu.XiangmuError as error:
            raise PeiyinError(f"配音页做好了，但项目页没挂上：{error}") from error
    return placed


# ---- 入口 ----


USAGE = """用法：python3 scripts/peiyin.py --plan 稿子.txt --ref 原声或原视频 [--title 标题]
      python3 scripts/peiyin.py --confirm 工作目录
      python3 scripts/peiyin.py --generate 工作目录 [--only B03,B05] [--no-verify]
      python3 scripts/peiyin.py --status
      python3 scripts/peiyin.py --save-key

  先把长稿改成分段版（每段标情绪、重音、停顿、换气），给会员看过、他点头之后再生成。
  接口、模型、语速指令与响度目标都照交接文档的成功做法写死，不做别的选择。

选项：
  --plan 稿子.txt        按句边界拆成 30–60 秒的段，抽参考音，写 blocks.json 并摆出带标注的分段稿
  --ref 原声或原视频     会员本人 10 秒以上的原声（音频或视频都行），参考音从它里面取
  --title 标题           这份配音的名字；不写就用稿子的文件名
  --ref-start 秒         参考音从第几秒开始（默认取中段）
  --ref-dur 秒           参考音取多长（3–40 秒，默认 15 秒）
  --confirm 工作目录     会员看过分段稿、点头了，把它标成已确认
  --generate 工作目录    逐段生成、拼接、放进工作台；已完成的段跳过
  --only 段号            只重做这几段，例如 B03 或 B03,B05
  --no-verify            跳过逐段转写核对（默认有 faster-whisper 就听一遍）
  --status               看 key、看本机有哪些配音工作目录
  --save-key [key]       把火山方舟 ARK API key 存进 ~/.mmb/peiyin.json；不写 key 就从标准输入读
  --项目 项目编号        显式挂到哪个项目（例如 p001）；不写就按标题认领
"""


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    from .usage import Parser

    parser = Parser(prog="python3 peiyin.py", usage_text=USAGE, entry="python3 peiyin.py")
    parser.add_argument("--plan", metavar="稿子")
    parser.add_argument("--ref", metavar="原声或原视频")
    parser.add_argument("--title", metavar="标题")
    parser.add_argument("--ref-start", type=float, metavar="秒")
    parser.add_argument("--ref-dur", type=float, metavar="秒")
    parser.add_argument("--confirm", metavar="工作目录")
    parser.add_argument("--generate", metavar="工作目录")
    parser.add_argument("--only", metavar="段号")
    parser.add_argument("--no-verify", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--save-key", nargs="?", const="", metavar="key")
    parser.add_argument("--项目", dest="project", metavar="项目编号", default="", help="显式挂到哪个项目（例如 p001）；不写就按标题认领")
    return parser.parse_args(list(argv))


def status(home: Path) -> str:
    """看 key 有没有、本机有哪些配音工作目录。"""
    key = read_key(home)
    lines = ["配音（SeedAudio 1.5，克隆本人音色）"]
    lines.append(f"key：{'已配置' if key else '还没配置'}")
    if not key:
        lines.append(missing_key_message(home))
    root = home / WORK
    found: list[str] = []
    if root.is_dir():
        for child in sorted(root.iterdir()):
            if not child.is_dir() or not (child / BLOCKS).is_file():
                continue
            try:
                data = read_blocks(child)
            except PeiyinError:
                continue
            found.append(f"  - {show(child)}：{data.get('状态', '不知道')}，{len(data.get('分段', []))} 段")
    lines.append(f"工作目录（{show(root)}）：")
    lines.extend(found or ["  （还没有）"])
    lines.append("用法见 --help。")
    return "\n".join(lines)


def plan(
    home: Path,
    script_path: Path,
    ref_path: Path,
    title: str,
    ref_start: float | None,
    ref_dur: float | None,
    project: str = "",
) -> str:
    """出一份带标注的分段稿：抽参考音、拆段、写 blocks.json，等会员确认。"""
    if not read_key(home):
        raise PeiyinError(missing_key_message(home))
    try:
        text = script_path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        raise PeiyinError(f"读不出稿子 {show(script_path)}（{error}）。把稿子存成 UTF-8 的 txt 再试。") from error
    if not text.strip():
        raise PeiyinError(f"稿子 {show(script_path)} 是空的。先把要念的话写进去。")
    duration = probe_duration(ref_path)
    start, dur = pick_reference(duration, ref_start, ref_dur)
    workdir = work_path(home, title)
    reference = workdir / "reference.wav"
    extract_reference(ref_path, reference, start, dur)
    blocks = plan_blocks(text)
    write_blocks(home, title, reference.name, dur, blocks, project=project)
    return "\n".join(
        [
            render_plan(title, blocks),
            "",
            f"参考音：从原声第 {start:.1f} 秒起取了 {dur:.1f} 秒，已整理成 {show(reference)}。",
            "",
            "下一步：先把上面的分段稿给会员看，请他确认情绪、重音、停顿和换气。",
            f"他点头之后运行 --confirm {show(workdir)}，再运行 --generate {show(workdir)}。",
        ]
    )


def run(home: Path, argv: Sequence[str]) -> int:
    """配音的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        args = parse_args(argv)
        if args.save_key is not None:
            value = args.save_key.strip()
            if not value:
                value = sys.stdin.readline().strip()
            path = save_key(home, value)
            said = f"key 已经存进 {show(path)}，以后都用它。不会打印、不会上传。"
        elif args.status:
            said = status(home)
        elif args.plan:
            if not args.ref:
                raise PeiyinError("出分段稿要同时给参考音：--ref 写会员本人 10 秒以上的原声或原视频。")
            title = (args.title or Path(args.plan).stem).strip() or "未命名"
            said = plan(
                home,
                Path(args.plan).expanduser(),
                Path(args.ref).expanduser(),
                title,
                args.ref_start,
                args.ref_dur,
                str(args.project or ""),
            )
        elif args.confirm:
            said = confirm(Path(args.confirm).expanduser())
        elif args.generate:
            said = generate(
                home,
                Path(args.generate).expanduser(),
                only=args.only,
                verify=not args.no_verify,
                project=str(args.project or ""),
            )
        else:
            said = status(home)
    except PeiyinError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, deliverable.DeliverableError, xiangmu.XiangmuError, OSError) as error:
        print(f"问题：读写大脑或交付物时出了问题（{error}）。看看家目录是不是有读写权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：配音出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
