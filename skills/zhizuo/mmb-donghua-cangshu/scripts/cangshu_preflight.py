#!/usr/bin/env python3
"""动画·苍述版（mmb-donghua-cangshu）的启动、环境自检、大脑读取与工作日志脚本。

完全独立属于 mmb-donghua-cangshu，不与其他动画版本共享代码。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path, PureWindowsPath
from typing import Any

SKILL_LABEL = "动画·苍述版"
BROWSER_COMMANDS = ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "msedge", "microsoft-edge")
MAC_BROWSER_PATHS = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
)
# Windows 上 Edge 与 Chrome 一般不在 PATH 里，去这三处安装位置找（Chrome 先、Edge 后）。
WINDOWS_BROWSER_PARTS = (
    ("Google", "Chrome", "Application", "chrome.exe"),
    ("Microsoft", "Edge", "Application", "msedge.exe"),
)


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        return done.returncode, (done.stdout or done.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        return -1, str(err)


def browser_candidates(platform: str, environ: Mapping[str, str]) -> tuple[str, ...]:
    """这台机器上可能装着浏览器的位置，按顺序找。platform 是 "win32" 时再补 Windows 的三处安装位置。"""
    base: tuple[str, ...] = (*BROWSER_COMMANDS, *MAC_BROWSER_PATHS)
    if platform != "win32":
        return base
    roots = (environ.get("PROGRAMFILES"), environ.get("PROGRAMFILES(X86)"), environ.get("LOCALAPPDATA"))
    windows = tuple(str(PureWindowsPath(root, *parts)) for parts in WINDOWS_BROWSER_PARTS for root in roots if root)
    return (*base, *windows)


def find_chrome() -> str | None:
    for cand in browser_candidates(sys.platform, os.environ):
        if "/" in cand or "\\" in cand:
            if Path(cand).is_file():
                return cand
        else:
            hit = shutil.which(cand)
            if hit:
                return hit
    return None


def check_ffmpeg() -> dict[str, Any]:
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if not ff:
        return {
            "ok": False,
            "status": "缺失",
            "detail": "未找到 ffmpeg",
            "fix": "安装 FFmpeg（macOS: brew install ffmpeg；Ubuntu: sudo apt install ffmpeg；Windows: winget install Gyan.FFmpeg）。",
        }
    code, out = _run([ff, "-version"])
    first = out.splitlines()[0] if out else "已安装"
    if not fp:
        return {"ok": True, "status": "部分可用", "detail": f"{first}（缺少 ffprobe）", "fix": "建议安装带 ffprobe 的完整版 FFmpeg。"}
    return {"ok": code == 0, "status": "可用", "detail": first, "fix": ""}


def check_browser() -> dict[str, Any]:
    chrome = find_chrome()
    if chrome:
        code, out = _run([chrome, "--version"])
        ver = out.splitlines()[0] if code == 0 and out else chrome
        return {"ok": True, "status": "可用", "detail": f"无头浏览器可用（{ver}）", "path": chrome, "fix": ""}
    return {
        "ok": False,
        "status": "缺失",
        "detail": "未找到 Chrome / Chromium / Edge，无法渲染 3:4 高清叠层与图形卡",
        "path": "",
        "fix": "安装 Google Chrome 或 Microsoft Edge（Windows 默认自带 Edge），装完即可直接渲染。",
    }


def check_cjk_fonts() -> dict[str, Any]:
    fc = shutil.which("fc-list")
    if fc:
        code, out = _run([fc, ":lang=zh", "family"], timeout=5.0)
        fams = sorted({line.split(",")[0].strip() for line in out.splitlines() if line.strip()}) if code == 0 else []
        if fams:
            return {"ok": True, "status": "可用", "detail": f"找到 {len(fams)} 个中文字体（如 {'、'.join(fams[:4])}）", "fix": ""}
    if sys.platform in ("darwin", "win32"):
        return {"ok": True, "status": "可用", "detail": "系统自带中文字体（苹方/微软雅黑）", "fix": ""}
    return {
        "ok": False,
        "status": "未检出",
        "detail": "未检出中文字体，3:4 图形卡和字幕可能缺字",
        "fix": "安装 Noto Sans CJK（Ubuntu: sudo apt install fonts-noto-cjk）。",
    }


def read_brain_summary(repo: Path, home: Path) -> dict[str, Any]:
    sys.path.insert(0, str(repo))
    from mmb import brain

    broot = brain.folder(home)
    account_path = broot / brain.ACCOUNT_PAGE
    user_path = broot / "USER.md"
    scripts_dir = broot / "zhuizigao"
    recent_scripts = [p.name for p in sorted(scripts_dir.glob("*.md"), reverse=True)[:5]] if scripts_dir.is_dir() else []
    return {
        "initialized": brain.initialized(home),
        "account": brain.current_truth(account_path, 800) if account_path.is_file() else "",
        "profile": brain.current_truth(user_path, 500) if user_path.is_file() else "",
        "recent_scripts": recent_scripts,
        "recent_logs": brain.recent_log_entries(home, limit=5),
    }


def run_preflight(repo: Path, home: Path, skip_brain: bool = False) -> dict[str, Any]:
    checks = {
        "ffmpeg": check_ffmpeg(),
        "browser": check_browser(),
        "cjk_fonts": check_cjk_fonts(),
    }
    can_render = checks["ffmpeg"]["ok"] and checks["browser"]["ok"]
    report: dict[str, Any] = {
        "can_render": can_render,
        "mode": "完整 3:4 渲染模式（选单 + 计划校验 + 1080×1440 出片 + 分镜质检）" if can_render else "降级计划模式（选单 + 分镜 plan.json + 画面文字自查）",
        "checks": checks,
    }
    if not skip_brain:
        report["brain"] = read_brain_summary(repo, home)
    return report


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·苍述版：环境自检、读大脑与写工作日志")
    ap.add_argument("--home", help="家目录（默认当前用户家目录，测试用）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--no-watch", action="store_true", help="跳过更新提醒（测试用）")
    ap.add_argument("--no-brain", action="store_true", help="跳过读取大脑")
    ap.add_argument("--log", help="写一条工作日志进大脑")
    args = ap.parse_args(argv)

    script = Path(__file__).resolve()
    repo = find_repo(script)
    if repo is None:
        print("MMB 动画·苍述版：找不到安装命令。请确认这份 Make Money Buddy 完整。")
        return 1

    home = Path(args.home).expanduser() if args.home else Path.home()
    sys.path.insert(0, str(repo))

    if args.log:
        from mmb import brain

        brain.make_skeleton(home)
        log_path = brain.log(home, SKILL_LABEL, args.log.strip())
        print(f"已记入工作日志：{log_path}")
        return 0

    if not args.no_watch:
        from mmb import startup

        said = startup.notice(repo)
        if said:
            print(said)
            print()

    report = run_preflight(repo, home, skip_brain=args.no_brain)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("=== 动画·苍述版（3:4 口播动效）· 环境与大脑自检 ===")
    print(f"当前模式：{report['mode']}")
    print("\n环境检查：")
    for key, label in (("ffmpeg", "FFmpeg"), ("browser", "无头浏览器"), ("cjk_fonts", "中文字体")):
        item = report["checks"][key]
        print(f"  - {label}：[{item['status']}] {item['detail']}")
        if item.get("fix"):
            print(f"    修复建议：{item['fix']}")
    if "brain" in report:
        b = report["brain"]
        print(f"\n大脑状态：{'已初始化' if b['initialized'] else '未初始化（可直接按素材与需求制作）'}")
        if b["account"]:
            print("账号档案：")
            print(b["account"])
        if b["recent_scripts"]:
            print("最近逐字稿：" + "、".join(b["recent_scripts"]))
        if b["recent_logs"]:
            print("近期日志：")
            for entry in b["recent_logs"]:
                print(f"  - {entry}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
