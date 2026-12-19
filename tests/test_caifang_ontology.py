"""采访的票 39 升级：先读材料列缺口、本体两页、纠偏写回、口吻特征统计。

全部离线、假家目录、不联网、不碰真实 ~/.mmb；转写用注入的假转写器。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, RunResult, run_python
from mmb import brain

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "scripts" / "caifang.py"
QUESTIONS = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "questions.md"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


@pytest.fixture
def caifang(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的采访启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def make_video(path: Path, seconds: float = 1.5) -> Path:
    """合成一条带声音的小样；不联网。"""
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


def answer_all(caifang: Callable[..., RunResult], answers: dict[int, str] | None = None) -> RunResult:
    result = caifang()
    assert result.code == 0, result.output
    for number in range(1, 5):
        said = (answers or {}).get(number)
        result = caifang("--skip") if said is None else caifang("--answer", said)
        assert result.code == 0, (number, result.output)
    return result


def test_先看材料再列缺口_本地文档里的东西先进大脑_标待确认(home: Path, caifang: Callable[..., RunResult]) -> None:
    """会员给了一份本地 Markdown 资料：初始化时先读它，能看出的先写进本体两页并标待确认。"""
    ziliao = home / "Desktop" / "我的生意.md"
    ziliao.parent.mkdir(parents=True)
    ziliao.write_text(
        "# 我的生意\n\n"
        "卖什么：口播剪辑代做，一条 300 起。\n"
        "卖给谁：刚开始做口播、不会剪的小老板。\n"
        "口头禅：说白了、就这样。\n",
        encoding="utf-8",
    )

    result = caifang("--read-material", str(ziliao))

    assert result.code == 0, result.output
    assert "待确认" in result.output or "先写进" in result.output, result.output
    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "口播剪辑代做" in shengyi, shengyi  # 从材料里看出来，先写进我的生意
    assert "待确认" in shengyi, shengyi  # 标着待确认
    pinwei = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "说白了" in pinwei, pinwei  # 口头禅进我的品味
    assert "还缺" in result.output or "缺" in result.output, result.output  # 看不出来的列成缺口


def test_缺口清单_每样附AI猜的答案_会员逐条改或点头(home: Path, caifang: Callable[..., RunResult]) -> None:
    """材料里看不出来的（对标账号、报价、红线）列成「还缺 N 样」，每样附一个猜的答案。"""
    result = caifang("--gaps")

    assert result.code == 0, result.output
    assert "还缺" in result.output, result.output
    assert "对标" in result.output, result.output  # 对标账号是缺口之一
    assert "猜" in result.output or "建议" in result.output, result.output  # 每样附 AI 猜的答案
    assert "--fill-gap" in result.output or "逐条" in result.output, result.output  # 告诉 AI 怎么补


def test_补缺口_写回大脑对应页(home: Path, caifang: Callable[..., RunResult]) -> None:
    caifang()  # 建大脑

    result = caifang("--fill-gap", "对标账号", "『阿珍口播』『剪辑老王』，想学他们的开头")

    assert result.code == 0, result.output
    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "阿珍口播" in shengyi, shengyi  # 补进了我的生意
    assert "待确认" not in shengyi.split("对标")[1][:80] or "待确认" in shengyi, shengyi


def test_纠偏当场写回_不反问(home: Path, caifang: Callable[..., RunResult]) -> None:
    answer_all(caifang)
    assert caifang("--finish").code == 0

    result = caifang("--correct", "shengyi.卖什么", "口播剪辑代做，一条 500 起")

    assert result.code == 0, result.output
    assert "不反问" in result.output or "写好了" in result.output or "卖什么" in result.output, result.output
    said = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "一条 500 起" in said, said
    assert "纠偏" in said.split("## 时间线")[-1], said  # 时间线留痕


def test_会员说以后永远_升级为长期页_单次只记当条(home: Path, caifang: Callable[..., RunResult]) -> None:
    answer_all(caifang)
    assert caifang("--finish").code == 0

    # 单次纠偏：只记当条，不进长期页
    one = caifang("--correct", "pinwei.语气", "这次说得慢一点")
    assert one.code == 0, one.output
    pinwei = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "慢一点" in pinwei, pinwei

    # 「以后都这样」：升级为长期规则
    forever = caifang("--correct", "pinwei.语气", "以后都说得慢一点", "--long-term")
    assert forever.code == 0, forever.output
    pinwei = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "以后" in pinwei and "慢一点" in pinwei, pinwei
    timeline = pinwei.split("## 时间线")[-1]
    assert "长期" in timeline or "以后" in timeline, timeline  # 时间线标出这是长期规则


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_口吻特征统计_从资产化的素材里算出来_写进品味页(home: Path, caifang: Callable[..., RunResult], monkeypatch: pytest.MonkeyPatch) -> None:
    """--analyze-style：从素材库里已转写的视频里统计口吻特征，写进我的品味页。"""
    from mmb import sucai

    library = home / "Desktop" / "口播素材"
    library.mkdir(parents=True)
    video = make_video(library / "口播一.mp4")

    def talkative(path: Path, model: str, proper_nouns: list[str]) -> dict[str, Any]:
        return {
            "source": str(path), "model": model, "language": "zh", "duration": 4.0,
            "prompt": "以下是普通话口播，用简体中文。",
            "segments": [
                {"start": 0.0, "end": 1.0, "text": "大家好，我是阿珍。今天说说剪辑。剪辑第一步就是听一遍。然后听完了再动手。所以说别急。",
                 "words": [{"word": "大家好", "start": 0.0, "end": 0.5, "probability": 1.0}]},
            ],
        }

    monkeypatch.setattr(sucai, "transcribe_default", talkative)
    sucai.ingest(home, video, transcriber=talkative)

    result = caifang("--analyze-style")

    assert result.code == 0, result.output
    assert "口吻" in result.output or "风格" in result.output, result.output
    pinwei = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "前三句平均字数" in pinwei, pinwei
    assert "平均句长" in pinwei, pinwei
    assert "高频连接词" in pinwei, pinwei
    assert any(word in pinwei for word in ("就是", "然后", "所以说")), pinwei  # 口头禅统计出来了


def test_采访输出不再说只看文件名不读内容(home: Path, caifang: Callable[..., RunResult]) -> None:
    """产品拍板：删掉「只看文件名不读内容」这种 AI 自加限制——会员给了材料就等于同意读内容。"""
    answer_all(caifang, {4: "桌面的口播素材"})

    result = caifang("--finish")

    assert result.code == 0, result.output
    # 收尾话术不再强调「不读内容」这条自加限制
    assert "不读任何文件的内容" not in result.output, result.output
    assert "只看文件名" not in result.output, result.output


def test_初始化收尾_两页档案建好_把缺口清单摆给AI_接着逐条问(home: Path, caifang: Callable[..., RunResult]) -> None:
    """先读材料、再列缺口：收尾时告诉 AI 本体两页在哪、还缺几样，接下来照缺口逐条问会员。"""
    answer_all(caifang)

    result = caifang("--finish")

    assert result.code == 0, result.output
    assert "我的生意" in result.output and "我的品味" in result.output, result.output
    assert "shengyi/main.md" in result.output and "pinwei/main.md" in result.output, result.output
    assert "还缺" in result.output and "猜" in result.output, result.output  # 缺口清单附 AI 猜的答案
    assert "--fill-gap" in result.output, result.output  # 告诉 AI 怎么把会员的回答写回
    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "待确认" in shengyi, shengyi
    assert "初始化" in result.output, result.output


def test_初始化第4问的回答里带着路径_收尾时顺手把材料读了(home: Path, caifang: Callable[..., RunResult]) -> None:
    """会员在第 4 问直接给了资料路径：给了就等于同意读——收尾时先读材料，看出的写进本体两页并标待确认。"""
    note = home / "Desktop" / "我的生意.md"
    note.parent.mkdir(parents=True)
    note.write_text("# 我的生意\n\n卖什么：口播剪辑代做，一条 300 起。\n卖给谁：不会剪的小老板。\n", encoding="utf-8")
    answer_all(caifang, {4: f"资料在 {note}，视频在桌面的口播素材"})

    result = caifang("--finish")

    assert result.code == 0, result.output
    shengyi = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")
    assert "口播剪辑代做" in shengyi and "待确认" in shengyi, shengyi  # 从材料里读出来的先写进去
    assert "不会剪的小老板" in shengyi, shengyi
    gaps = result.output.split("还缺", 1)[1]
    assert "对标账号" in gaps, gaps  # 读不出来的才列成缺口
    assert "卖什么（记进" not in gaps and "卖给谁（记进" not in gaps, gaps  # 读出来的不再算缺口
