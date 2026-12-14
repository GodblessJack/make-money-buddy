#!/usr/bin/env python3
"""动画·HyperFrames 版的启动、环境自检、大脑读取与工作日志脚本。

独立属于 mmb-donghua-hyperframes，不与其他动画版本共享代码。
功能：
  1. 启动时顺手跑一次更新提醒（install.py watch --event start）
  2. 检查本机渲染依赖（Node.js ≥18、FFmpeg/ffprobe、HyperFrames CLI、中文字体、随包模板库），全中文报告与修复提示
  3. 读取大脑里的账号档案、画像、近期逐字稿与日志，方便预填选单页上下文
  4. --log "<做了什么>"：交付完成后记一条工作日志进 ~/.mmb/brain/log/YYYY-MM.md
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

SKILL_LABEL = "动画·HyperFrames 版"


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def _run(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        done = subprocess.run(
            cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        out = (done.stdout or done.stderr or "").strip()
        return done.returncode, out
    except (OSError, subprocess.TimeoutExpired) as err:
        return -1, str(err)


def check_node() -> dict[str, Any]:
    node = shutil.which("node")
    if not node:
        return {
            "ok": False,
            "status": "缺失",
            "detail": "未找到 node 命令",
            "fix": "安装 Node.js 18 或更高版本（nodejs.org），装好后重开终端。",
        }
    code, out = _run([node, "-v"])
    m = re.match(r"v?(\d+)\.(\d+)\.(\d+)", out)
    major = int(m.group(1)) if m else 0
    if code == 0 and major >= 18:
        return {"ok": True, "status": "可用", "detail": f"Node.js {out}", "fix": ""}
    return {
        "ok": False,
        "status": "版本过低",
        "detail": f"当前 {out or '未知'}，需要 ≥ 18",
        "fix": "升级 Node.js 到 18 LTS 或更高版本。",
    }


def check_ffmpeg() -> dict[str, Any]:
    ff = shutil.which("ffmpeg")
    fp = shutil.which("ffprobe")
    if not ff:
        return {
            "ok": False,
            "status": "缺失",
            "detail": "未找到 ffmpeg",
            "fix": "安装 FFmpeg：macOS 运行 brew install ffmpeg，Ubuntu 运行 sudo apt install ffmpeg，Windows 运行 winget install Gyan.FFmpeg。",
        }
    code, out = _run([ff, "-version"])
    first = out.splitlines()[0] if out else "已安装"
    if not fp:
        return {
            "ok": True,
            "status": "部分可用",
            "detail": f"{first}（缺 ffprobe，不影响基础渲染）",
            "fix": "建议安装完整 FFmpeg 套件以带 ffprobe。",
        }
    return {"ok": code == 0, "status": "可用", "detail": first, "fix": ""}


def check_hyperframes(home: Path) -> dict[str, Any]:
    """检查 HyperFrames：优先找已安装的 plugin-cli.mjs，其次检查全局 hyperframes 或 npx。"""
    local_cli = home / ".claude" / "skills" / "hyperframes" / "scripts" / "plugin-cli.mjs"
    if local_cli.is_file():
        return {
            "ok": True,
            "status": "可用",
            "detail": f"已安装本地 HyperFrames CLI（{local_cli}）",
            "command": f"node {local_cli}",
            "fix": "",
        }
    hf_bin = shutil.which("hyperframes")
    if hf_bin:
        return {
            "ok": True,
            "status": "可用",
            "detail": f"已安装全局 hyperframes（{hf_bin}）",
            "command": "hyperframes",
            "fix": "",
        }
    npx = shutil.which("npx")
    if npx:
        return {
            "ok": True,
            "status": "按需拉取",
            "detail": "未见本地全局安装，首次执行 npx hyperframes 时会自动拉取（需联网）",
            "command": "npx hyperframes",
            "fix": "若所在网络拉取 npx 慢，可提前全局安装：npm i -g hyperframes。",
        }
    return {
        "ok": False,
        "status": "缺失",
        "detail": "既没有本地 HyperFrames CLI，也没有 npx",
        "command": "",
        "fix": "先安装 Node.js（自带 npx），或安装 HyperFrames；暂时不装也可以降级交付「方向 + 提示词 + 模板」。",
    }


def check_cjk_fonts() -> dict[str, Any]:
    fc = shutil.which("fc-list")
    if fc:
        code, out = _run([fc, ":lang=zh", "family"], timeout=5.0)
        fams = sorted({line.split(",")[0].strip() for line in out.splitlines() if line.strip()}) if code == 0 else []
        if fams:
            sample = "、".join(fams[:4])
            return {"ok": True, "status": "可用", "detail": f"找到 {len(fams)} 个中文字体（如 {sample}）", "fix": ""}
    # Windows/macOS 系统自带常见中文字体兜底判断
    if sys.platform in ("darwin", "win32"):
        return {"ok": True, "status": "可用", "detail": "系统默认自带中文字体（苹方/微软雅黑）", "fix": ""}
    return {
        "ok": False,
        "status": "未检出",
        "detail": "未检出系统中文字体，渲染中文动画可能出现方块字",
        "fix": "安装 Noto Sans CJK 或思源黑体（Ubuntu: sudo apt install fonts-noto-cjk）。",
    }


def check_library(skill_dir: Path) -> dict[str, Any]:
    idx = skill_dir / "library" / "index.jsonl"
    thumbs_dir = skill_dir / "library" / "thumbs"
    if not idx.is_file():
        return {"ok": False, "status": "缺失", "detail": f"缺少模板索引 {idx}", "fix": "在仓库目录重新拉取完整文件。"}
    recs = [json.loads(line) for line in idx.read_text(encoding="utf-8").splitlines() if line.strip()]
    official = sum(1 for r in recs if "HyperFrames" in str(r.get("source", "")))
    usable = sum(1 for r in recs if r.get("usable") is True)
    prompt_tpl = len(recs) - official - usable
    thumbs = len(list(thumbs_dir.glob("*.*"))) if thumbs_dir.is_dir() else 0
    return {
        "ok": True,
        "status": "可用",
        "detail": (
            f"共 {len(recs)} 条模板（{official + usable} 条现成工程模板：官方 {official} 条 + 源码直用 {usable} 条，"
            f"{prompt_tpl} 条提示词模板），随包缩略图 {thumbs} 张"
        ),
        "fix": "",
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


def run_preflight(repo: Path, skill_dir: Path, home: Path, skip_brain: bool = False) -> dict[str, Any]:
    checks = {
        "node": check_node(),
        "ffmpeg": check_ffmpeg(),
        "hyperframes": check_hyperframes(home),
        "cjk_fonts": check_cjk_fonts(),
        "library": check_library(skill_dir),
    }
    can_render = checks["node"]["ok"] and checks["ffmpeg"]["ok"] and checks["hyperframes"]["ok"]
    result: dict[str, Any] = {
        "can_render": can_render,
        "mode": "完整渲染模式（选单 + 提示词 + HyperFrames 出片）" if can_render else "降级交付模式（选单 + 方向 + 提示词，暂不出片）",
        "checks": checks,
    }
    if not skip_brain:
        result["brain"] = read_brain_summary(repo, home)
    return result


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·HyperFrames 版：环境自检、读大脑与写工作日志")
    ap.add_argument("--home", help="家目录（默认当前用户家目录，测试用）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--no-watch", action="store_true", help="跳过更新提醒（测试用）")
    ap.add_argument("--no-brain", action="store_true", help="跳过读取大脑")
    ap.add_argument("--log", help="写一条工作日志进大脑（例如：渲染了产品宣传片 15s MP4）")
    args = ap.parse_args(argv)

    script = Path(__file__).resolve()
    skill_dir = script.parent.parent
    repo = find_repo(script)
    if repo is None:
        print("MMB 动画·HyperFrames 版：找不到安装命令。请确认这份 Make Money Buddy 完整。")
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

    report = run_preflight(repo, skill_dir, home, skip_brain=args.no_brain)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("=== 动画·HyperFrames 版 · 环境与大脑自检 ===")
    print(f"当前模式：{report['mode']}")
    print("\n环境检查：")
    labels = {
        "node": "Node.js",
        "ffmpeg": "FFmpeg",
        "hyperframes": "HyperFrames",
        "cjk_fonts": "中文字体",
        "library": "模板库",
    }
    for key, label in labels.items():
        item = report["checks"][key]
        print(f"  - {label}：[{item['status']}] {item['detail']}")
        if item.get("fix"):
            print(f"    修复建议：{item['fix']}")
    if "brain" in report:
        b = report["brain"]
        print(f"\n大脑状态：{'已初始化' if b['initialized'] else '未初始化（可直接按需求制作）'}")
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
