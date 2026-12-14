"""素材库：把会员的历史视频资产化，存进 `~/.mmb/brain/sucai/`（票 39）。

每条视频一个资产目录（`sucai/<编号>/`）：抽出的声音（`audio.wav`）、转写结果（`transcript.json`）、
资产页（`main.md`，大脑页面约定：frontmatter + 当前结论 + 只追加时间线）。以后采访、写稿、剪辑、复盘
共用这一份转写，不重复转写。

默认只抽声音（ffmpeg）；听写质量差、或会员显式要求时才做人声分离（demucs），没装就清楚降级提示，不静默。
素材很多时：先转最近 N 条（默认 3 条），其余写进队列 `sucai/queue.json` 排队待处理，`queue` 子命令接着处理。

只用 Python 标准库；ffmpeg / ffprobe / demucs 通过本机外部命令调用。
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import brain
from .links import show
from .tools import find_tool

# 转写器的形状：给它（抽出的声音、模型名、专名表），拿回转写结果（zhuanxie.transcribe 返回的那一种）。
Transcriber = Callable[[Path, str, list[str]], dict[str, Any]]

# 素材库在大脑里的目录。
SUCAI = "sucai"
# 队列文件：批量导入时还没轮到的视频排在这里。
QUEUE = "queue.json"
# 一个资产目录里固定的三件。
AUDIO_NAME = "audio.wav"
TRANSCRIPT_NAME = "transcript.json"
PAGE_NAME = "main.md"

# 认得的视频扩展名。
VIDEO_EXTENSIONS = frozenset({"mp4", "mov", "mkv", "avi", "flv", "webm", "m4v", "wmv", "3gp", "mts", "m2ts"})

# 一次批量导入，先转最近这么几条；其余的进队列。
DEFAULT_FIRST = 3

# 转写里词的平均把握低于这条线，就算「听写质量差」：提示可以开人声分离再转一次。
LOW_CONFIDENCE = 0.6

_OUTPUT: list[str] = []  # main() 走这里攒要说的话；测试里经 last_output() 看


class SucaiError(Exception):
    """素材资产化做不下去。消息是给会员和 agent 看的中文，写明该怎么办。"""


@dataclass(frozen=True)
class Record:
    """一条已经资产化的视频：编号、原视频、抽出的声音、转写、资产页、时长、听写质量、是不是复用的。"""

    identifier: str
    source: Path
    audio: Path
    transcript: Path
    page: Path
    duration: float
    low_confidence: bool
    reused: bool


@dataclass(frozen=True)
class Report:
    """一趟批量导入或队列处理的结果：成了几条、哪几条、几条不见了、几条没做成。"""

    done: int
    imported: tuple[Path, ...] = ()
    missing: int = 0
    failed: tuple[str, ...] = ()


@dataclass(frozen=True)
class Probe:
    """ffprobe 量出来的一条视频：时长（秒）、有没有声音轨。"""

    duration: float
    has_audio: bool


def root(home: Path) -> Path:
    """素材库的目录。"""
    return brain.folder(home) / SUCAI


def queue_path(home: Path) -> Path:
    """队列文件的位置。"""
    return root(home) / QUEUE


def last_output() -> str:
    """main() 最近一次攒下的话（测试用）。"""
    return "\n".join(_OUTPUT)


def identifier_of(video: Path) -> str:
    """一条视频的编号：按它的绝对路径取一段哈希，路径不动编号就不变。"""
    digest = hashlib.sha1(str(video.resolve()).encode("utf-8")).hexdigest()[:10]
    return f"sp-{digest}"


def asset_folder(home: Path, identifier: str) -> Path:
    """一个编号对应的资产目录。"""
    return root(home) / identifier


def find_asset(home: Path, video: Path) -> Path | None:
    """这条视频资产化过没有：返回它的资产目录，没有返回 None。"""
    folder = asset_folder(home, identifier_of(video))
    return folder if folder.is_dir() else None


def find_videos(folder: Path) -> list[Path]:
    """一个文件夹里的全部视频（含嵌套），按修改时间新的在前。"""
    found: list[Path] = []
    try:
        walker = sorted(folder.rglob("*"))
    except OSError as error:
        raise SucaiError(f"素材文件夹 {show(folder)} 看不了（{error.strerror or error}）。") from error
    for path in walker:
        try:
            if path.is_file() and not path.is_symlink() and path.suffix.lower().lstrip(".") in VIDEO_EXTENSIONS:
                found.append(path)
        except OSError:
            continue
    found.sort(key=lambda path: (_mtime(path), str(path)), reverse=True)
    return found


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def probe(video: Path) -> Probe:
    """用 ffprobe 量这条视频的时长、有没有声音轨。量不了说清楚是视频坏了还是没装 ffprobe。"""
    ffprobe = find_tool("ffprobe")
    if ffprobe is None:
        raise SucaiError(
            "这台机器上找不到 ffprobe（量视频信息的工具，跟 ffmpeg 一起装）。"
            "先装好 ffmpeg，再运行一次刚才的命令。"
        )
    done = subprocess.run(
        [ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0:
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(f"这条视频读不出来（ffprobe 说：\n{tail}\n）。看看它是不是坏的。")
    try:
        info = json.loads(done.stdout)
    except ValueError as error:
        raise SucaiError("这条视频读不出来（ffprobe 的输出看不懂）。") from error
    streams = info.get("streams", []) if isinstance(info, dict) else []
    duration = 0.0
    if isinstance(info, dict):
        try:
            duration = float(info.get("format", {}).get("duration", 0.0))
        except (TypeError, ValueError):
            duration = 0.0
    has_audio = any(isinstance(stream, dict) and stream.get("codec_type") == "audio" for stream in streams)
    return Probe(duration=duration, has_audio=has_audio)


def extract_audio(video: Path, wav: Path) -> None:
    """把视频的声音抽成 16k 单声道 wav（转写要的形状）。原始视频只读。"""
    ffmpeg = find_tool("ffmpeg")
    if ffmpeg is None:
        raise SucaiError(
            "这台机器上找不到 ffmpeg（抽声音的工具）。"
            "先装好 ffmpeg（Windows 上装完把 AI 软件关了重开），再运行一次刚才的命令。"
        )
    done = subprocess.run(
        [ffmpeg, "-hide_banner", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if done.returncode != 0 or not wav.is_file():
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(f"抽声音没做成（ffmpeg 说：\n{tail}\n）。看看这条视频是不是坏的。")


def separate_vocals(wav: Path, out_wav: Path) -> Path:
    """人声分离（demucs）：把 wav 里的人声提出来。没装 demucs 就清楚降级提示，不静默。"""
    demucs = find_tool("demucs")
    if demucs is None:
        raise SucaiError(
            "你要求做人声分离（把背景音滤掉再转写），但这台机器上还没装 demucs。\n"
            "  安装办法：python3 -m pip install demucs（Windows 上把 python3 换成 py；要联网，会带几百 MB 的模型）\n"
            "  不想装就不加「人声分离」，直接用抽出来的声音转写。"
        )
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(
        [demucs, "--two-stems", "vocals", "-o", str(out_wav.parent / "_demucs"), str(wav)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    candidates = sorted((out_wav.parent / "_demucs").rglob("vocals.wav")) if (out_wav.parent / "_demucs").is_dir() else []
    if done.returncode != 0 or not candidates:
        tail = "\n".join((done.stderr or "").strip().splitlines()[-3:])
        raise SucaiError(
            f"人声分离没做成（demucs 说：\n{tail}\n）。"
            "不分离也能转写：去掉「人声分离」再运行一次。"
        )
    candidates[0].replace(out_wav)
    return out_wav


def transcribe_default(audio: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
    """默认的转写：走 mmb/zhuanxie.py（faster-whisper），抽到 16k 单声道 wav 直接喂给模型。"""
    from . import zhuanxie  # 用到才加载：CI 里没有 faster-whisper 也不影响导入本模块

    out = audio.parent / TRANSCRIPT_NAME
    try:
        return zhuanxie.transcribe(
            audio,
            out,
            model,
            proper_nouns,
            allow_download=True,
            home=Path.home(),
            already_16k_wav=True,
            source_label=str(audio),
        )
    except zhuanxie.TranscribeError as error:
        raise SucaiError(str(error)) from error


def words_confidence(transcript: dict[str, Any]) -> float:
    """转写里全部词的平均把握（0–1）；一个词都没有返回 1.0（无从判断，不误报）。"""
    scores: list[float] = []
    for segment in transcript.get("segments", []):
        if not isinstance(segment, dict):
            continue
        for word in segment.get("words", []):
            if isinstance(word, dict) and isinstance(word.get("probability"), (int, float)):
                scores.append(float(word["probability"]))
    return sum(scores) / len(scores) if scores else 1.0


def transcript_text(transcript: dict[str, Any]) -> str:
    """转写结果的正文：一句一句连起来。"""
    lines: list[str] = []
    for segment in transcript.get("segments", []):
        if isinstance(segment, dict) and isinstance(segment.get("text"), str) and segment["text"].strip():
            lines.append(segment["text"].strip())
    return "\n".join(lines)


def read_queue(home: Path) -> list[dict[str, str]]:
    """队列里还排着的视频；没有队列是空列表，队列坏了照实报错。"""
    path = queue_path(home)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SucaiError(f"素材队列（{show(path)}）读不懂：{error}。把它删掉，再重新导入一次素材。") from error
    if not isinstance(data, list):
        raise SucaiError(f"素材队列（{show(path)}）读不懂：里面应该是一份排队的清单。把它删掉，再重新导入一次素材。")
    return [item for item in data if isinstance(item, dict) and isinstance(item.get("path"), str)]


def write_queue(home: Path, items: list[dict[str, str]]) -> None:
    """把队列写回去；空了就把文件删掉。先写临时文件再换名。"""
    path = queue_path(home)
    if not items:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
        return
    try:
        brain.write(path, json.dumps(items, ensure_ascii=False, indent=2) + "\n")
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error


def _asset_page(record: Record, transcript: dict[str, Any], *, placeholder: bool = False) -> str:
    """资产页的内容：frontmatter + 元数据 + 转写正文 + 只追加时间线。"""
    fields: dict[str, str] = {
        "页面": "视频资产",
        "编号": record.identifier,
        "标题": record.source.stem,
        "来源": str(record.source),
        "时长秒": f"{record.duration:.3f}",
        "声音": AUDIO_NAME,
        "转写": TRANSCRIPT_NAME,
        "模型": str(transcript.get("model", "")),
        "更新": brain.today(),
    }
    if placeholder:
        fields["占位"] = "是"
    bullets = [
        f"原视频：{show(record.source)}",
        f"时长：{record.duration:.1f} 秒",
        f"抽出的声音：{AUDIO_NAME}（采访、写稿、剪辑、复盘共用这一份，不重复转写）",
        f"转写：{TRANSCRIPT_NAME}（模型 {transcript.get('model', '（未知）')}）",
    ]
    if record.low_confidence:
        bullets.append(
            "听写质量：普遍没把握——这份转写错字可能偏多。要更准，重新导入时开「人声分离」"
            "（python3 -m mmb.sucai import <视频> --separate；没装 demucs 会告诉你怎么装）。"
        )
    text_body = transcript_text(transcript)
    sections: list[tuple[str, list[str]]] = [
        ("资产", bullets),
        ("转写正文", text_body.splitlines() if text_body else ["（这条视频没有转出文字：可能没有说话声。）"]),
    ]
    timeline = [f"{brain.today()} 资产化：抽出声音、转写完成{'；听写质量差，建议人声分离后重转' if record.low_confidence else ''}。"]
    return brain.page(fields, f"视频资产《{record.source.stem}》", "这条历史视频资产化之后的档案。", sections, timeline)


def ingest(
    home: Path,
    video: Path,
    *,
    separate: bool = False,
    model: str = "small",
    proper_nouns: list[str] | None = None,
    transcriber: Transcriber | None = None,
) -> Record:
    """把一条视频资产化：抽声音 →（可选：人声分离）→ 转写 → 写资产页。已经资产化过的直接复用，不重复转写。"""
    video = video.expanduser()
    if not video.is_file():
        raise SucaiError(f"找不到这条视频：{show(video)}。看看路径是不是写错了。")
    if video.suffix.lower().lstrip(".") not in VIDEO_EXTENSIONS:
        raise SucaiError(f"{show(video)} 不是认得的视频（认得的是：{'、'.join(sorted(VIDEO_EXTENSIONS))}）。")

    existing = find_asset(home, video)
    identifier = identifier_of(video)
    folder = asset_folder(home, identifier)
    if existing is not None and (existing / TRANSCRIPT_NAME).is_file() and (existing / AUDIO_NAME).is_file():
        return Record(
            identifier=identifier,
            source=video,
            audio=existing / AUDIO_NAME,
            transcript=existing / TRANSCRIPT_NAME,
            page=existing / PAGE_NAME,
            duration=_page_duration(existing / PAGE_NAME),
            low_confidence=_page_low_confidence(existing / PAGE_NAME),
            reused=True,
        )

    brain.make_skeleton(home)
    folder.mkdir(parents=True, exist_ok=True)
    info = probe(video)
    if not info.has_audio:
        raise SucaiError(f"{show(video)} 里没有声音轨，没法转写。看看是不是给错了文件。")
    wav = folder / AUDIO_NAME
    extract_audio(video, wav)

    source_audio = wav
    if separate:
        source_audio = separate_vocals(wav, folder / "vocals.wav")

    transcribe = transcriber or transcribe_default
    transcript = transcribe(source_audio, model, list(proper_nouns or []))
    try:
        brain.write(folder / TRANSCRIPT_NAME, json.dumps(transcript, ensure_ascii=False, indent=2) + "\n")
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error

    confidence = words_confidence(transcript)
    record = Record(
        identifier=identifier,
        source=video,
        audio=wav,
        transcript=folder / TRANSCRIPT_NAME,
        page=folder / PAGE_NAME,
        duration=info.duration,
        low_confidence=confidence < LOW_CONFIDENCE,
        reused=False,
    )
    try:
        brain.write(record.page, _asset_page(record, transcript))
    except brain.BrainError as error:
        raise SucaiError(str(error)) from error
    try:
        brain.log(home, "素材", f"把《{video.stem}》资产化（{info.duration:.1f} 秒），声音与转写存进素材库 {show(folder)}")
    except brain.BrainError:
        pass  # 留痕是顺手的一步：日志没记上不挡住资产化
    return record


def _page_duration(page: Path) -> float:
    value = brain.read_field(page, "时长秒")
    try:
        return float(value) if value else 0.0
    except ValueError:
        return 0.0


def _page_low_confidence(page: Path) -> bool:
    try:
        return "听写质量：普遍没把握" in page.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return False


def ingest_many(
    home: Path,
    folder: Path,
    *,
    first: int = DEFAULT_FIRST,
    separate: bool = False,
    model: str = "small",
    transcriber: Transcriber | None = None,
) -> Report:
    """批量导入一个文件夹里的视频：先转最近 first 条，其余的写进队列排队。"""
    folder = folder.expanduser()
    if not folder.is_dir():
        raise SucaiError(f"找不到这个素材文件夹：{show(folder)}。看看路径是不是写错了。")
    videos = find_videos(folder)
    if not videos:
        raise SucaiError(f"{show(folder)} 里没找到视频（认得的是：{'、'.join(sorted(VIDEO_EXTENSIONS))}）。")

    first = max(0, first)
    todo, waiting = videos[:first], videos[first:]
    imported: list[Path] = []
    failed: list[str] = []
    for video in todo:
        try:
            ingest(home, video, separate=separate, model=model, transcriber=transcriber)
            imported.append(video)
        except SucaiError as error:
            failed.append(f"{show(video)}：{error}")
    queue = read_queue(home)
    known = {item["path"] for item in queue}
    for video in waiting:
        key = str(video.resolve())
        if key not in known and find_asset(home, video) is None:
            queue.append({"path": key, "queued": brain.today()})
    write_queue(home, queue)
    return Report(done=len(imported), imported=tuple(imported), failed=tuple(failed))


def process_queue(
    home: Path,
    *,
    separate: bool = False,
    model: str = "small",
    transcriber: Transcriber | None = None,
) -> Report:
    """把队列里排着的视频接着资产化；源视频不见了的如实跳过，不报错。"""
    queue = read_queue(home)
    if not queue:
        return Report(done=0)
    imported: list[Path] = []
    failed: list[str] = []
    missing = 0
    remaining: list[dict[str, str]] = []
    for item in queue:
        video = Path(item["path"])
        if not video.is_file():
            missing += 1
            continue
        try:
            ingest(home, video, separate=separate, model=model, transcriber=transcriber)
            imported.append(video)
        except SucaiError as error:
            failed.append(f"{show(video)}：{error}")
            remaining.append(item)  # 没做成的留在队列里，下回再试
    write_queue(home, remaining)
    return Report(done=len(imported), imported=tuple(imported), missing=missing, failed=tuple(failed))


def list_assets(home: Path) -> list[str]:
    """素材库里已经资产化的视频，每条一行：编号、标题、时长、声音与转写位置。"""
    folder = root(home)
    if not folder.is_dir():
        return []
    lines: list[str] = []
    for page in sorted(folder.glob(f"*/{PAGE_NAME}")):
        title = brain.read_field(page, "标题") or page.parent.name
        duration = brain.read_field(page, "时长秒") or "?"
        model = brain.read_field(page, "模型") or "?"
        lines.append(
            f"{page.parent.name}：《{title}》（{duration} 秒）声音 {AUDIO_NAME}、转写 {TRANSCRIPT_NAME}（模型 {model}）"
        )
    return lines


def asset_transcripts(home: Path) -> list[str]:
    """素材库里全部资产页的转写正文（口吻统计用）；还没有资产是空列表。"""
    folder = root(home)
    if not folder.is_dir():
        return []
    texts: list[str] = []
    for page in sorted(folder.glob(f"*/{TRANSCRIPT_NAME}")):
        try:
            data = json.loads(page.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        text = transcript_text(data)
        if text:
            texts.append(text)
    return texts


USAGE = """用法：python3 -m mmb.sucai import <视频或文件夹> [--first N] [--separate]
      python3 -m mmb.sucai queue
      python3 -m mmb.sucai list

把会员的历史视频资产化：抽声音、转写，存进大脑的素材库（~/.mmb/brain/sucai/）。
  import  一条视频：直接资产化；一个文件夹：先转最近 N 条（默认 3 条），其余的进队列。
  queue   把队列里排着的视频接着资产化。
  list    看看素材库里已经有哪些。

选项：
  --first N    批量导入时先转最近 N 条（默认 3 条；0 表示全部排队）
  --separate   做人声分离再转写（要装 demucs；没装会告诉你怎么装）
  --home 目录  大脑的家（测试用；默认是会员的家目录）
"""


def _split_home(argv: list[str]) -> tuple[Path, list[str]]:
    """把 --home 从参数里摘出来；默认会员的家目录。"""
    args = list(argv)
    home = Path.home()
    if "--home" in args:
        index = args.index("--home")
        if index + 1 >= len(args):
            raise SucaiError("--home 后面要跟一个目录。")
        home = Path(args.pop(index + 1)).expanduser()
        args.pop(index)
    return home, args


def main(argv: list[str] | None = None) -> int:
    """素材库的命令行入口。出了什么事都说中文，不甩 traceback。"""
    args = list(sys.argv[1:] if argv is None else argv)
    _OUTPUT.clear()
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        _OUTPUT.append(USAGE)
        return 0
    try:
        home, rest = _split_home(args[1:])
        separate = "--separate" in rest
        rest = [arg for arg in rest if arg != "--separate"]
        first = DEFAULT_FIRST
        if "--first" in rest:
            index = rest.index("--first")
            if index + 1 >= len(rest) or not rest[index + 1].isdigit():
                raise SucaiError("--first 后面要跟一个数字，例如 --first 5。")
            first = int(rest[index + 1])
            del rest[index : index + 2]

        command = args[0]
        if command == "import":
            if len(rest) != 1:
                raise SucaiError("import 后面要跟一个视频文件或一个素材文件夹，例如：import ~/Desktop/口播素材")
            target = Path(rest[0]).expanduser()
            if target.is_dir():
                report = ingest_many(home, target, first=first, separate=separate)
                lines = [f"素材库：先转了 {report.done} 条（最新的），其余的在队列里排队。"]
                lines += [f"  已资产化：{show(path)}" for path in report.imported]
                lines += [f"  没做成：{note}" for note in report.failed]
                waiting = read_queue(home)
                if waiting:
                    lines.append(f"  队列里还排着 {len(waiting)} 条：运行 python3 -m mmb.sucai queue 接着处理。")
                said = "\n".join(lines)
            else:
                record = ingest(home, target, separate=separate)
                if record.reused:
                    said = f"这条视频已经资产化过了：{show(asset_folder(home, record.identifier))}（直接复用，不重复转写）。"
                else:
                    said = (
                        f"资产化完成：《{record.source.stem}》（{record.duration:.1f} 秒）\n"
                        f"  声音与转写：{show(asset_folder(home, record.identifier))}"
                    )
                    if record.low_confidence:
                        said += "\n  听写质量普遍没把握：要更准，加 --separate 重新导入（做人声分离再转）。"
        elif command == "queue":
            report = process_queue(home, separate=separate)
            said = f"队列处理完：成了 {report.done} 条"
            if report.missing:
                said += f"，{report.missing} 条源视频不见了（已跳过）"
            if report.failed:
                said += "\n没做成的：" + "\n".join(f"  {note}" for note in report.failed)
            if report.done == 0 and not report.missing and not report.failed:
                said = "队列里没有排队的素材。"
        elif command == "list":
            listing = list_assets(home)
            said = "素材库里的资产：\n" + "\n".join(f"  {line}" for line in listing) if listing else "素材库里还没有资产。运行 python3 -m mmb.sucai import <文件夹> 把历史视频资产化。"
        else:
            print(f"问题：不认识「{command}」。\n\n{USAGE}")
            _OUTPUT.append(USAGE)
            return 1
    except SucaiError as error:
        print(f"问题：{error}")
        return 1
    except (brain.BrainError, OSError) as error:
        print(f"问题：读写素材库时出了问题（{error}）。看看家目录是不是有写入权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：素材库出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    _OUTPUT.append(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
