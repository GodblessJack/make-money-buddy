"""转写（zhuanxie）：简体提示语、模型与下载的口径、转写结果的读取。

只测纯函数与文案——真 faster-whisper 的冒烟在 test_jianji.py（默认跳过）；
CI 里没有 faster-whisper，也绝不下载模型。
"""

from __future__ import annotations

from pathlib import Path

from mmb import zhuanxie


def test_简体提示语_不带专名时就是那句() -> None:
    """small 模型默认吐繁体（本机实测的坑）：提示语必须带着「简体中文」。"""
    prompt = zhuanxie.make_prompt([])

    assert "简体中文" in prompt


def test_简体提示语_专名拼在后面() -> None:
    prompt = zhuanxie.make_prompt(["阿珍", "WorkBuddy"])

    assert "简体中文" in prompt and "阿珍" in prompt and "WorkBuddy" in prompt


def test_提示语里的空专名不算() -> None:
    assert zhuanxie.make_prompt(["  ", ""]) == zhuanxie.make_prompt([])


def test_不认识的模型_报有哪几个() -> None:
    import pytest

    with pytest.raises(zhuanxie.TranscribeError, match="没有「banana」这个模型"):
        zhuanxie.transcribe(Path("素材.mp4"), Path("out.json"), "banana", [], False, Path("/假的家"))


def test_模型说明写清下多大放哪与模型选择(tmp_path: Path) -> None:
    advice = zhuanxie.download_advice("small", tmp_path)

    assert "约 460 MB" in advice and "small" in advice and "medium" in advice
    assert str(tmp_path) in advice  # 放哪说清了（假的家目录下）
    assert not zhuanxie.model_cached("small", tmp_path)  # 假的家目录里当然没有


def test_模型没下过时_默认允许直接下载_不拦住会员(tmp_path: Path, monkeypatch: object) -> None:
    """默认 allow_download=True：模型缓存里没有时，直接交给 faster-whisper 下载，不再卡住。"""
    import importlib
    import types
    import pytest

    mp = monkeypatch
    assert isinstance(mp, pytest.MonkeyPatch)

    seen_kwargs: list[dict[str, object]] = []

    class FakeWord:
        word = "你好"
        start = 0.0
        end = 0.5
        probability = 0.95

    class FakeSegment:
        start = 0.0
        end = 0.5
        text = "你好"
        words = [FakeWord()]

    class FakeInfo:
        language = "zh"
        duration = 0.5

    class FakeWhisperModel:
        def __init__(self, model: str, **kwargs: object) -> None:
            seen_kwargs.append({"model": model, **kwargs})

        def transcribe(self, wav: str, **kwargs: object) -> tuple[list[FakeSegment], FakeInfo]:
            return [FakeSegment()], FakeInfo()

    fake_mod = types.SimpleNamespace(WhisperModel=FakeWhisperModel)
    mp.setattr(zhuanxie, "module_available", lambda: True)
    mp.setattr(importlib, "import_module", lambda name: fake_mod)

    wav = tmp_path / "audio.wav"
    wav.write_bytes(b"RIFF")
    out = tmp_path / "transcript.json"

    result = zhuanxie.transcribe(wav, out, "small", [], home=tmp_path, already_16k_wav=True)

    assert result["model"] == "small"
    assert seen_kwargs and seen_kwargs[0]["local_files_only"] is False
    assert out.is_file()


def test_剪辑与拆解命令行_默认允许直接下载_且兼容旧参数() -> None:
    from mmb import chaijie, jianji

    cmd, args = jianji.parse_args(["transcribe", "proj"])
    assert cmd == "transcribe" and args[2] is True
    cmd2, args2 = jianji.parse_args(["transcribe", "proj", "--允许下载"])
    assert cmd2 == "transcribe" and args2[2] is True

    cmd3, args3 = jianji.parse_args(["qa", "proj"])
    assert cmd3 == "qa" and args3[2] is True
    cmd4, args4 = jianji.parse_args(["qa-audio", "proj", "--允许下载"])
    assert cmd4 == "qa-audio" and args4[2] is True

    parsed = chaijie.parse_args(["--transcribe", "proj"])
    assert parsed.allow_download is True
    parsed_compat = chaijie.parse_args(["--transcribe", "proj", "--允许下载"])
    assert parsed_compat.allow_download is True


def test_没装_faster_whisper_的引导说怎么装() -> None:
    advice = zhuanxie.install_advice()

    assert "pip install faster-whisper" in advice and "py" in advice  # Windows 的说法也有


def test_转写结果里的全部词_按时间排好() -> None:
    transcript = {
        "segments": [
            {"start": 2.0, "end": 3.0, "text": "明天", "words": [{"word": "明天", "start": 2.0, "end": 3.0, "probability": 0.9}]},
            {"start": 0.0, "end": 1.0, "text": "今天", "words": [{"word": "今天", "start": 0.0, "end": 1.0, "probability": 0.8}]},
        ]
    }

    assert zhuanxie.words_of(transcript) == [(0.0, 1.0, "今天"), (2.0, 3.0, "明天")]


def test_转写结果里没有词_是空列表() -> None:
    assert zhuanxie.words_of({"segments": [{"start": 0.0, "end": 1.0, "text": ""}]}) == []
    assert zhuanxie.words_of({}) == []
