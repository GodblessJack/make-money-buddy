"""贴片（mmb/tiepian.py 与 skill mmb-tiepian）：读词级时间戳、搜素材、清单校验、确认门禁、
ffmpeg overlay 渲染保持原尺寸不覆盖原片、拍片页交付物。

全部离线：假家目录，素材库直接用资产页造；渲染与探测用本机 ffmpeg/ffprobe 现场合成的小样，
没装就跳过；自动转写用注入的假转写器（或直接给转写文件）。绝不碰真实 ~/.mmb，绝不联网。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from helpers import REPO_ROOT, RunResult, make_link, run_python
from copy_guard import assert_copy_clean, visible_text

from mmb import brain, deliverable, sucai, tiepian, tools, zhuanxie

SCRIPT = REPO_ROOT / "skills" / "jianji" / "mmb-tiepian" / "scripts" / "tiepian.py"
SUCAI = Path(".mmb") / "brain" / "sucai"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")


# ---- 小样与资产 ----


def make_video(path: Path, width: int = 320, height: int = 568, seconds: float = 4.0) -> Path:
    """合成一条带声音的小视频，不联网、不依赖真实素材。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"testsrc2=size={width}x{height}:rate=25",
            "-f", "lavfi", "-i", "sine=frequency=440",
            "-t", str(seconds), "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", str(path),
        ],
        capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    assert done.returncode == 0, done.stderr
    return path


def make_image(path: Path, width: int = 160, height: int = 90, color: str = "red") -> Path:
    """合成一张纯色图片（PNG），不需要外部图片素材。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r=1:d=1",
            "-frames:v", "1", str(path),
        ],
        capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    assert done.returncode == 0, done.stderr
    return path


def make_silent_clip(path: Path, width: int = 160, height: int = 90, seconds: float = 1.0, color: str = "blue") -> Path:
    """合成一条无声音的小视频当 b-roll 素材。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:rate=25:d={seconds}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-an", str(path),
        ],
        capture_output=True, encoding="utf-8", errors="replace", check=False,
    )
    assert done.returncode == 0, done.stderr
    return path


def write_asset(
    home: Path,
    identifier: str,
    source: Path,
    kind: str,
    title: str = "",
    description: str = "",
    tags: Sequence[str] = (),
    transcript_text: str = "",
) -> Path:
    """在假家目录的素材库里手写一条资产页（只写贴片与搜索要用的字段）。"""
    folder = home / SUCAI / identifier
    folder.mkdir(parents=True, exist_ok=True)
    fields = {
        "页面": f"{kind}资产",
        "编号": identifier,
        "标题": title or source.stem,
        "类型": kind,
        "原文件": str(source),
        "描述": description,
        "标签": ",".join(tags),
    }
    sections = [
        ("描述", [description] if description else []),
        ("标签", list(tags)),
        ("画面描述", []),
    ]
    text = brain.page(fields, f"{kind}资产《{title or source.stem}》", "资产页。", sections, ["2026-12-14 资产化。"])
    page = folder / "main.md"
    page.write_text(text, encoding="utf-8")
    if transcript_text:
        data = {
            "source": str(source),
            "model": "small",
            "language": "zh",
            "duration": 1.0,
            "segments": [
                {
                    "start": 0.0,
                    "end": 1.0,
                    "text": transcript_text,
                    "words": [{"word": transcript_text, "start": 0.0, "end": 1.0, "probability": 1.0}],
                }
            ],
        }
        (folder / "transcript.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return page


def write_transcript(path: Path, words: Sequence[tuple[str, float, float]], duration: float = 4.0) -> Path:
    """写一份 zhuanxie 形状的词级转写 JSON。"""
    segments = [
        {
            "start": start,
            "end": end,
            "text": text,
            "words": [{"word": text, "start": start, "end": end, "probability": 0.95}],
        }
        for text, start, end in words
    ]
    data = {"source": "样本", "model": "small", "language": "zh", "duration": duration, "segments": segments}
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def tiepian_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假家目录里运行真身仓库里的贴片启动脚本；今天已查过更新，不会联网。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


# ---- 读词级时间戳 ----


def test_读词级时间戳_支持转写文件_剪口播工程_素材目录(tmp_path: Path, home: Path) -> None:
    transcript = write_transcript(
        tmp_path / "转写.json",
        [("今天", 0.2, 0.5), ("讲", 0.5, 0.8), ("早餐", 1.0, 1.4)],
    )
    words = tiepian.read_words(transcript)
    assert [(word.text, word.start, word.end) for word in words] == [
        ("今天", 0.2, 0.5),
        ("讲", 0.5, 0.8),
        ("早餐", 1.0, 1.4),
    ]

    # 剪口播工程目录：里面是 raw_transcript.json，优先认它
    project = tmp_path / "口播_剪辑"
    project.mkdir()
    write_transcript(project / "raw_transcript.json", [("剪口播", 0.0, 0.6)])
    words = tiepian.read_words(project)
    assert [word.text for word in words] == ["剪口播"]

    # 素材库资产目录：里面是 transcript.json
    asset_dir = tmp_path / "sp-abc"
    asset_dir.mkdir()
    write_transcript(asset_dir / "transcript.json", [("早餐素材", 0.0, 0.9)])
    words = tiepian.read_words(asset_dir)
    assert [word.text for word in words] == ["早餐素材"]


def test_读词级时间戳_没有转写或不是词级_说清缺什么(tmp_path: Path) -> None:
    with pytest.raises(tiepian.TiepianError, match="找不到"):
        tiepian.read_words(tmp_path / "没有这个.json")

    markdown = tmp_path / "稿子.md"
    markdown.write_text("# 逐字稿\n\n没有时间戳。", encoding="utf-8")
    with pytest.raises(tiepian.TiepianError, match="词级时间戳"):
        tiepian.read_words(markdown)

    empty = tmp_path / "空转写.json"
    empty.write_text(json.dumps({"segments": [{"text": "只有整段没有词"}]}), encoding="utf-8")
    with pytest.raises(tiepian.TiepianError, match="词级时间戳"):
        tiepian.read_words(empty)


def test_按停顿与标点把词切成带起止秒的台词行() -> None:
    words = [
        tiepian.Word(0.0, 0.3, "大家"),
        tiepian.Word(0.3, 0.6, "好。"),
        tiepian.Word(1.5, 1.8, "今天"),
        tiepian.Word(1.8, 2.2, "讲早餐"),
    ]

    lines = tiepian.transcript_lines(words)

    assert len(lines) == 2
    assert lines[0].text == "大家好。" and lines[0].start == 0.0 and lines[0].end == 0.6
    assert lines[1].text == "今天讲早餐" and lines[1].start == 1.5 and lines[1].end == 2.2


def test_自动找旁边的剪口播工程转写_不喊转写模型(tmp_path: Path) -> None:
    video = tmp_path / "成片.mp4"
    video.write_bytes(b"fake")
    project = tmp_path / "成片_剪辑"
    project.mkdir()
    write_transcript(project / "raw_transcript.json", [("旁白", 0.0, 1.0)])

    transcript, words = tiepian.load_words(Path.home(), video)

    assert transcript == project / "raw_transcript.json"
    assert [word.text for word in words] == ["旁白"]


def test_没有转写时调本机转写_结果写进工作目录(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    video = tmp_path / "成片.mp4"
    video.write_bytes(b"fake")
    workdir = tiepian.work_path(home, "成片")
    calls: list[Path] = []

    def fake_transcribe(source: Path, out_json: Path, model: str, proper_nouns: list[str], **kwargs: object) -> dict[str, object]:
        del kwargs
        calls.append(source)
        payload = {
            "source": str(source),
            "model": model,
            "language": "zh",
            "duration": 2.0,
            "segments": [
                {
                    "start": 0.0,
                    "end": 0.5,
                    "text": "自动转写",
                    "words": [{"word": "自动转写", "start": 0.0, "end": 0.5, "probability": 0.9}],
                }
            ],
        }
        out_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return payload

    monkeypatch.setattr(zhuanxie, "transcribe", fake_transcribe)

    transcript, words = tiepian.load_words(home, video, workdir=workdir)

    assert calls == [video]
    assert transcript == workdir / tiepian.TRANSCRIPT_FILE
    assert [word.text for word in words] == ["自动转写"]


# ---- 搜素材 ----


def test_搜索素材_复用素材库_命中标签描述与转写(home: Path, tmp_path: Path) -> None:
    image = tmp_path / "早餐店.png"
    image.write_bytes(b"img")
    video = tmp_path / "晨跑.mp4"
    video.write_bytes(b"vid")
    note = tmp_path / "备忘.txt"
    note.write_text("早餐前跑步", encoding="utf-8")
    write_asset(home, "sp-breakfast", image, "图片", "早餐店", "早餐店门口排队的客人", ["早餐", "美食"])
    write_asset(home, "sp-run", video, "视频", "晨跑", "早上五点的街道", ["运动"], transcript_text="跑完去吃早餐")
    write_asset(home, "sp-note", note, "文本", "备忘", "跑步计划", ["计划"])

    hits = tiepian.search_assets(home, "早餐")

    by_id = {hit.identifier: hit for hit in hits}
    assert set(by_id) == {"sp-breakfast", "sp-run"}
    assert "标签" in by_id["sp-breakfast"].matched and "描述" in by_id["sp-breakfast"].matched
    assert "转写" in by_id["sp-run"].matched
    assert by_id["sp-breakfast"].path == image
    assert tiepian.search_assets(home, "不存在的词") == []


# ---- 清单校验 ----


def valid_assets(home: Path, tmp_path: Path) -> tuple[Path, Path]:
    image = tmp_path / "早餐.png"
    image.write_bytes(b"img")
    clip = tmp_path / "空镜.mp4"
    clip.write_bytes(b"vid")
    write_asset(home, "sp-img", image, "图片", "早餐图", "早餐", ["早餐"])
    write_asset(home, "sp-clip", clip, "视频", "空镜", "街景", ["空镜"])
    return image, clip


def test_清单校验_合法清单规整成按起秒排好的条目(home: Path, tmp_path: Path) -> None:
    image, clip = valid_assets(home, tmp_path)
    entries = [
        {"起秒": 5.5, "止秒": 8, "素材编号": "sp-clip", "贴法": "全屏", "文字": "街景"},
        {"起秒": 1, "止秒": 3.5, "素材编号": "sp-img", "贴法": "画中画"},
    ]

    shots = tiepian.validate_plan(home, entries, 10.0)

    assert [shot.identifier for shot in shots] == ["sp-img", "sp-clip"]
    assert shots[0].start == 1.0 and shots[0].end == 3.5 and shots[0].placement == "画中画"
    assert shots[0].text == "" and shots[0].source == image and shots[0].kind == "图片"
    assert shots[1].text == "街景" and shots[1].source == clip and shots[1].kind == "视频"


def test_清单校验_越界() -> None:
    entries = [{"起秒": 3.0, "止秒": 12.0, "素材编号": "sp-img", "贴法": "画中画"}]
    with pytest.raises(tiepian.TiepianError, match="越界"):
        tiepian.validate_plan(Path("/tmp"), entries, 10.0)

    entries = [{"起秒": -1.0, "止秒": 2.0, "素材编号": "sp-img", "贴法": "画中画"}]
    with pytest.raises(tiepian.TiepianError, match="起秒"):
        tiepian.validate_plan(Path("/tmp"), entries, 10.0)

    entries = [{"起秒": 3.0, "止秒": 3.0, "素材编号": "sp-img", "贴法": "画中画"}]
    with pytest.raises(tiepian.TiepianError, match="起秒"):
        tiepian.validate_plan(Path("/tmp"), entries, 10.0)


def test_清单校验_贴法只认画中画全屏角落() -> None:
    entries = [{"起秒": 0.0, "止秒": 1.0, "素材编号": "sp-img", "贴法": "分屏"}]
    with pytest.raises(tiepian.TiepianError, match="贴法"):
        tiepian.validate_plan(Path("/tmp"), entries, 10.0)


def test_清单校验_素材不存在_不是图视频_原文件不见(home: Path, tmp_path: Path) -> None:
    with pytest.raises(tiepian.TiepianError, match="素材库里没有编号"):
        tiepian.validate_plan(
            home,
            [{"起秒": 0.0, "止秒": 1.0, "素材编号": "sp-nope", "贴法": "全屏"}],
            10.0,
        )

    audio = tmp_path / "声音.mp3"
    audio.write_bytes(b"audio")
    write_asset(home, "sp-audio", audio, "音频", "声音", "配乐", ["配乐"])
    with pytest.raises(tiepian.TiepianError, match="视频或图片"):
        tiepian.validate_plan(
            home,
            [{"起秒": 0.0, "止秒": 1.0, "素材编号": "sp-audio", "贴法": "画中画"}],
            10.0,
        )

    gone = tmp_path / "没了.png"
    write_asset(home, "sp-gone", gone, "图片", "丢了", "图", ["图"])
    with pytest.raises(tiepian.TiepianError, match="原文件"):
        tiepian.validate_plan(
            home,
            [{"起秒": 0.0, "止秒": 1.0, "素材编号": "sp-gone", "贴法": "画中画"}],
            10.0,
        )


def test_清单校验_缺字段_类型不对_空清单都拦下(home: Path, tmp_path: Path) -> None:
    valid_assets(home, tmp_path)
    with pytest.raises(tiepian.TiepianError, match="没有"):
        tiepian.validate_plan(home, [], 10.0)

    with pytest.raises(tiepian.TiepianError, match="起秒"):
        tiepian.validate_plan(home, [{"起秒": "第一秒", "止秒": 2, "素材编号": "sp-img", "贴法": "画中画"}], 10.0)

    with pytest.raises(tiepian.TiepianError, match="止秒"):
        tiepian.validate_plan(home, [{"起秒": 0, "素材编号": "sp-img", "贴法": "画中画"}], 10.0)

    with pytest.raises(tiepian.TiepianError, match="素材编号"):
        tiepian.validate_plan(home, [{"起秒": 0, "止秒": 1, "贴法": "画中画"}], 10.0)

    with pytest.raises(tiepian.TiepianError, match="文字"):
        tiepian.validate_plan(
            home,
            [{"起秒": 0, "止秒": 1, "素材编号": "sp-img", "贴法": "画中画", "文字": 123}],
            10.0,
        )


# ---- 确认门禁与渲染（要 ffmpeg） ----


def prepared_flow(home: Path, tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    """造一条 4 秒 320×568 的成片、一份词级转写、两条可贴素材和一份三处贴片的清单。"""
    source = make_video(tmp_path / "口播成片.mp4", 320, 568, 4.0)
    image = make_image(tmp_path / "早餐.png", 160, 90, "red")
    clip = make_silent_clip(tmp_path / "街景.mp4", 160, 90, 1.0, "blue")
    write_asset(home, "sp-img", image, "图片", "早餐店", "早餐店门口排队", ["早餐"])
    write_asset(home, "sp-clip", clip, "视频", "街景空镜", "街道空镜", ["空镜"], transcript_text="早餐店门口")
    transcript = write_transcript(
        tmp_path / "转写.json",
        [("大家好", 0.0, 0.6), ("今天讲早餐", 0.6, 1.5), ("先说三个例子", 1.5, 2.6), ("最后总结", 2.6, 3.6)],
        duration=4.0,
    )
    listing = tmp_path / "清单.json"
    listing.write_text(
        json.dumps(
            [
                {"起秒": 0.5, "止秒": 2.0, "素材编号": "sp-img", "贴法": "画中画", "文字": "早餐店空镜"},
                {"起秒": 2.0, "止秒": 3.5, "素材编号": "sp-clip", "贴法": "全屏", "文字": "街景过渡"},
                {"起秒": 0.0, "止秒": 0.4, "素材编号": "sp-img", "贴法": "角落", "文字": "角落标"},
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return source, transcript, listing, image


@needs_ffmpeg
def test_未确认不渲染_确认后按原尺寸出片且不覆盖原片_并出贴片页(home: Path, tmp_path: Path) -> None:
    source, transcript, listing, _ = prepared_flow(home, tmp_path)
    original_digest = digest(source)

    said = tiepian.plan(home, source, listing, transcript=transcript, title="早餐视频")
    workdir = tiepian.work_path(home, "早餐视频")
    data = tiepian.read_plan(workdir)
    assert data["状态"] == tiepian.STATE_WAIT
    assert "确认" in said and "早餐店空镜" in said and "画中画" in said and "全屏" in said and "角落" in said
    assert not (workdir / tiepian.OUTPUT_NAME).exists()

    with pytest.raises(tiepian.TiepianError, match="确认"):
        tiepian.render(home, str(workdir))
    assert not (workdir / tiepian.OUTPUT_NAME).exists(), "未确认不许渲染出新成片"
    assert not deliverable.folder(home).exists(), "未确认不该出交付物"

    confirmed = tiepian.confirm(home, str(workdir))
    assert "已确认" in confirmed
    assert tiepian.read_plan(workdir)["状态"] == tiepian.STATE_CONFIRMED

    rendered = tiepian.render(home, str(workdir))
    assert "成片" in rendered and "工作台" in rendered

    output = workdir / tiepian.OUTPUT_NAME
    assert output.is_file()
    assert output.resolve() != source.resolve()
    assert digest(source) == original_digest, "原片一个字节都不能动"
    assert source.is_file()

    info = sucai.probe(output)
    source_info = sucai.probe(source)
    assert (info.width, info.height) == (source_info.width, source_info.height) == (320, 568)
    assert info.has_audio and info.has_video
    assert abs(info.duration - 4.0) < 0.4

    placed = deliverable.place(home, tiepian.SKILL, "001-v1")
    assert placed.is_dir()
    manifest = json.loads((placed / deliverable.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["类型"] == tiepian.KIND == "贴片页"
    assert manifest["skill"] == "mmb-tiepian"
    assert manifest["编号"] == "001" and manifest["版本"] == 1
    assert manifest["入口文件"] == "index.html"
    video_name = str(manifest["成片文件"])
    assert video_name == tiepian.OUTPUT_NAME
    assert (placed / video_name).is_file()
    assert len(manifest["清单"]) == 3
    assert manifest.get("项目"), "贴片页应该认领/挂到一个项目"

    page = (placed / manifest["入口文件"]).read_text(encoding="utf-8")
    assert "<video" in page and video_name in page
    assert "早餐店空镜" in page and "街景过渡" in page and "角落标" in page
    assert "画中画" in page and "全屏" in page and "角落" in page
    assert deliverable.self_contained(page, [video_name]) == []

    log_text = "\n".join(brain.recent_log_entries(home))
    assert "贴片" in log_text and "早餐视频" in log_text


@needs_ffmpeg
def test_重新计划要重新确认_同一标题重做版本加一(home: Path, tmp_path: Path) -> None:
    source, transcript, listing, _ = prepared_flow(home, tmp_path)
    tiepian.plan(home, source, listing, transcript=transcript, title="重做测试")
    workdir = tiepian.work_path(home, "重做测试")
    tiepian.confirm(home, str(workdir))
    tiepian.render(home, str(workdir))

    # 重新出一版清单：状态回到等会员确认，旧确认不延续
    tiepian.plan(home, source, listing, transcript=transcript, title="重做测试")
    assert tiepian.read_plan(workdir)["状态"] == tiepian.STATE_WAIT
    with pytest.raises(tiepian.TiepianError, match="确认"):
        tiepian.render(home, str(workdir))

    tiepian.confirm(home, str(workdir))
    tiepian.render(home, str(workdir))
    first = deliverable.place(home, tiepian.SKILL, "001-v1")
    second = deliverable.place(home, tiepian.SKILL, "001-v2")
    assert first.is_dir() and second.is_dir(), "同一标题重做：编号不变，版本加一，旧版留着"
    manifest = json.loads((second / deliverable.MANIFEST).read_text(encoding="utf-8"))
    assert manifest["编号"] == "001" and manifest["版本"] == 2


def test_没装ffmpeg时_渲染说清装法不甩traceback(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / "成片.mp4"
    source.write_bytes(b"fake")
    workdir = tiepian.work_path(home, "没ffmpeg")
    workdir.mkdir(parents=True)
    tiepian.save_plan(
        workdir,
        {
            "标题": "没ffmpeg",
            "成片": str(source),
            "转写": "",
            "时长": 4.0,
            "宽": 320,
            "高": 568,
            "清单": [{"起秒": 0.0, "止秒": 1.0, "素材编号": "sp-img", "贴法": "画中画", "文字": ""}],
            "状态": tiepian.STATE_CONFIRMED,
            "创建": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    monkeypatch.setattr(tools, "find_tool", lambda name: None)

    with pytest.raises(tiepian.TiepianError, match="ffmpeg"):
        tiepian.render(home, str(workdir))


def test_交付物页面自包含_两次发布版本递增(home: Path, tmp_path: Path) -> None:
    """publish 不跑 ffmpeg：用假成片文件测编号/版本与页面。"""
    fake = tmp_path / "假成片.mp4"
    fake.write_bytes(b"fake")
    image = tmp_path / "图.png"
    image.write_bytes(b"img")
    write_asset(home, "sp-img", image, "图片", "图", "图", ["图"])
    shot = tiepian.Shot(
        start=0.5, end=2.0, identifier="sp-img", placement="画中画", text="说明", source=image, title="图", kind="图片"
    )
    plan = {
        "标题": "同一标题",
        "成片": str(fake),
        "时长": 4.0,
        "宽": 320,
        "高": 568,
        "清单": [{"起秒": 0.5, "止秒": 2.0, "素材编号": "sp-img", "贴法": "画中画", "文字": "说明"}],
    }

    first = tiepian.publish(home, "同一标题", fake, plan, [shot])
    second = tiepian.publish(home, "同一标题", fake, plan, [shot])
    assert first.name == "001-v1" and second.name == "001-v2"
    manifest = json.loads((second / deliverable.MANIFEST).read_text(encoding="utf-8"))
    page = (second / str(manifest["入口文件"])).read_text(encoding="utf-8")
    assert deliverable.self_contained(page, [str(manifest["成片文件"])]) == []


# ---- 启动脚本（假家目录） ----


def test_启动脚本_帮助与状态_搜索_中文不甩traceback(home: Path, tiepian_cli: Callable[..., RunResult], tmp_path: Path) -> None:
    help_result = tiepian_cli("--help")
    assert help_result.code == 0, help_result.output
    assert "用法" in help_result.output and "plan" in help_result.output and "confirm" in help_result.output
    assert "render" in help_result.output
    assert "Traceback" not in help_result.output

    status = tiepian_cli()
    assert status.code == 0, status.output
    assert "贴片" in status.output and "Traceback" not in status.output

    source = tmp_path / "早餐.png"
    source.write_bytes(b"img")
    write_asset(home, "sp-breakfast", source, "图片", "早餐店", "早餐店门口排队", ["早餐", "美食"])
    found = tiepian_cli("search", "早餐")
    assert found.code == 0, found.output
    assert "sp-breakfast" in found.output and str(source.resolve()) in found.output
    assert "Traceback" not in found.output

    missing = tiepian_cli("search", "不存在的词")
    assert missing.code == 0, missing.output
    assert "没找到" in missing.output and "Traceback" not in missing.output

    unknown = tiepian_cli("不认识")
    assert unknown.code == 1, unknown.output
    assert "问题" in unknown.output and "Traceback" not in unknown.output


@needs_ffmpeg
def test_启动脚本_完整流程_读台词_出清单_未确认拦住_确认后渲染(
    home: Path, tiepian_cli: Callable[..., RunResult], tmp_path: Path
) -> None:
    source, transcript, listing, _ = prepared_flow(home, tmp_path)

    lines = tiepian_cli("lines", str(source), "--转写", str(transcript))
    assert lines.code == 0, lines.output
    assert "大家好" in lines.output and "今天讲早餐" in lines.output
    assert "0.0" in lines.output and "3.6" in lines.output
    assert "Traceback" not in lines.output

    planned = tiepian_cli("plan", str(source), "--转写", str(transcript), "--清单", str(listing), "--标题", "早餐视频")
    assert planned.code == 0, planned.output
    assert "等会员确认" in planned.output and "早餐店空镜" in planned.output
    assert "Traceback" not in planned.output

    workdir = tiepian.work_path(home, "早餐视频")
    blocked = tiepian_cli("render", str(workdir))
    assert blocked.code == 1, blocked.output
    assert "确认" in blocked.output and "Traceback" not in blocked.output
    assert not (workdir / tiepian.OUTPUT_NAME).exists()

    confirmed = tiepian_cli("confirm", str(workdir))
    assert confirmed.code == 0, confirmed.output
    rendered = tiepian_cli("render", str(workdir))
    assert rendered.code == 0, rendered.output
    assert "工作台" in rendered.output and "Traceback" not in rendered.output
    assert (workdir / tiepian.OUTPUT_NAME).is_file()
    assert deliverable.place(home, tiepian.SKILL, "001-v1").is_dir()


def test_通过链接调用启动脚本_也找得到仓库并出中文(home: Path) -> None:
    entry = home / ".claude" / "skills" / "mmb-tiepian"
    entry.parent.mkdir(parents=True)
    make_link(REPO_ROOT / "skills" / "jianji" / "mmb-tiepian", entry)
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    result = run_python(entry / "scripts" / "tiepian.py", cwd=home)

    assert result.code == 0, result.output
    assert "贴片" in result.output and "Traceback" not in result.output


def test_贴片页新视觉_共享设计系统自包含_可见文字通过文案守卫(tmp_path: Path) -> None:
    shot = tiepian.Shot(
        start=0.5,
        end=2.0,
        identifier="sp-img",
        placement="画中画",
        text="说明",
        source=tmp_path / "图.png",
        title="图",
        kind="图片",
    )
    html = tiepian.render_page("早餐视频", "成片-贴片.mp4", {"宽": 1080, "高": 1920, "时长": 4.0}, [shot], version=2, date_text="2026-12-15")

    assert 'class="dlv-bar"' in html and "data:font/woff2;base64," in html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in html
    for old in ("#1d1d1f", "#e5e5ea", "-apple-system"):
        assert old not in html
    assert '<video' in html and "成片-贴片.mp4" in html
    assert deliverable.self_contained(html, ["成片-贴片.mp4"]) == []
    text = visible_text(html)
    assert "共 1 处" in text and "原片未覆盖" in text
    assert_copy_clean(text, "贴片页")
