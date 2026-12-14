#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）的启动、环境自检、大脑读取与工作日志脚本。

完全独立属于 mmb-donghua-openfilm，不与其他动画版本共享代码。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

SKILL_LABEL = "动画·OpenFilm 版"
NODE_MIN_MAJOR = 18

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kit  # noqa: E402


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        done = subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout, check=False)
        return done.returncode, (done.stdout or done.stderr or "").strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        return -1, str(err)


def check_node() -> dict[str, Any]:
    node = shutil.which("node")
    if not node:
        return {
            "ok": False,
            "status": "缺失",
            "detail": "未找到 Node.js，OpenFilm 跑不起来",
            "fix": "安装 Node.js 18 或更新的长期支持版（macOS: brew install node；Ubuntu: sudo apt install nodejs npm；Windows: winget install OpenJS.NodeJS.LTS）。",
        }
    code, out = _run([node, "--version"])
    found = re.search(r"v(\d+)", out)
    if code != 0 or not found:
        return {"ok": False, "status": "异常", "detail": f"node --version 没给出版本号（{out[:60] or '无输出'}）", "fix": "重装 Node.js 长期支持版。"}
    major = int(found.group(1))
    if major < NODE_MIN_MAJOR:
        return {
            "ok": False,
            "status": "过旧",
            "detail": f"Node.js {found.group(0)}，OpenFilm 要 {NODE_MIN_MAJOR} 或更新",
            "fix": "把 Node.js 升级到长期支持版。",
        }
    return {"ok": True, "status": "可用", "detail": f"Node.js {found.group(0)}", "fix": ""}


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
        return {"ok": True, "status": "部分可用", "detail": f"{first}（缺少 ffprobe：读不出配音和真人素材的长度）", "fix": "安装带 ffprobe 的完整版 FFmpeg。"}
    return {"ok": code == 0, "status": "可用", "detail": first, "fix": ""}


def npx_cache_dirs(platform: str, environ: Mapping[str, str], home: Path, npm_cache: str | None) -> tuple[Path, ...]:
    """npx 的缓存可能在哪：npm 自己报的优先；拿不到再按系统兜底。只算位置，不联网。"""
    if npm_cache and npm_cache.strip():
        return (Path(npm_cache.strip()) / "_npx",)
    fallbacks: list[Path] = []
    if platform == "win32":
        local = environ.get("LOCALAPPDATA")
        if local:
            fallbacks.append(Path(local) / "npm-cache" / "_npx")
    fallbacks.append(home / ".npm" / "_npx")
    return tuple(fallbacks)


def find_openfilm() -> str | None:
    """本机有没有缓存的 OpenFilm：全局命令、npm 全局包、或 npx 的缓存里。只看本机，不联网。"""
    hit = shutil.which("openfilm")
    if hit:
        return hit
    npm_cache: str | None = None
    npm = shutil.which("npm")
    if npm:
        code, out = _run([npm, "root", "-g"], timeout=10.0)
        if code == 0 and out:
            packaged = Path(out.splitlines()[0]) / "openfilm" / "package.json"
            if packaged.is_file():
                return str(packaged)
        # Windows 上 npm 的缓存默认在 %LOCALAPPDATA%\npm-cache，不在 ~/.npm：先问 npm 自己。
        code, out = _run([npm, "config", "get", "cache"], timeout=10.0)
        if code == 0 and out:
            npm_cache = out.splitlines()[0].strip() or None
    for cache in npx_cache_dirs(sys.platform, os.environ, Path.home(), npm_cache):
        if cache.is_dir():
            for packaged in sorted(cache.glob("*/node_modules/openfilm/package.json")):
                return str(packaged)
    return None


def check_openfilm() -> dict[str, Any]:
    where = find_openfilm()
    if where:
        version = ""
        if where.endswith("package.json"):
            try:
                data = json.loads(Path(where).read_text(encoding="utf-8"))
                version = f" {data.get('version', '')}".rstrip()
            except (OSError, json.JSONDecodeError):
                version = ""
        return {"ok": True, "status": "可用", "detail": f"本机已有 OpenFilm{version}（命令一律用 npx -y openfilm@latest …）", "fix": ""}
    return {
        "ok": False,
        "status": "未检出",
        "detail": "本机还没有 OpenFilm",
        "fix": "第一次看帧或渲染时 npx -y openfilm@latest 会自动下载（几十 MB，要联网）；下好以后就不用再下。",
    }


def check_cjk_fonts() -> dict[str, Any]:
    fc = shutil.which("fc-list")
    if fc:
        code, out = _run([fc, ":lang=zh", "family"], timeout=5.0)
        families = sorted({line.split(",")[0].strip() for line in out.splitlines() if line.strip()}) if code == 0 else []
        if families:
            return {"ok": True, "status": "可用", "detail": f"找到 {len(families)} 个中文字体（如 {'、'.join(families[:4])}）", "fix": ""}
    if sys.platform in ("darwin", "win32"):
        return {"ok": True, "status": "可用", "detail": "系统自带中文字体（苹方 / 微软雅黑）", "fix": ""}
    return {
        "ok": False,
        "status": "未检出",
        "detail": "未检出中文字体，页面上的中文可能缺字",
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
        "node": check_node(),
        "ffmpeg": check_ffmpeg(),
        "openfilm": check_openfilm(),
        "cjk_fonts": check_cjk_fonts(),
    }
    can_render = checks["node"]["ok"] and checks["ffmpeg"]["ok"]
    report: dict[str, Any] = {
        "can_render": can_render,
        "mode": "完整长片模式（选单 + 分镜稿校验 + 组装工程 + OpenFilm 看帧与渲染 + 终检）" if can_render else "降级模式（选单 + 分镜稿 + 组装工程；看帧与渲染要装好 Node.js 和 FFmpeg）",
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

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：环境自检、读大脑与写工作日志")
    ap.add_argument("--home", help="家目录（默认当前用户家目录，测试用）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--no-watch", action="store_true", help="跳过更新提醒（测试用）")
    ap.add_argument("--no-brain", action="store_true", help="跳过读取大脑")
    ap.add_argument("--log", help="写一条工作日志进大脑")
    args = ap.parse_args(argv)

    script = Path(__file__).resolve()
    repo = kit.find_repo(script)
    if repo is None:
        print("MMB 动画·OpenFilm 版：找不到安装命令。请确认这份 Make Money Buddy 完整。")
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

    print("=== 动画·OpenFilm 版（配音字幕长片）· 环境与大脑自检 ===")
    print(f"当前模式：{report['mode']}")
    print("\n环境检查：")
    for key, label in (("node", "Node.js"), ("ffmpeg", "FFmpeg"), ("openfilm", "OpenFilm"), ("cjk_fonts", "中文字体")):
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
