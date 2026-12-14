#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）的一键自测：从一份示例分镜稿走到成片，证明这条流水线真能出片。

做的事：
  1. 在 --out 目录里合成示例素材（配音、真人小窗、垫乐、音效——本机用 FFmpeg 现做，不联网）
  2. 写一份示例分镜稿 board.json：8 种版式各一场，讲「复制即安装」
  3. 分镜稿校验 → 组装工程 → 渲染前检查
  4. 加 --render：OpenFilm 看帧 → 渲染（--loudness=-14）→ 终检（规格、响度、黑帧、逐帧巡检）

不带 --render 只走到第 3 步（回归测试用）。渲染这一步要 Node.js、FFmpeg 和 OpenFilm；
测试用的工程预置了 opened 标记，命令不会去把 Studio 切到这条片上。
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import board_check  # noqa: E402
import final_check  # noqa: E402
import kit  # noqa: E402
from build_film import build_film as assemble  # noqa: E402

TOTAL = 31.0

# 示例分镜：8 种版式各一场。拍的时间是影片的秒，落在各场之内。
SCENES: list[dict[str, Any]] = [
    {"id": "s1", "layout": "title", "start": 0.0, "end": 2.8, "title": "三步装好 Make Money Buddy", "subtitle": "复制一段话就够了"},
    {
        "id": "s2",
        "layout": "steps",
        "start": 2.8,
        "end": 7.6,
        "title": "怎么装",
        "items": [
            {"at": 3.2, "icon": "script", "heading": "复制那段话", "body": "官网首页，点一下就复制"},
            {"at": 4.6, "icon": "chat", "heading": "粘进 Claude Code", "body": "当作一句话发出去"},
            {"at": 6.0, "icon": "rocket", "heading": "整套自己装好", "body": "技能、目录、工作流一次到位"},
        ],
    },
    {
        "id": "s3",
        "layout": "points",
        "start": 7.6,
        "end": 13.0,
        "title": "装完能做什么",
        "items": [
            {"at": 8.0, "icon": "video", "heading": "做短视频", "body": "选题、脚本、分镜到成片"},
            {"at": 9.3, "icon": "scissors", "heading": "拆解爆款", "body": "结构、镜头、文案一次拆清"},
            {"at": 10.6, "icon": "edit", "heading": "写文案", "body": "按你的账号口吻直接出稿"},
            {"at": 11.9, "icon": "lightbulb", "heading": "找灵感", "body": "模板库和提示词库随手调用"},
        ],
    },
    {"id": "s4", "layout": "stat", "start": 13.0, "end": 16.2, "title": "从复制到开工", "items": [{"at": 13.4, "value": "3 步", "label": "不用挑版本，不用配环境", "body": "哪一步出了问题，再贴一次就能修"}]},
    {
        "id": "s5",
        "layout": "compare",
        "start": 16.2,
        "end": 20.2,
        "title": "和以前比",
        "items": [
            {"at": 16.6, "tone": "bad", "icon": "download", "heading": "以前", "body": "下载安装包、挑版本、配环境"},
            {"at": 18.4, "tone": "good", "icon": "check", "heading": "现在", "body": "复制一段话，剩下的它自己来"},
        ],
    },
    {
        "id": "s6",
        "layout": "bars",
        "start": 20.2,
        "end": 24.4,
        "title": "一条片子的时间花在哪",
        "items": [
            {"at": 20.6, "icon": "lightbulb", "heading": "想内容", "value": "40%"},
            {"at": 21.8, "icon": "video", "heading": "做画面", "value": "45%"},
            {"at": 23.0, "icon": "check", "heading": "检查交付", "value": "15%"},
        ],
    },
    {"id": "s7", "layout": "quote", "start": 24.4, "end": 27.8, "items": [{"at": 24.8, "heading": "核心只有一句：复制即安装。", "body": "Make Money Buddy"}]},
    {"id": "s8", "layout": "outro", "start": 27.8, "end": 31.0, "title": "想做什么，直接说。", "items": [{"at": 28.3, "icon": "link", "heading": "去 makemoneybuddy.com 复制那段话", "body": "粘进 Claude Code，就开始了。"}]},
]

CAPTIONS: list[dict[str, Any]] = [
    {"start": 0.3, "end": 2.6, "text": "三步装好 Make Money Buddy"},
    {"start": 3.0, "end": 4.4, "text": "第一步，复制那段话"},
    {"start": 4.6, "end": 5.8, "text": "第二步，粘进 Claude Code"},
    {"start": 6.0, "end": 7.4, "text": "第三步，整套自己装好"},
    {"start": 7.8, "end": 9.2, "text": "装完直接说你想做什么"},
    {"start": 9.3, "end": 10.5, "text": "短视频、拆解、文案、灵感"},
    {"start": 10.6, "end": 12.8, "text": "一句话就能开工"},
    {"start": 13.2, "end": 16.0, "text": "从复制到开工，只要三步"},
    {"start": 16.4, "end": 18.2, "text": "以前要下载、挑版本、配环境"},
    {"start": 18.4, "end": 20.0, "text": "现在复制一段话就够了"},
    {"start": 20.4, "end": 22.0, "text": "做片子，时间花在三处"},
    {"start": 22.2, "end": 24.2, "text": "想内容、做画面、检查交付"},
    {"start": 24.6, "end": 27.6, "text": "核心只有一句：复制即安装"},
    {"start": 28.2, "end": 30.8, "text": "去官网复制那段话，就开始了"},
]

LOOK_TIMES = ("0.3", "3.4", "8.4", "13.9", "18.9", "21.4", "26.0", "29.0")


def ffmpeg(*args: str, timeout: float = 120.0) -> bool:
    tool = shutil.which("ffmpeg")
    if tool is None:
        return False
    try:
        done = subprocess.run([tool, "-y", "-loglevel", "error", *args], capture_output=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def silent_wav(path: Path, seconds: float) -> None:
    with wave.open(str(path), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(16000)
        audio.writeframes(b"\x00\x00" * int(seconds * 16000))


def make_media(raw: Path) -> dict[str, Any]:
    """合成示例素材：有 FFmpeg 就做出听得见的节奏音与一段真人小窗视频；没有就用静音 wav 顶上。"""
    raw.mkdir(parents=True, exist_ok=True)
    made: dict[str, Any] = {"ffmpeg": True}
    voice = raw / "vo.wav"
    # 像「一句一停」的口播：每 0.4 秒响 0.22 秒、音高逐句上移，每 4.5 秒歇 0.7 秒
    tone_ok = ffmpeg(
        "-f", "lavfi",
        "-i", "aevalsrc=0.3*sin(2*PI*(170+45*floor(mod(t*3\\,6)))*t)*lt(mod(t\\,0.4)\\,0.22)*lt(mod(t\\,4.5)\\,3.8):s=48000:d=31.2",
        "-ac", "1", "-c:a", "pcm_s16le", str(voice),
    )
    if not tone_ok:
        made["ffmpeg"] = False
        silent_wav(voice, TOTAL + 0.2)
    made["voice"] = voice

    presenter = raw / "koubo.mp4"
    if made["ffmpeg"] and ffmpeg("-f", "lavfi", "-i", "gradients=s=96x54:r=30:d=3:c0=0x3B5B7A:c1=0xD98A5B", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(presenter)):
        made["pip"] = presenter
    music = raw / "bgm.wav"
    if made["ffmpeg"] and ffmpeg("-f", "lavfi", "-i", "sine=frequency=110:sample_rate=48000:duration=6", "-af", "volume=-22dB", "-ac", "2", "-c:a", "pcm_s16le", str(music)):
        made["bgm"] = music
    ding = raw / "ding.wav"
    if made["ffmpeg"] and ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=0.18", "-af", "volume=-10dB", "-c:a", "pcm_s16le", str(ding)):
        made["ding"] = ding
    return made


def sample_board(media: dict[str, Any], style: str, frame: tuple[int, int]) -> dict[str, Any]:
    board: dict[str, Any] = {
        "meta": {"title": "复制即安装 · 示例片", "style": style, "width": frame[0], "height": frame[1], "fps": 30, "brand": "Make Money Buddy"},
        "voice": [{"id": "vo", "src": str(media["voice"]), "at": 0.0}],
        "scenes": SCENES,
        "captions": CAPTIONS,
    }
    if media.get("pip"):
        board["pip"] = {"src": str(media["pip"]), "pos": "rt"}
        for scene, pos in zip(board["scenes"], ("rt", "rb", "rb", "rb", "rb", "lb", "big", "big")):
            scene["pip_pos"] = pos
    if media.get("bgm"):
        board["bgm"] = {"src": str(media["bgm"]), "volume": 0.16}
    if media.get("ding"):
        board["sfx"] = [{"src": str(media["ding"]), "at": at, "volume": 0.5} for at in (3.2, 4.6, 6.0, 13.4, 28.3)]
    return board


def openfilm(project: Path, *args: str, timeout: float = 3600.0) -> subprocess.CompletedProcess[str] | None:
    """在工程目录里跑一条 openfilm 命令（预置 opened 标记：不去动会员正开着的 Studio）。"""
    npx = shutil.which("npx")
    if npx is None:
        return None
    (project / ".openfilm").mkdir(exist_ok=True)
    (project / ".openfilm" / "opened").touch()
    return subprocess.run([npx, "-y", "openfilm@latest", *args], cwd=project, capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=timeout)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：一键自测（示例分镜稿 → 工程 → 渲染 → 终检）")
    ap.add_argument("--out", required=True, help="自测目录（素材、分镜稿、工程都写在这里）")
    ap.add_argument("--style", default="paper", help=f"示例片用的风格（默认 paper；可选 {', '.join(kit.STYLES)}）")
    ap.add_argument("--frame", default="1080x1920", help="示例片的画幅（默认 1080x1920）")
    ap.add_argument("--render", action=argparse.BooleanOptionalAction, default=False, help="真的看帧、渲染并终检（要 Node.js、FFmpeg 与 OpenFilm）；--no-render 只走到组装")
    ap.add_argument("--workers", type=int, default=1, help="渲染时同时开几个浏览器（默认 1，不抢别的任务的机器）")
    args = ap.parse_args(argv)
    if args.style not in kit.STYLES:
        print(f"--style「{args.style}」不在随包 5 套里（可选：{', '.join(kit.STYLES)}）。", file=sys.stderr)
        return 2
    try:
        frame = (int(args.frame.split("x")[0]), int(args.frame.split("x")[1]))
    except (IndexError, ValueError):
        frame = (1080, 1920)
    if frame not in kit.FRAME_SIZES:
        print(f"--frame「{args.frame}」不在支持的画幅里（{' / '.join(kit.frame_label(w, h) for w, h in kit.FRAME_SIZES)}）。", file=sys.stderr)
        return 2

    out = Path(args.out).expanduser().resolve()
    print("=== 动画·OpenFilm 版 一键自测 ===")
    media = make_media(out / "raw")
    print(f"  1. 示例素材：配音 {'节奏音' if media['ffmpeg'] else '静音占位（本机没有 FFmpeg）'}" + ("、真人小窗" if media.get("pip") else "") + ("、垫乐与音效" if media.get("bgm") else ""))

    board_path = out / "board.json"
    board_path.write_text(json.dumps(sample_board(media, args.style, frame), ensure_ascii=False, indent=2), encoding="utf-8")
    must, suggest, _ = board_check.check_board(json.loads(board_path.read_text(encoding="utf-8")), board_path.parent)
    if must:
        print("  2. 分镜稿校验：没过——示例分镜稿自己就不合规，这是 bug：", file=sys.stderr)
        for item in must:
            print(f"     - {item}", file=sys.stderr)
        return 1
    print(f"  2. 分镜稿校验：通过（必须改 0 条，建议改 {len(suggest)} 条）")

    project = out / "project"
    code = assemble(board_path, project)
    if code != 0:
        return code
    print("  3. 组装工程与渲染前检查：通过")

    if not args.render:
        print("结论：组装链路通过（没带 --render，没有看帧和渲染）。")
        return 0

    print(f"  4. 看帧：film look {' '.join(LOOK_TIMES)}")
    looked = openfilm(project, "film", "look", *LOOK_TIMES, timeout=900.0)
    if looked is None:
        print("     找不到 npx：请先安装 Node.js。", file=sys.stderr)
        return 1
    for line in (looked.stderr or looked.stdout).splitlines()[-6:]:
        print(f"     {line.strip()}")
    if looked.returncode != 0:
        print("     看帧没成功：", file=sys.stderr)
        return 1

    print(f"  5. 渲染：film render --workers {args.workers} --loudness=-14")
    started = time.time()
    rendered = openfilm(project, "film", "render", "--workers", str(args.workers), "--loudness=-14", timeout=7200.0)
    if rendered is None or rendered.returncode != 0:
        tail = "" if rendered is None else (rendered.stderr or rendered.stdout)[-600:]
        print(f"     渲染没成功：{tail}", file=sys.stderr)
        return 1
    print(f"     用时 {time.time() - started:.0f} 秒")

    print("  6. 终检（规格、响度、黑帧、逐帧巡检）")
    code, lines = final_check.project_report(project, None, 30.0, look=True)
    for line in lines:
        print(f"     {line}" if line else "")
    print("结论：" + ("通过——这条流水线真能出片。" if code == 0 else "没过，见上面的终检报告。"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
