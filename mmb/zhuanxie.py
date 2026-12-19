"""转写：把口播素材的声音转成词级时间戳（faster-whisper）。

两条规矩：

- **简体**：small 模型默认吐繁体——本机实测过的坑。所以转写一律带简体中文提示语，
  账号档案里的专名也拼进提示语，专名转写会准很多。
- **直接下载模型**：faster-whisper 缺包时用中文说明怎么装；模型没下过时默认直接联网下载到本机缓存目录，
  下完后后续本地复用。

faster-whisper 是会员机器上才可能有的第三方包：本模块只用标准库就能 import，
真用到它的地方（transcribe）才动态加载。CI 里没有它，测试也不触发模型下载。
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# 认得的模型：faster-whisper 的名字 → 下载来源、大约多大、什么时候选它。
# small 是默认：快，日常口播够用，记得带简体提示语；medium 更准（专名多、口音重时换它），大一倍多。
@dataclass(frozen=True)
class ModelInfo:
    """一个转写模型：下载来源（Hugging Face 仓库）、大约多大、什么时候选它。"""

    repo: str
    size: str
    when: str


MODELS: dict[str, ModelInfo] = {
    "small": ModelInfo("Systran/faster-whisper-small", "约 460 MB", "默认：快，日常口播够用"),
    "medium": ModelInfo("Systran/faster-whisper-medium", "约 1.5 GB", "更准：专名多、口音重、small 错得多时换它"),
}
DEFAULT_MODEL = "small"

# 简体中文提示语：small 不带它会吐繁体（实测）。专名表拼在后面，专名写得准很多。
PROMPT = "以下是普通话口播，用简体中文。"


class TranscribeError(Exception):
    """这一趟转写做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


def module_available() -> bool:
    """这台机器上有没有装 faster-whisper。"""
    return importlib.util.find_spec("faster_whisper") is not None


def cache_root(home: Path) -> Path:
    """模型下载后放的地方（Hugging Face 的缓存目录）；会员设了 HF_HOME 就认它。"""
    custom = os.environ.get("HF_HOME", "").strip()
    if custom:
        return Path(custom).expanduser() / "hub"
    return home / ".cache" / "huggingface" / "hub"


def model_cached(model: str, home: Path) -> bool:
    """这个模型在这台机器上下过没有：看缓存目录里有没有它的目录。"""
    if model not in MODELS:
        return False
    repo = MODELS[model].repo.replace("/", "--")
    try:
        return any((cache_root(home) / f"models--{repo}").glob("snapshots/*/"))
    except OSError:
        return False


def install_advice() -> str:
    """faster-whisper 没装时怎么说。"""
    return (
        "这台机器上还没有 faster-whisper（转写用的 Python 包），先装好再运行：\n"
        "  安装办法：python3 -m pip install faster-whisper（Windows 上把 python3 换成 py）\n"
        "  它会带上几十个 MB 的依赖，从 PyPI 下载。装完再运行一次刚才的命令。"
    )


def download_advice(model: str, home: Path) -> str:
    """模型没下过时的中文说明：下多大、放哪、small 与 medium 怎么选。"""
    info = MODELS[model]
    other = "medium" if model == "small" else "small"
    return (
        f"这台机器上还没有「{model}」这个转写模型。首次使用时联网下载：\n"
        f"  大小：{info.size}，下载后放在 {cache_root(home)}（以后本地复用）\n"
        f"  选哪个：{model} ——{info.when}；{other} ——{MODELS[other].when}\n"
        "当前处于离线模式；连上网后直接再运行一次，或者换一个已有的模型（--model 名字）。"
    )


def make_prompt(proper_nouns: list[str]) -> str:
    """简体提示语，专名表拼在后面（讲者名字、品牌名常提的写上，转写会准很多）。"""
    nouns = [name.strip() for name in proper_nouns if name.strip()]
    if not nouns:
        return PROMPT
    return PROMPT + "会提到：" + "、".join(nouns[:20]) + "。"


def extract_audio(video: Path, wav: Path) -> None:
    """把素材的声音抽成 16k 单声道 wav（转写要的形状）。原始视频只读。"""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not wav.is_file():
        tail = "\n".join((done.stderr or "").strip().splitlines()[-5:])
        raise TranscribeError(f"抽声音没做成（ffmpeg 说：\n{tail}\n）。看看这条素材是不是坏的。")


def transcribe(
    video: Path,
    out_json: Path,
    model: str,
    proper_nouns: list[str],
    allow_download: bool = True,
    home: Path | None = None,
    *,
    already_16k_wav: bool = False,
    source_label: str | None = None,
) -> dict[str, Any]:
    """把素材转写成词级时间戳，写进 out_json，返回写下的内容。

    默认允许直接联网下载缺失的模型（allow_download=True）；仅当调用方显式传 allow_download=False 且本地无缓存时才拦住。
    already_16k_wav 为真时直接把 video 当已抽好的 16k 单声道 wav 喂给模型，不再反复解大视频，也不会删它。
    """
    resolved_home = home if home is not None else Path.home()
    if model not in MODELS:
        known = "、".join(MODELS)
        raise TranscribeError(f"没有「{model}」这个模型，可以写的是：{known}。")
    if not module_available():
        raise TranscribeError(install_advice())
    if not model_cached(model, resolved_home) and not allow_download:
        raise TranscribeError(download_advice(model, resolved_home))
    temp_wav: Path | None = None
    if already_16k_wav:
        wav = video
    else:
        temp_wav = out_json.parent / "_转写用的声音.wav"
        extract_audio(video, temp_wav)
        wav = temp_wav
    try:
        whisper = importlib.import_module("faster_whisper")
        machine = whisper.WhisperModel(model, device="cpu", compute_type="int8", local_files_only=not allow_download)
        segments, info = machine.transcribe(
            str(wav),
            language="zh",
            word_timestamps=True,
            vad_filter=True,
            initial_prompt=make_prompt(proper_nouns),
        )
        written: dict[str, Any] = {
            "source": source_label or str(video),
            "model": model,
            "language": info.language,
            "duration": round(float(info.duration), 3),
            "prompt": make_prompt(proper_nouns),
            "segments": [
                {
                    "start": round(segment.start, 3),
                    "end": round(segment.end, 3),
                    "text": segment.text,
                    "words": [
                        {"word": word.word, "start": round(word.start, 3), "end": round(word.end, 3), "probability": round(word.probability, 3)}
                        for word in (segment.words or [])
                    ],
                }
                for segment in segments
            ],
        }
    except TranscribeError:
        raise
    except Exception as error:  # noqa: BLE001 —— 模型加载、下载失败各说各的，不甩 traceback
        raise TranscribeError(
            f"转写没做成（{type(error).__name__}: {error}）。\n"
            "常见的原因：模型没下完（联网再试一次）、这台机器内存不够（换 small）、或者素材的声音坏了。"
        ) from error
    finally:
        if temp_wav is not None:
            temp_wav.unlink(missing_ok=True)  # 临时抽出来的声音用完就删；工程缓存的 audio.wav 不删
    out_json.write_text(json.dumps(written, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return written


def words_of(transcript: dict[str, Any]) -> list[tuple[float, float, str]]:
    """转写结果里的全部词，按时间排好：（起，止，原文）。"""
    found: list[tuple[float, float, str]] = []
    for segment in transcript.get("segments", []):
        for word in segment.get("words", []):
            found.append((float(word["start"]), float(word["end"]), str(word["word"])))
    found.sort(key=lambda item: (item[0], item[1]))
    return found
