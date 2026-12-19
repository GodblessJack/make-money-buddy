"""配音（SeedAudio 1.5）：写死的调用法、参考音、分段标注、断点续跑、响度与交付物。

全部离线：接口用假的 opener 冒充，ffmpeg 用假的 runner 冒充；真 ffmpeg 的那一条本机有才跑。
启动脚本顺手查更新的那一步在假家目录里先记成「今天查过了」，不会去问 GitHub。
"""

from __future__ import annotations

import base64
import email.message
import io
import json
import shutil
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, cast

import pytest
from helpers import REPO_ROOT, RunResult, run_python
from copy_guard import assert_copy_clean, visible_text

from mmb import deliverable, peiyin

SKILL_DIR = REPO_ROOT / "skills" / "zhizuo" / "mmb-peiyin"
SCRIPT = SKILL_DIR / "scripts" / "peiyin.py"


# ---- 假的外部世界 ----


class FakeReply:
    """一次假的接口回应：只要 read()。"""

    def __init__(self, body: bytes) -> None:
        self.body = body

    def read(self) -> bytes:
        return self.body


def reply_json(payload: dict[str, Any]) -> FakeReply:
    return FakeReply(json.dumps(payload).encode("utf-8"))


def audio_opener(calls: list[object]) -> Callable[..., FakeReply]:
    """假 opener：请求回一个产物地址，下载那一跳回一段够大的假 WAV。"""

    def opener(target: object, timeout: float = 300) -> FakeReply:
        del timeout
        calls.append(target)
        if isinstance(target, urllib.request.Request):
            return reply_json(
                {
                    "content": {"audios": [{"url": "https://example.invalid/audio.wav"}]},
                    "usage": {"final_duration_ms": 12345},
                }
            )
        return FakeReply(b"RIFF" + b"0" * 6000)

    return opener


def fake_run(argv: Sequence[str]) -> tuple[int, str, str]:
    """假 ffprobe：量出 12.5 秒。"""
    if list(argv)[0] == "ffprobe":
        return 0, "12.5\n", ""
    return 0, "", ""


def fake_run_writes(argv: Sequence[str]) -> tuple[int, str, str]:
    """假 ffmpeg：拼接时把目标文件写出来，ffprobe 仍回 12.5 秒。"""
    args = list(argv)
    if args[0] == "ffprobe":
        return 0, "12.5\n", ""
    Path(args[-1]).write_bytes(b"RIFF" + b"1" * 6000)
    return 0, "", ""


def block(number: int, text: str, seconds: float = 12.0) -> peiyin.Block:
    return peiyin.Block(
        number=number,
        text=text,
        seconds=seconds,
        emotion="自然陈述",
        stress="关键词稍重",
        pause="逗号处短停",
        breath="句间自然换气",
    )


def prepared(home: Path, title: str = "测试配音") -> Path:
    """造一个已经确认过分段稿的工作目录：两段、参考音在。"""
    workdir = peiyin.work_path(home, title)
    workdir.mkdir(parents=True)
    (workdir / "reference.wav").write_bytes(b"RIFF" + b"ref" * 100)
    blocks = [block(1, "第一段要念的话。"), block(2, "第二段要念的话。")]
    peiyin.write_blocks(home, title, "reference.wav", 15.0, blocks)
    data = peiyin.read_blocks(workdir)
    data["状态"] = peiyin.STATE_CONFIRMED
    peiyin.save_blocks(workdir, data)
    return workdir


# ---- key ----


def test_key_先看环境变量_再看本机文件(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "环境里的 key")
    peiyin.save_key(home, "文件里的 key")

    assert peiyin.read_key(home) == "环境里的 key"


def test_key_从文件读_存成写好的形状(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)

    path = peiyin.save_key(home, "abc123")

    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"ark_api_key": "abc123"}
    assert peiyin.read_key(home) == "abc123"


def test_没有key时_中文说清去哪拿_存哪(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)

    assert peiyin.read_key(home) is None
    said = peiyin.missing_key_message(home)

    assert "ARK API key" in said
    assert "~/.mmb/peiyin.json" in said
    assert "console.volcengine.com/ark" in said


def test_key文件坏了_说清是哪个文件(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    peiyin.key_path(home).parent.mkdir(parents=True)
    peiyin.key_path(home).write_text("不是 JSON", encoding="utf-8")

    with pytest.raises(peiyin.PeiyinError, match="key 文件"):
        peiyin.read_key(home)


# ---- 调用法写死 ----


def test_请求体是交接文档实测的成功形状() -> None:
    prompt = peiyin.build_prompt(block(1, "第一句话。第二句话。"), 2)
    payload = peiyin.request_payload(prompt, b"RIFFreference")

    assert payload["model"] == "doubao-seed-audio-1-5-261128"
    assert payload["output_format"] == "wav"
    assert payload["audio_config"] == {"sample_rate": 44100}
    assert payload["watermark"] is False

    content = cast(list[dict[str, object]], payload["content"])
    text = cast(str, content[0]["text"])
    assert text.startswith("用该音色朗读,语速稍快、保持情绪饱满:")
    for section in ("[整体要求]", "[Speakers]", "[Timeline]", "[输出要求]"):
        assert section in text
    assert "不要播音腔" in text
    assert "48kHz 双声道" in text
    assert "-16 至 -14 LUFS" in text
    assert "-1 dBTP" in text
    assert "第一句话。" in text and "第二句话。" in text

    reference = cast(dict[str, object], content[1]["audio_url"])
    data_uri = cast(str, reference["url"])
    assert data_uri.startswith("data:audio/wav;base64,")
    assert base64.b64decode(data_uri.split(",", 1)[1]) == b"RIFFreference"


def test_接口地址写死() -> None:
    assert peiyin.ENDPOINT == "https://ark.cn-beijing.volces.com/api/v3/contents/generations"


def test_四段式prompt带时间码与情绪标注() -> None:
    prompt = peiyin.build_prompt(block(1, "第一句话。第二句话。", 10.0), 1)

    timeline = prompt.split("[Timeline]", 1)[1].split("[输出要求]", 1)[0]
    assert "00:00" in timeline
    assert "“第一句话。”" in timeline
    assert "自然陈述" in timeline and "关键词稍重" in timeline and "逗号处短停" in timeline


# ---- 参考音 ----


def test_参考音_长素材默认取中段15秒() -> None:
    assert peiyin.pick_reference(60.0) == (22.5, 15.0)


def test_参考音_短的10秒素材整段用() -> None:
    assert peiyin.pick_reference(10.0) == (0.0, 10.0)


def test_参考音_手动指起点与时长() -> None:
    assert peiyin.pick_reference(60.0, 5.0, 20.0) == (5.0, 20.0)


def test_参考音_素材太短就拒绝_说清要10秒() -> None:
    with pytest.raises(peiyin.PeiyinError, match="10 秒"):
        peiyin.pick_reference(8.0)


def test_参考音_超出素材长度时收到剩下的部分() -> None:
    assert peiyin.pick_reference(20.0, 10.0, 40.0) == (10.0, 10.0)


def test_参考音命令_高低通_EQ_响度_单声道(tmp_path: Path) -> None:
    argv = peiyin.reference_command(Path("原声.mp4"), tmp_path / "reference.wav", 3.0, 15.0)

    joined = " ".join(argv)
    assert "-ss 3.000" in joined and "-t 15.000" in joined
    assert "highpass=f=80" in joined and "lowpass=f=10000" in joined
    assert "equalizer=" in joined
    assert "loudnorm=I=-16" in joined
    assert "-ac 1" in joined and "-ar 44100" in joined
    assert argv[-1].endswith("reference.wav")


# ---- 分段与标注 ----


def test_短稿不分段() -> None:
    text = "这句话只有二十来个字，不到一分钟。"
    assert peiyin.split_blocks(text) == [text]


def test_长稿按句边界拆成30到60秒的段() -> None:
    sentence = "这是第一句话，用来测试分段。"
    text = sentence * 30  # 约 80 秒
    blocks = peiyin.split_blocks(text)

    assert "".join(blocks) == text
    assert len(blocks) >= 2
    for part in blocks:
        seconds = peiyin.seconds_of(peiyin.spoken_length(part))
        assert seconds <= peiyin.SEG_MAX + 0.01


def test_超长单句也会被切开() -> None:
    text = "啊" * 400 + "。"
    blocks = peiyin.split_blocks(text)

    assert len(blocks) >= 2
    assert "".join(blocks) == text
    for part in blocks:
        assert peiyin.seconds_of(peiyin.spoken_length(part)) <= peiyin.SEG_MAX + 0.01


def test_分段稿摆出来有情绪重音停顿换气与时长() -> None:
    blocks = peiyin.plan_blocks("第一句话。第二句话。")
    said = peiyin.render_plan("测试", blocks)

    assert blocks[0].id == "B01"
    for word in ("情绪：", "重音：", "停顿：", "换气：", "约 "):
        assert word in said
    assert "“第一句话。第二句话。”" in said


# ---- 同步调用与重试 ----


def test_同步调用_下载产物地址_原子写入(tmp_path: Path) -> None:
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFFref")
    out = tmp_path / "b01.wav"
    calls: list[object] = []

    duration = peiyin.synthesize(
        "四段式 prompt",
        reference,
        out,
        "key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run,
    )

    assert duration == 12.345
    assert out.read_bytes().startswith(b"RIFF")
    request = cast(urllib.request.Request, calls[0])
    body = json.loads(cast(bytes, request.data))
    assert body["model"] == peiyin.MODEL
    assert body["content"][0]["text"].startswith(peiyin.SPEED_PREFIX)


def test_接口直接回base64也认(tmp_path: Path) -> None:
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFFref")
    out = tmp_path / "b01.wav"
    encoded = base64.b64encode(b"RIFF" + b"2" * 6000).decode("ascii")

    def opener(target: object, timeout: float = 300) -> FakeReply:
        del target, timeout
        return reply_json({"content": {"audios": [{"b64_json": encoded}]}, "usage": {"final_duration_ms": 5000}})

    duration = peiyin.synthesize("prompt", reference, out, "key", opener=opener, sleep=lambda seconds: None, run=fake_run)

    assert duration == 5.0
    assert out.read_bytes().startswith(b"RIFF")


def test_429限流会退避重试(tmp_path: Path) -> None:
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFFref")
    out = tmp_path / "b01.wav"
    calls: list[object] = []
    waits: list[float] = []
    tries = {"n": 0}

    def opener(target: object, timeout: float = 300) -> FakeReply:
        del timeout
        tries["n"] += 1
        if tries["n"] == 1:
            raise urllib.error.HTTPError(peiyin.ENDPOINT, 429, "rate", email.message.Message(), io.BytesIO(b"slow down"))
        calls.append(target)
        if isinstance(target, urllib.request.Request):
            return reply_json({"content": {"audios": [{"url": "https://example.invalid/a.wav"}]}, "usage": {"final_duration_ms": 7000}})
        return FakeReply(b"RIFF" + b"3" * 6000)

    duration = peiyin.synthesize("prompt", reference, out, "key", opener=opener, sleep=waits.append, run=fake_run)

    assert duration == 7.0
    assert waits == [5.0]
    assert out.is_file()


def test_401直接失败_不空转重试(tmp_path: Path) -> None:
    reference = tmp_path / "reference.wav"
    reference.write_bytes(b"RIFFref")
    out = tmp_path / "b01.wav"

    def opener(target: object, timeout: float = 300) -> FakeReply:
        del target, timeout
        raise urllib.error.HTTPError(peiyin.ENDPOINT, 401, "no", email.message.Message(), io.BytesIO(b"bad key"))

    with pytest.raises(peiyin.PeiyinError, match="HTTP 401"):
        peiyin.synthesize("prompt", reference, out, "key", opener=opener, sleep=lambda seconds: None, run=fake_run)


# ---- 响度与拼接 ----


def test_拼接命令_统一响度到目标区间(tmp_path: Path) -> None:
    argv = peiyin.concat_command(tmp_path / "concat.txt", tmp_path / "配音.wav")

    joined = " ".join(argv)
    assert "loudnorm=I=-15:TP=-1.0" in joined
    assert "-ar 48000" in joined and "-ac 2" in joined
    assert peiyin.TARGET_LUFS == -15.0 and peiyin.TARGET_TP == -1.0
    assert peiyin.LUFS_RANGE == (-16.0, -14.0)


def test_concat清单一行一个文件(tmp_path: Path) -> None:
    listing = peiyin.concat_list([tmp_path / "a.wav", tmp_path / "b.wav"], tmp_path / "concat.txt")

    assert listing.read_text(encoding="utf-8") == f"file '{(tmp_path / 'a.wav').as_posix()}'\nfile '{(tmp_path / 'b.wav').as_posix()}'\n"


# ---- 转写核对 ----


def test_转写核对按口播字的重合算() -> None:
    assert peiyin.coverage("你好世界", "你好世界") == 1.0
    assert peiyin.coverage("你好世界", "你好") == 0.5
    assert peiyin.coverage("你好世界", "完全不相关") == 0.0


# ---- 生成整趟 ----


def test_没确认的分段稿不许生成(home: Path) -> None:
    workdir = peiyin.work_path(home, "没确认")
    workdir.mkdir(parents=True)
    (workdir / "reference.wav").write_bytes(b"RIFFref")
    peiyin.write_blocks(home, "没确认", "reference.wav", 15.0, [block(1, "一句话。")])

    with pytest.raises(peiyin.PeiyinError, match="还没给会员看过"):
        peiyin.generate(home, workdir, key="key", opener=audio_opener([]), run=fake_run, verify=False)


def test_生成两段_拼接并放进工作台(home: Path) -> None:
    workdir = prepared(home)
    calls: list[object] = []

    said = peiyin.generate(
        home,
        workdir,
        key="key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run_writes,
        verify=False,
    )

    assert "整轨拼好了" in said and "工作台" in said
    data = peiyin.read_blocks(workdir)
    assert data["状态"] == peiyin.STATE_CONFIRMED
    assert all(item["状态"] == peiyin.BLOCK_DONE for item in data["分段"])
    assert len(calls) == 4  # 每段一次请求 + 一次下载

    placed = deliverable.place(home, peiyin.SKILL, "001-v1")
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "配音"
    assert manifest["skill"] == "mmb-peiyin"
    assert manifest["编号"] == "001" and manifest["版本"] == 1
    audio_name = manifest["音频文件"]
    assert (placed / audio_name).is_file()
    page = (placed / manifest["入口文件"]).read_text(encoding="utf-8")
    assert "<audio" in page and audio_name in page
    assert deliverable.self_contained(page, [audio_name]) == []


def test_重跑只补缺的段(home: Path) -> None:
    workdir = prepared(home)
    blocks = workdir / "segments"
    blocks.mkdir()
    (blocks / "b01.wav").write_bytes(b"RIFF" + b"old" * 2000)
    data = peiyin.read_blocks(workdir)
    data["分段"][0]["状态"] = peiyin.BLOCK_DONE
    peiyin.save_blocks(workdir, data)
    calls: list[object] = []

    peiyin.generate(
        home,
        workdir,
        key="key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run_writes,
        verify=False,
    )

    assert len(calls) == 2  # 只生成了第二段
    assert (blocks / "b01.wav").read_bytes().startswith(b"RIFF" + b"old")


def test_only只重做指定段(home: Path) -> None:
    workdir = prepared(home)
    calls: list[object] = []
    peiyin.generate(
        home,
        workdir,
        key="key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run_writes,
        verify=False,
    )
    calls.clear()

    peiyin.generate(
        home,
        workdir,
        only="B01",
        key="key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run_writes,
        verify=False,
    )

    assert len(calls) == 2  # 只有 B01 的请求与下载


def test_还有段没生成就说清楚(home: Path) -> None:
    workdir = prepared(home)
    calls: list[object] = []

    said = peiyin.generate(
        home,
        workdir,
        only="B01",
        key="key",
        opener=audio_opener(calls),
        sleep=lambda seconds: None,
        run=fake_run_writes,
        verify=False,
    )

    assert "B02" in said and "没生成" in said
    assert not deliverable.place(home, peiyin.SKILL, "001-v1").exists()


def test_同一标题重做_编号不变版本加一(home: Path, tmp_path: Path) -> None:
    audio = tmp_path / "配音.wav"
    audio.write_bytes(b"RIFF" + b"4" * 6000)
    data: dict[str, Any] = {"分段": [{"段号": "B01"}], "预计总时长": 12.0}

    first = peiyin.publish(home, "同一份", audio, data, run=fake_run)
    second = peiyin.publish(home, "同一份", audio, data, run=fake_run)

    assert first.name == "001-v1"
    assert second.name == "001-v2"
    manifest = json.loads((second / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["编号"] == "001" and manifest["版本"] == 2


# ---- 启动脚本（假家目录） ----


@pytest.fixture
def peiyin_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假家目录里运行真身仓库里的配音启动脚本；今天已查过更新，不会联网。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def test_启动脚本存key_不回显key(peiyin_cli: Callable[..., RunResult], home: Path) -> None:
    result = peiyin_cli("--save-key", "very-secret-key")

    assert result.code == 0, result.output
    assert "已经存进" in result.output
    assert "very-secret-key" not in result.output
    saved = json.loads(peiyin.key_path(home).read_text(encoding="utf-8"))
    assert saved == {"ark_api_key": "very-secret-key"}


def test_启动脚本没key时_要key并说清存哪(peiyin_cli: Callable[..., RunResult], tmp_path: Path) -> None:
    script = tmp_path / "稿子.txt"
    script.write_text("这是一段稿子。", encoding="utf-8")

    result = peiyin_cli("--plan", str(script), "--ref", str(tmp_path / "原声.mp4"))

    assert result.code == 1
    assert "ARK API key" in result.output
    assert "~/.mmb/peiyin.json" in result.output
    assert "Traceback" not in result.output


def test_启动脚本状态说清key配没配(peiyin_cli: Callable[..., RunResult]) -> None:
    missing = peiyin_cli("--status")
    assert missing.code == 0, missing.output
    assert "还没配置" in missing.output

    peiyin_cli("--save-key", "k")
    ready = peiyin_cli("--status")
    assert ready.code == 0, ready.output
    assert "已配置" in ready.output


# ---- 真 ffmpeg（本机有才跑） ----


@pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None, reason="这台机器没有 ffmpeg")
def test_参考音提取_真ffmpeg合成小样(tmp_path: Path) -> None:
    import subprocess

    source = tmp_path / "原声.wav"
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=12", "-ac", "1", str(source)],
        capture_output=True,
        check=True,
    )
    duration = peiyin.probe_duration(source)
    start, dur = peiyin.pick_reference(duration)
    out = tmp_path / "reference.wav"

    peiyin.extract_reference(source, out, start, dur)

    assert out.is_file()
    assert 3.0 <= peiyin.probe_duration(out) <= duration + 0.5


def test_配音页新视觉_共享设计系统自包含_可见文字通过文案守卫() -> None:
    data = {
        "分段": [
            {
                "段号": "B01",
                "实际秒数": 30.0,
                "情绪": "平稳",
                "重音": "AI",
                "停顿": "短",
                "换气": "自然",
                "文本": "进货账还在手工记？",
            }
        ],
        "实际总时长": 30.0,
    }
    html = peiyin.render_page("小店主用 AI 理账", "配音.wav", data, version=2, date_text="2026-12-15")

    assert 'class="dlv-bar"' in html and "data:font/woff2;base64," in html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in html
    for old in ("#1f2328", "#0a84ff", "-apple-system"):
        assert old not in html
    assert deliverable.self_contained(html, ["配音.wav"]) == []
    text = visible_text(html)
    assert "共 1 段" in text and "克隆本人音色" in text
    assert_copy_clean(text, "配音页")
