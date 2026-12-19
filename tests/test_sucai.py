"""素材库（mmb/sucai.py）：四类素材建档、属性、缩略图/抽帧联系单、ASR、描述标签、搜索、队列。

全部离线：用假家目录，ffmpeg / ffprobe 用 PATH 上的假命令或现场合成的小样，
转写用注入的假转写器，绝不联网、绝不跑真 whisper 大模型、绝不碰真实 ~/.mmb。
需要 ffmpeg/ffprobe 的测试逐个加跳过守卫；文本与标准库 EXIF 测试不依赖外部程序。
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import zipfile
from pathlib import Path
from typing import Any

import pytest

from mmb import brain, fengmian, sucai

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")

VIDEO_EXTS = sucai.VIDEO_EXTENSIONS


def make_video(path: Path, seconds: float = 2.0) -> Path:
    """合成一条带声音的小样；不联网、不依赖真实素材。"""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(path),
        ],
        check=True,
    )
    return path


def make_silent_video(path: Path, seconds: float = 1.0) -> Path:
    """合成一条没有声音轨的视频（b-roll 常见）。"""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=25",
            "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an",
            str(path),
        ],
        check=True,
    )
    return path


def make_audio(path: Path, seconds: float = 2.0) -> Path:
    """合成一条 16k 单声道 wav 小样。"""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=16000",
            "-t", str(seconds), "-c:a", "pcm_s16le",
            str(path),
        ],
        check=True,
    )
    return path


def make_image(path: Path, width: int = 64, height: int = 48) -> Path:
    """现场合成一张纯色图片（PNG/JPEG 由后缀决定）。"""
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c=0x336699:s={width}x{height}:r=1:d=1",
            "-frames:v", "1", str(path),
        ],
        check=True,
    )
    return path


def make_exif_jpeg(path: Path) -> Path:
    """手搓一张带 EXIF 的 JPEG（只用标准库，不需要 ffmpeg）。

    厂商 AcmeCam、型号 ModelX、拍摄时间 2026:12:11 09:30:00、GPS 31.23N 121.47E、64×48。
    """
    make_data = b"AcmeCam\x00"
    model_data = b"ModelX\x00"
    dt_data = b"2026:12:11 09:30:00\x00"

    def rational(value: int, denominator: int = 1) -> bytes:
        return struct.pack("<II", value, denominator)

    lat_data = rational(31) + rational(13) + rational(48)
    lon_data = rational(121) + rational(28) + rational(12)

    ifd0_offset = 8
    ifd0_size = 2 + 4 * 12 + 4
    exif_offset = ifd0_offset + ifd0_size
    exif_size = 2 + 3 * 12 + 4
    gps_offset = exif_offset + exif_size
    gps_size = 2 + 4 * 12 + 4
    data_start = gps_offset + gps_size
    make_at = data_start
    model_at = make_at + len(make_data)
    dt_at = model_at + len(model_data)
    lat_at = dt_at + len(dt_data)
    lon_at = lat_at + len(lat_data)

    def entry(tag: int, typ: int, count: int, value: int | bytes) -> bytes:
        head = struct.pack("<HHI", tag, typ, count)
        if isinstance(value, int):
            return head + struct.pack("<I", value)
        return head + value.ljust(4, b"\x00")

    ifd0 = struct.pack("<H", 4) + b"".join(
        [
            entry(0x010F, 2, len(make_data), make_at),
            entry(0x0110, 2, len(model_data), model_at),
            entry(0x8769, 4, 1, exif_offset),
            entry(0x8825, 4, 1, gps_offset),
        ]
    ) + struct.pack("<I", 0)
    exif_ifd = struct.pack("<H", 3) + b"".join(
        [
            entry(0x9003, 2, len(dt_data), dt_at),
            entry(0xA002, 4, 1, 64),
            entry(0xA003, 4, 1, 48),
        ]
    ) + struct.pack("<I", 0)
    gps_ifd = struct.pack("<H", 4) + b"".join(
        [
            entry(0x0001, 2, 2, b"N\x00"),
            entry(0x0002, 5, 3, lat_at),
            entry(0x0003, 2, 2, b"E\x00"),
            entry(0x0004, 5, 3, lon_at),
        ]
    ) + struct.pack("<I", 0)
    tiff = (
        b"II"
        + struct.pack("<HI", 42, ifd0_offset)
        + ifd0
        + exif_ifd
        + gps_ifd
        + make_data
        + model_data
        + dt_data
        + lat_data
        + lon_data
    )
    payload = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    sof_payload = b"\x08" + struct.pack(">HH", 48, 64) + b"\x01\x01\x11\x00"
    sof = b"\xff\xc0" + struct.pack(">H", len(sof_payload) + 2) + sof_payload
    path.write_bytes(b"\xff\xd8" + app1 + sof + b"\xff\xd9")
    return path


def make_pdf(path: Path) -> Path:
    """手搓一份结构上能打开的最小 PDF（只用标准库）。"""
    path.write_bytes(
        b"%PDF-1.4\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )
    return path


def make_docx(path: Path, text: str = "早餐店文档正文") -> Path:
    """手搓一份最小 Word（.docx）文档：zip 里放 word/document.xml。"""
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return path


def make_doc(path: Path) -> Path:
    """手搓一份老版 Word（.doc）文件头（OLE 复合文档标记）。"""
    path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 128)
    return path


def fake_transcriber(path: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
    """注入的假转写器：不看内容，直接给固定的转写。"""
    return {
        "source": str(path),
        "model": model,
        "language": "zh",
        "duration": 2.0,
        "prompt": "以下是普通话口播，用简体中文。",
        "segments": [
            {
                "start": 0.0,
                "end": 1.0,
                "text": "大家好，今天讲口播怎么剪。",
                "words": [{"word": "大家好", "start": 0.0, "end": 0.5, "probability": 1.0}],
            },
            {
                "start": 1.0,
                "end": 2.0,
                "text": "早餐前先看一遍素材。",
                "words": [{"word": "早餐", "start": 1.0, "end": 1.5, "probability": 1.0}],
            },
        ],
    }


@pytest.fixture
def library(home: Path) -> Path:
    """会员的一个素材文件夹，里面有几条素材。"""
    folder = home / "Desktop" / "口播素材"
    folder.mkdir(parents=True)
    return folder


# ---- 四类素材的认领 ----


def test_扩展名表覆盖四类素材() -> None:
    for name, kind in [
        ("a.mp4", sucai.KIND_VIDEO), ("a.mov", sucai.KIND_VIDEO), ("a.mkv", sucai.KIND_VIDEO),
        ("a.jpg", sucai.KIND_IMAGE), ("a.jpeg", sucai.KIND_IMAGE), ("a.png", sucai.KIND_IMAGE),
        ("a.webp", sucai.KIND_IMAGE), ("a.heic", sucai.KIND_IMAGE),
        ("a.mp3", sucai.KIND_AUDIO), ("a.wav", sucai.KIND_AUDIO), ("a.m4a", sucai.KIND_AUDIO), ("a.flac", sucai.KIND_AUDIO),
        ("a.txt", sucai.KIND_TEXT), ("a.md", sucai.KIND_TEXT), ("a.srt", sucai.KIND_TEXT),
        ("a.pdf", sucai.KIND_DOCUMENT), ("a.doc", sucai.KIND_DOCUMENT), ("a.docx", sucai.KIND_DOCUMENT),
    ]:
        assert sucai.kind_of(Path(name)) == kind, name
    assert sucai.kind_of(Path("a.exe")) is None
    assert sucai.VIDEO_EXTENSIONS and sucai.IMAGE_EXTENSIONS and sucai.AUDIO_EXTENSIONS and sucai.TEXT_EXTENSIONS
    assert sucai.DOCUMENT_EXTENSIONS == frozenset({"pdf", "doc", "docx"})


def test_扫描文件夹覆盖四类素材_按修改时间新的在前(home: Path, library: Path) -> None:
    paths = [
        library / "甲.mp4", library / "乙.jpg", library / "丙.mp3", library / "丁.txt",
    ]
    for index, path in enumerate(paths):
        path.write_bytes(b"x" * 10)
        moment = 1_700_000_000 + index * 100
        os.utime(path, (moment, moment))
    (library / "无关.exe").write_bytes(b"x")

    found = sucai.find_materials(library)

    assert [path.name for path in found] == ["丁.txt", "丙.mp3", "乙.jpg", "甲.mp4"]
    assert [path.name for path in sucai.find_videos(library)] == ["甲.mp4"]


def test_视频抽帧数随时长在3到5之间() -> None:
    assert len(sucai.frame_times(5.0)) == 3
    assert len(sucai.frame_times(20.0)) == 4
    assert len(sucai.frame_times(120.0)) == 5
    assert all(0 <= at < 120.0 for at in sucai.frame_times(120.0))
    assert len(sucai.frame_times(1.0, count=9)) == 5  # 再多也封顶 5 帧
    assert len(sucai.frame_times(1.0, count=0)) == 3


# ---- 视频（原本的 39 号票行为） ----


@needs_ffmpeg
def test_单条视频资产化_抽声音_转写_生成资产页(home: Path, library: Path) -> None:
    video = make_video(library / "第一条.mp4")

    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    assert record.identifier
    folder = sucai.asset_folder(home, record.identifier)
    assert folder.is_dir(), "资产目录没建"
    assert (folder / "audio.wav").is_file(), "没抽出声音"
    transcript = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
    assert transcript["segments"], transcript  # 转写结果落了盘
    said = (folder / "main.md").read_text(encoding="utf-8")
    assert said.startswith("---"), said  # 资产页是大脑页面
    assert "视频资产" in said and "第一条" in said, said
    assert "转写" in said and "audio.wav" in said, said
    assert "口播怎么剪" in said, said  # 转写正文写进了资产页
    assert "## 时间线" in said, said


@needs_ffmpeg
def test_视频属性_抽帧拼联系单_写进资产页(home: Path, library: Path) -> None:
    video = make_video(library / "属性.mp4", seconds=2.0)

    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    probe = sucai.probe(video)
    assert probe.duration == pytest.approx(2.0, abs=0.2)
    assert (probe.width, probe.height) == (320, 568)
    assert probe.fps == "25"
    assert probe.has_audio and probe.has_video
    assert record.kind == sucai.KIND_VIDEO
    assert 3 <= len(record.frames) <= 5, record.frames
    for frame in record.frames:
        assert frame.is_file(), frame
    assert record.sheet is not None and record.sheet.is_file(), "联系单没拼出来"
    page = record.page
    assert brain.read_field(page, "类型") == "视频"
    assert brain.read_field(page, "原文件") == str(video.resolve())
    assert brain.read_field(page, "尺寸") == "320×568"
    assert brain.read_field(page, "时长") != ""
    assert (brain.read_field(page, "大小") or "").endswith("字节")
    assert brain.read_field(page, "联系单") == "联系单.jpg"
    said = page.read_text(encoding="utf-8")
    assert "## 描述" in said and "## 标签" in said and "## 画面描述" in said and "## 时间线" in said
    assert "第 1 帧" in said and "联系单.jpg" in said


@needs_ffmpeg
def test_联系单_ffmpeg没有drawtext时照样拼图(home: Path, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_drawtext() -> bool:
        return False

    monkeypatch.setattr(fengmian, "ffmpeg_has_drawtext", no_drawtext)
    video = make_video(library / "不带字.mp4", seconds=1.0)

    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    assert record.sheet is not None and record.sheet.is_file()


@needs_ffmpeg
def test_视频没有声音轨_照样抽帧建档(home: Path, library: Path) -> None:
    video = make_silent_video(library / "空镜.mp4")

    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    assert record.kind == sucai.KIND_VIDEO
    assert record.sheet is not None and record.sheet.is_file()
    assert not record.audio.is_file()
    said = record.page.read_text(encoding="utf-8")
    assert "没有声音轨" in said, said


@needs_ffmpeg
def test_同一条视频重复导入_不重复转写(home: Path, library: Path) -> None:
    video = make_video(library / "同一条.mp4")
    calls: list[Path] = []

    def counting(path: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
        calls.append(path)
        return fake_transcriber(path, model, proper_nouns)

    first = sucai.ingest(home, video, transcriber=counting)
    second = sucai.ingest(home, video, transcriber=counting)

    assert first.identifier == second.identifier
    assert len(calls) == 1, f"重复导入不该重复转写，调了 {len(calls)} 次"
    assert second.reused, "第二次该认出已经资产化过"


@needs_ffmpeg
def test_批量导入_先转最近N条_其余的进队列(home: Path, library: Path) -> None:
    names = "一二三四五"
    videos = [make_video(library / f"第{name}条.mp4", seconds=1.0) for name in names]
    for index, video in enumerate(videos):
        moment = 1_700_000_000 + index * 100  # 依次变新：第一条最旧，第五条最新
        os.utime(video, (moment, moment))

    report = sucai.ingest_many(home, library, first=3, transcriber=fake_transcriber)

    assert report.done == 3, report
    got = sorted(path.name for path in report.imported)
    want = sorted(["第三条.mp4", "第四条.mp4", "第五条.mp4"])
    assert got == want, f"{got} != {want}"  # 先转最新的 3 条
    queue = sucai.read_queue(home)
    assert len(queue) == 2, queue  # 剩下两条进了队列
    assert sorted(Path(item["path"]).name for item in queue) == ["第一条.mp4", "第二条.mp4"], queue
    # 队列里写清了在等什么
    raw = json.loads((brain.folder(home) / "sucai" / "queue.json").read_text(encoding="utf-8"))
    assert isinstance(raw, list) and len(raw) == 2, raw


@needs_ffmpeg
def test_队列处理_把排队的也资产化(home: Path, library: Path) -> None:
    videos = [make_video(library / f"排队{name}.mp4", seconds=1.0) for name in "一二三四"]
    report = sucai.ingest_many(home, library, first=1, transcriber=fake_transcriber)
    assert report.done == 1
    assert len(sucai.read_queue(home)) == 3

    processed = sucai.process_queue(home, transcriber=fake_transcriber)

    assert processed.done == 3, processed
    assert sucai.read_queue(home) == [], "处理完队列该清空"
    for video in videos:
        folder = sucai.find_asset(home, video)
        assert folder is not None and (folder / "transcript.json").is_file(), video


@needs_ffmpeg
def test_队列里的视频不见了_如实跳过不报错(home: Path, library: Path) -> None:
    video = make_video(library / "会没的.mp4", seconds=1.0)
    sucai.ingest_many(home, library, first=0, transcriber=fake_transcriber)
    assert len(sucai.read_queue(home)) == 1
    video.unlink()

    processed = sucai.process_queue(home, transcriber=fake_transcriber)

    assert processed.done == 0
    assert processed.missing == 1
    assert sucai.read_queue(home) == []


@needs_ffmpeg
def test_没装ffmpeg时_说清楚怎么办(home: Path, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = make_video(library / "没ffmpeg.mp4")
    monkeypatch.setattr(sucai, "find_tool", lambda name: None)

    with pytest.raises(sucai.SucaiError) as found:
        sucai.ingest(home, video, transcriber=fake_transcriber)

    assert "ffmpeg" in str(found.value), str(found.value)
    assert "Traceback" not in str(found.value)


@needs_ffmpeg
def test_转写质量差时_提示可以开人声分离(home: Path, library: Path) -> None:
    video = make_video(library / "听不清.mp4")

    def bad_transcriber(path: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
        result = fake_transcriber(path, model, proper_nouns)
        for segment in result["segments"]:
            for word in segment["words"]:
                word["probability"] = 0.3  # 普遍没把握
        return result

    record = sucai.ingest(home, video, transcriber=bad_transcriber)

    assert record.low_confidence, "听写质量差要标出来"
    said = (sucai.asset_folder(home, record.identifier) / "main.md").read_text(encoding="utf-8")
    assert "人声分离" in said or "听写质量" in said, said  # 提示可以开人声分离再转一次


@needs_ffmpeg
def test_人声分离_显式要求时才做_没装demucs时降级提示(home: Path, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = make_video(library / "要分离.mp4")
    monkeypatch.setattr(sucai, "find_tool", lambda name: None if name == "demucs" else shutil.which(name))

    with pytest.raises(sucai.SucaiError) as found:
        sucai.ingest(home, video, separate=True, transcriber=fake_transcriber)

    message = str(found.value)
    assert "demucs" in message and "装" in message, message  # 没装就清楚降级提示，不静默
    assert "Traceback" not in message


@needs_ffmpeg
def test_默认不做人声分离_只抽声音(home: Path, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = make_video(library / "默认的.mp4")
    monkeypatch.setattr(sucai, "find_tool", lambda name: None if name == "demucs" else shutil.which(name))

    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    assert record.audio.is_file()
    assert not (record.audio.parent / "vocals.wav").exists(), "默认不做人声分离"


@needs_ffmpeg
def test_资产化写进工作日志(home: Path, library: Path) -> None:
    video = make_video(library / "留痕.mp4")

    sucai.ingest(home, video, transcriber=fake_transcriber)

    entries = brain.recent_log_entries(home)
    assert any("素材" in entry and "资产" in entry for entry in entries), entries


@needs_ffmpeg
def test_列出素材库_每条一行(home: Path, library: Path) -> None:
    for name in ("甲.mp4", "乙.mp4"):
        make_video(library / name, seconds=1.0)
    sucai.ingest_many(home, library, first=10, transcriber=fake_transcriber)

    listing = sucai.list_assets(home)

    assert len(listing) == 2, listing
    assert all("audio.wav" in line or "转写" in line for line in listing), listing


@needs_ffmpeg
def test_扫描指定文件夹里的视频_嵌套与无关文件不算(home: Path, library: Path) -> None:
    make_video(library / "算的.mp4", seconds=1.0)
    nested = library / "已发布"
    nested.mkdir()
    make_video(nested / "也算.mp4", seconds=1.0)
    (library / "笔记.md").write_text("不是视频", encoding="utf-8")
    (library / "封面.png").write_bytes(b"png")

    found = sucai.find_videos(library)

    names = sorted(path.name for path in found)
    assert names == ["也算.mp4", "算的.mp4"], names


# ---- 图片 ----


def test_图片EXIF_标准库解析_写进资产页(home: Path, library: Path) -> None:
    image = make_exif_jpeg(library / "带EXIF.jpg")

    record = sucai.ingest(home, image)

    assert record.kind == sucai.KIND_IMAGE
    page = record.page
    assert brain.read_field(page, "类型") == "图片"
    assert brain.read_field(page, "拍摄时间") == "2026-12-11 09:30:00"
    assert brain.read_field(page, "设备") == "AcmeCam ModelX"
    assert brain.read_field(page, "位置") == "31.230000, 121.470000"
    assert brain.read_field(page, "尺寸") == "64×48"
    assert brain.read_field(page, "标签") == ""
    assert brain.read_field(page, "描述") == ""
    said = page.read_text(encoding="utf-8")
    assert "图片资产" in said and "带EXIF" in said
    assert "## 描述" in said and "## 标签" in said and "## 时间线" in said
    assert "31.230000" in said and "2026-12-11 09:30:00" in said


@needs_ffmpeg
def test_图片生成缩略图_尺寸写进资产页_幂等(home: Path, library: Path) -> None:
    image = make_image(library / "照片.png", width=96, height=64)

    first = sucai.ingest(home, image)
    second = sucai.ingest(home, image)

    assert first.kind == sucai.KIND_IMAGE
    assert first.thumbnail is not None and first.thumbnail.is_file(), "缩略图没生成"
    assert first.thumbnail.name == "thumbnail.jpg"
    assert brain.read_field(first.page, "尺寸") == "96×64"
    assert brain.read_field(first.page, "缩略图") == "thumbnail.jpg"
    assert brain.read_field(first.page, "类型") == "图片"
    listing = sucai.list_assets(home)
    assert len(listing) == 1 and "图片" in listing[0], listing
    assert second.reused and second.identifier == first.identifier
    assert len(list(sucai.root(home).glob("*/main.md"))) == 1


# ---- 音频 ----


@needs_ffmpeg
def test_音频素材_属性_转写_资产页(home: Path, library: Path) -> None:
    audio = make_audio(library / "口播音频.wav", seconds=2.0)
    calls: list[Path] = []

    def counting(path: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
        calls.append(path)
        return fake_transcriber(path, model, proper_nouns)

    record = sucai.ingest(home, audio, transcriber=counting)

    assert record.kind == sucai.KIND_AUDIO
    assert record.duration == pytest.approx(2.0, abs=0.2)
    assert len(calls) == 1
    assert record.audio.is_file() and record.transcript.is_file()
    assert brain.read_field(record.page, "类型") == "音频"
    assert brain.read_field(record.page, "时长") != ""
    assert brain.read_field(record.page, "尺寸") == ""
    assert "音频资产" in record.page.read_text(encoding="utf-8")
    assert "口播怎么剪" in record.page.read_text(encoding="utf-8")


# ---- 文本 ----


def test_文本素材_字数摘要_正文_txt_md_srt都认(home: Path, library: Path) -> None:
    content = "今天去拍了早餐店的晨间客流。\n\n镜头先扫蒸笼，再拍老板打包，最后是门口排队的人。"
    text_file = library / "早餐脚本.md"
    text_file.write_text(content, encoding="utf-8")

    record = sucai.ingest(home, text_file)

    assert record.kind == sucai.KIND_TEXT
    assert record.text_content is not None and record.text_content.is_file()
    assert record.text_content.read_text(encoding="utf-8") == content
    page = record.page
    assert brain.read_field(page, "类型") == "文本"
    expected_chars = len("".join(content.split()))
    assert brain.read_field(page, "字数") == str(expected_chars)
    summary = brain.read_field(page, "摘要") or ""
    assert summary.startswith("今天去拍了早餐店")
    assert len(summary) <= 101
    said = page.read_text(encoding="utf-8")
    assert "文本资产" in said and "## 正文" in said and "## 时间线" in said
    assert "镜头先扫蒸笼" in said
    listing = sucai.list_assets(home)
    assert len(listing) == 1 and "文本" in listing[0] and "字" in listing[0], listing


def test_文本素材_srt与txt也认(home: Path, library: Path) -> None:
    for name in ("字幕.srt", "提纲.txt"):
        path = library / name
        path.write_text("1\n00:00:00,000 --> 00:00:01,000\n大家好\n", encoding="utf-8")
        record = sucai.ingest(home, path)
        assert record.kind == sucai.KIND_TEXT
        assert brain.read_field(record.page, "类型") == "文本"


# ---- 文档：PDF 与 Word ----


def test_文档素材_pdf_word都能扫描建档_保留原文件路径与基本属性(home: Path, library: Path) -> None:
    pdf = make_pdf(library / "品牌手册.pdf")
    docx = make_docx(library / "口播提纲.docx")
    doc = make_doc(library / "老方案.doc")

    records = [sucai.ingest(home, path) for path in (pdf, docx, doc)]

    assert [record.kind for record in records] == [sucai.KIND_DOCUMENT] * 3
    for path, record in zip((pdf, docx, doc), records):
        page_text = record.page.read_text(encoding="utf-8")
        assert brain.read_field(record.page, "类型") == "文档"
        assert brain.read_field(record.page, "原文件") == str(path.resolve())
        assert brain.read_field(record.page, "格式") in ("PDF", "Word（docx）", "Word（doc）")
        assert brain.read_field(record.page, "大小") != ""
        assert "文档资产" in page_text and "## 描述" in page_text and "## 标签" in page_text
        assert "## 正文" in page_text
    assert "另存为 .docx 或 PDF" in records[2].page.read_text(encoding="utf-8"), "老版 Word 读不出正文时要如实说清缺什么"


def test_文档素材_agent写入摘要描述标签正文后_按内容搜得到(home: Path, library: Path) -> None:
    pdf = make_pdf(library / "品牌手册.pdf")
    record = sucai.ingest(home, pdf)

    page = sucai.describe(
        home,
        record.identifier,
        summary="品牌手册讲早餐店的招牌产品和定价策略。",
        description="早餐店品牌手册",
        tags="品牌,早餐,菜单",
        text_body="第一章：招牌产品是现磨豆浆和手抓饼。\n第二章：定价策略走亲民路线。",
    )

    assert brain.read_field(page, "摘要") == "品牌手册讲早餐店的招牌产品和定价策略。"
    assert brain.read_field(page, "描述") == "早餐店品牌手册"
    assert brain.read_field(page, "标签") == "品牌,早餐,菜单"
    body = page.parent / sucai.TEXT_NAME
    assert body.is_file() and "现磨豆浆" in body.read_text(encoding="utf-8")
    assert brain.read_field(page, "字数") == str(len("第一章：招牌产品是现磨豆浆和手抓饼。第二章：定价策略走亲民路线。"))
    text = page.read_text(encoding="utf-8")
    assert "## 摘要" in text and "现磨豆浆" in text

    by_body = sucai.search(home, "现磨豆浆")
    assert len(by_body) == 1 and by_body[0].identifier == record.identifier
    assert by_body[0].path == pdf.resolve()
    assert "正文" in by_body[0].matched
    by_summary = sucai.search(home, "定价策略")
    assert len(by_summary) == 1 and "摘要" in by_summary[0].matched
    by_desc = sucai.search(home, "品牌手册")
    assert len(by_desc) == 1
    assert sucai.search(home, "不存在的词") == []


def test_文档坏了_给会员看得懂的中文提示_不建档(home: Path, library: Path) -> None:
    bad_pdf = library / "坏文件.pdf"
    bad_pdf.write_bytes(b"this is not a pdf")
    bad_docx = library / "坏文档.docx"
    bad_docx.write_bytes(b"not a zip")
    bad_doc = library / "坏旧文档.doc"
    bad_doc.write_bytes(b"not ole")

    for path, hint in ((bad_pdf, "PDF"), (bad_docx, "Word"), (bad_doc, "Word")):
        with pytest.raises(sucai.SucaiError) as caught:
            sucai.ingest(home, path)
        message = str(caught.value)
        assert hint in message and "Traceback" not in message, (path.name, message)
        assert "文件" in message and ("坏了" in message or "打不开" in message), (path.name, message)
    assert list(sucai.root(home).glob("*/main.md")) == []


def test_扫描文件夹含坏文档_好文档照常建档_坏文档说清(home: Path, library: Path) -> None:
    good_pdf = make_pdf(library / "好手册.pdf")
    good_docx = make_docx(library / "好提纲.docx")
    bad = library / "坏文件.pdf"
    bad.write_bytes(b"bad")
    for index, path in enumerate([good_pdf, good_docx, bad]):
        moment = 1_700_000_000 + index * 100
        os.utime(path, (moment, moment))

    report = sucai.ingest_many(home, library, first=10)

    assert report.done == 2, report
    assert sorted(path.name for path in report.imported) == ["好手册.pdf", "好提纲.docx"]
    assert len(report.failed) == 1 and "坏文件.pdf" in report.failed[0] and "PDF" in report.failed[0], report.failed
    assert len(list(sucai.root(home).glob("*/main.md"))) == 2


def test_重复扫描同一文档_不重复建档(home: Path, library: Path) -> None:
    docx = make_docx(library / "提纲.docx")
    first = sucai.ingest(home, docx)
    second = sucai.ingest(home, docx)
    assert second.reused and second.identifier == first.identifier
    assert len(list(sucai.root(home).glob("*/main.md"))) == 1


def test_文档命令行_describe写摘要正文_search命中中文输出(
    home: Path, library: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pdf = make_pdf(library / "品牌手册.pdf")
    record = sucai.ingest(home, pdf)

    code = sucai.main(
        [
            "describe",
            record.identifier,
            "--摘要",
            "品牌手册的一句话摘要",
            "--正文",
            "正文里有早餐店的定价策略。",
            "--标签",
            "品牌,早餐",
            "--home",
            str(home),
        ]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert "摘要" in out and "正文" in out and "标签" in out

    code = sucai.main(["search", "定价策略", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 0 and record.identifier in out and str(pdf.resolve()) in out, out

    listing = sucai.main(["list", "--home", str(home)])
    out = capsys.readouterr().out
    assert listing == 0 and "文档" in out and "品牌手册" in out, out


# ---- 描述、标签与搜索 ----


def test_描述与标签_写入资产页_搜索命中标签描述正文(home: Path, library: Path) -> None:
    breakfast = library / "早餐脚本.md"
    breakfast.write_text("今天去拍早餐店，蒸笼冒热气。", encoding="utf-8")
    sport = library / "运动日记.txt"
    sport.write_text("早上跑了五公里。", encoding="utf-8")
    first = sucai.ingest(home, breakfast)
    second = sucai.ingest(home, sport)

    page = sucai.describe(home, first.identifier, description="早餐店晨间客流口播脚本", tags="早餐, 美食")
    sucai.describe(home, second.identifier, tags=["运动", "晨跑"])

    assert brain.read_field(page, "描述") == "早餐店晨间客流口播脚本"
    assert brain.read_field(page, "标签") == "早餐,美食"
    said = page.read_text(encoding="utf-8")
    assert "## 描述" in said and "早餐店晨间客流口播脚本" in said
    assert "## 标签" in said and "- 早餐" in said and "- 美食" in said
    assert "写入" in said.split("## 时间线")[-1]

    by_tag = sucai.search(home, "美食")
    assert len(by_tag) == 1 and by_tag[0].identifier == first.identifier
    assert by_tag[0].path == breakfast.resolve()
    assert "标签" in by_tag[0].matched

    by_description = sucai.search(home, "晨间客流")
    assert len(by_description) == 1 and by_description[0].identifier == first.identifier
    assert "描述" in by_description[0].matched

    by_text = sucai.search(home, "蒸笼冒热气")
    assert len(by_text) == 1 and by_text[0].identifier == first.identifier
    assert "正文" in by_text[0].matched

    by_other = sucai.search(home, "五公里")
    assert len(by_other) == 1 and by_other[0].identifier == second.identifier
    assert sucai.search(home, "不存在的词") == []


@needs_ffmpeg
def test_搜索命中视频转写文字(home: Path, library: Path) -> None:
    video = make_video(library / "转写素材.mp4", seconds=1.0)
    record = sucai.ingest(home, video, transcriber=fake_transcriber)

    hits = sucai.search(home, "口播怎么剪")

    assert len(hits) == 1, hits
    assert hits[0].identifier == record.identifier
    assert hits[0].path == video.resolve()
    assert "转写" in hits[0].matched


def test_命令行_describe与search_中文输出(home: Path, library: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text_file = library / "早餐.txt"
    text_file.write_text("早餐店排队的人很多。", encoding="utf-8")
    record = sucai.ingest(home, text_file)

    code = sucai.main(
        ["describe", record.identifier, "--描述", "早餐店排队画面", "--标签", "早餐,美食", "--home", str(home)]
    )
    out = capsys.readouterr().out
    assert code == 0, out
    assert record.identifier in out and "描述" in out and "标签" in out

    code = sucai.main(["search", "美食", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert record.identifier in out
    assert str(text_file.resolve()) in out

    code = sucai.main(["search", "没有这个", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 0 and "没找到" in out, out

    code = sucai.main(["describe", "sp-不存在", "--描述", "x", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 1 and "Traceback" not in out and "问题" in out, out

    code = sucai.main(["search", "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 1 and "Traceback" not in out and "问题" in out, out

    code = sucai.main(["describe", record.identifier, "--home", str(home)])
    out = capsys.readouterr().out
    assert code == 1 and "Traceback" not in out and "问题" in out, out


# ---- 幂等与四类素材队列 ----


@needs_ffmpeg
def test_四类素材批量导入_排队与继续处理(home: Path, library: Path) -> None:
    video = make_video(library / "视频.mp4", seconds=1.0)
    image = make_image(library / "图片.png")
    audio = make_audio(library / "音频.wav", seconds=1.0)
    text_file = library / "文本.txt"
    text_file.write_text("一段文本素材。", encoding="utf-8")
    for index, path in enumerate([video, image, audio, text_file]):
        moment = 1_700_000_000 + index * 100
        os.utime(path, (moment, moment))

    report = sucai.ingest_many(home, library, first=2, transcriber=fake_transcriber)

    assert report.done == 2, report
    assert sorted(path.name for path in report.imported) == ["文本.txt", "音频.wav"]
    queue = sucai.read_queue(home)
    assert sorted(Path(item["path"]).name for item in queue) == ["图片.png", "视频.mp4"]

    processed = sucai.process_queue(home, transcriber=fake_transcriber)

    assert processed.done == 2, processed
    assert sucai.read_queue(home) == []
    for path in [video, image, audio, text_file]:
        folder = sucai.find_asset(home, path)
        assert folder is not None and (folder / "main.md").is_file(), path


def test_重复扫描同一文本_不重复建档(home: Path, library: Path) -> None:
    text_file = library / "重复.txt"
    text_file.write_text("重复扫描看看。", encoding="utf-8")
    first = sucai.ingest(home, text_file)
    second = sucai.ingest(home, text_file)
    assert second.reused and second.identifier == first.identifier
    assert len(list(sucai.root(home).glob("*/main.md"))) == 1


# ---- 帮助、类型入口 ----


def test_帮助与乱写参数_说中文不甩traceback(capsys: pytest.CaptureFixture[str]) -> None:
    code = sucai.main(["--help"])
    assert code == 0
    said = capsys.readouterr().out
    assert "用法" in said and "素材" in said, said
    assert "describe" in said and "search" in said, said

    code = sucai.main(["不认识"])
    captured = capsys.readouterr()
    assert code == 1
    assert "Traceback" not in (captured.out + captured.err), captured


def test_mypy_友好的类型入口存在() -> None:
    """模块级常量与类型是标注好的：外部能按类型用。"""
    assert isinstance(VIDEO_EXTS, frozenset)
    record = sucai.Record(
        identifier="x",
        source=Path("x.mp4"),
        audio=Path("audio.wav"),
        transcript=Path("transcript.json"),
        page=Path("main.md"),
        duration=1.0,
        low_confidence=False,
        reused=False,
    )
    assert record.identifier == "x"
