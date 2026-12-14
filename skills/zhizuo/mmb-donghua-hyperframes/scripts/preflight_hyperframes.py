#!/usr/bin/env python3
"""动画·HyperFrames 版的启动、环境自检、大脑读取与工作日志脚本。

独立属于 mmb-donghua-hyperframes，不与其他动画版本共享代码。
功能：
  1. 启动时顺手跑一次更新提醒（install.py watch --event start）
  2. 检查本机渲染依赖（Node.js ≥18、FFmpeg/ffprobe、HyperFrames CLI、中文字体、随包模板库），全中文报告与修复提示
  3. 读取大脑里的账号档案、画像、近期逐字稿与日志，方便预填选单页上下文
  4. --log "<做了什么>"：交付完成后记一条工作日志进 ~/.mmb/brain/log/YYYY-MM.md
  5. --scan <工程或 HTML>：交付前扫画面文字里的内部字样、空白 body 与空 section
  6. --check-video <成片>：查空白帧与空白首帧（要 FFmpeg）
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SKILL_LABEL = "动画·HyperFrames 版"

# 正式视频里绝不能出现的内部字样：内部版本号、提示词脚手架、做片子时用的英文占位标签。
INTERNAL_TEXT: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![A-Za-z])SOURCE(?![A-Za-z])"), "SOURCE"),
    (re.compile(r"SAFE\s*ZONE", re.IGNORECASE), "SAFE ZONE"),
    (re.compile(r"YOUR\s+BRIEF", re.IGNORECASE), "YOUR BRIEF"),
    (re.compile(r"竖屏精编版"), "竖屏精编版"),
    (re.compile(r"版本号"), "版本号"),
    (re.compile(r"(?<![A-Za-z0-9])v\d+(?:\.\d+)+(?![A-Za-z0-9])", re.IGNORECASE), "版本号"),
    (re.compile(r"(?:提示词|PROMPT)\s*[:：]", re.IGNORECASE), "提示词原句"),
)

# 空白帧：缩到 64×36 灰度后，一帧里最亮与最暗只差几级灰度，就是一片纯色、没有主体。
BLANK_W, BLANK_H = 64, 36
BLANK_SPREAD = 12
BLANK_RUN_SECONDS = 0.5


def internal_text_problems(texts: Iterable[str]) -> list[str]:
    """扫一遍画面文本：出现内部字样就报出来。同一个字样只报一次，免得刷屏。"""
    found: list[str] = []
    for text in texts:
        for pattern, label in INTERNAL_TEXT:
            if pattern.search(text) and label not in found:
                found.append(label)
    if not found:
        return []
    return [
        f"画面文字里出现了内部字样「{'、'.join(found)}」——版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、"
        "「竖屏精编版」这类做片子时用的内部内容绝不能入画，删掉再渲染。"
    ]


class _VisibleText(HTMLParser):
    """抽一页 body 里观众真会看到的文字，并看有没有图片/视频/图标；顺带数空 <section>。"""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.text: list[str] = []
        self.media = False
        self.empty_sections = 0
        self._in_body = False
        self._skip = 0
        self._sections: list[bool] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "body":
            self._in_body = True
            return
        if not self._in_body:
            return
        if tag in ("script", "style"):
            self._skip += 1
            return
        if tag == "section":
            self._sections.append(False)
        if tag in ("img", "video", "audio", "svg", "canvas"):
            self.media = True
            self._mark()

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._in_body and tag.lower() in ("img", "video", "audio", "svg", "canvas"):
            self.media = True
            self._mark()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in ("script", "style"):
            self._skip = max(0, self._skip - 1)
            return
        if tag == "body":
            self._in_body = False
            return
        if tag == "section" and self._sections:
            if not self._sections.pop():
                self.empty_sections += 1

    def handle_data(self, data: str) -> None:
        if self._in_body and not self._skip and data.strip():
            self.text.append(data.strip())
            self._mark()

    def _mark(self) -> None:
        for index in range(len(self._sections)):
            self._sections[index] = True


def visible_text(page: str) -> tuple[str, bool, int]:
    """（观众能看到的文字、有没有图片/视频/图标、有几个空 section）。"""
    parser = _VisibleText()
    parser.feed(page)
    parser.close()
    return "\n".join(parser.text), parser.media, parser.empty_sections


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


def scan_pages(target: Path) -> int:
    """交付前文字扫描：工程里的每一个 HTML，body 里不能有内部字样，也不能是空白 body / 空 section。"""
    files = [target] if target.is_file() else sorted(target.rglob("*.html"))
    if not files:
        print(f"{target} 里没有 HTML 文件，没什么可扫的。", file=sys.stderr)
        return 1
    problems: list[str] = []
    for path in files:
        try:
            page = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as error:
            problems.append(f"{path.name} 读不出来：{error}")
            continue
        text, media, empty_sections = visible_text(page)
        problems += [f"{path.name}：{item}" for item in internal_text_problems([text])]
        if not text.strip() and not media:
            problems.append(f"{path.name} 的 body 是空白的：没有文字，也没有图片/视频——第一帧就是空画面，开场没有主体。")
        if empty_sections:
            problems.append(f"{path.name} 有 {empty_sections} 个空 <section>——空容器在时间线上就是一段空白，删掉或补上内容。")
    print("=== 动画·HyperFrames 版 · 交付前文字扫描 ===")
    print(f"扫了 {len(files)} 个 HTML 文件：{target}")
    if problems:
        print(f"\n【必须改】{len(problems)} 条")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("通过：画面文字里没有内部字样，body 与 section 都有内容。")
    return 0


def video_blank_problems(video: Path) -> list[str]:
    """查成片的空白帧：每一帧都要有内容，首帧必须有主体，不能长时间空场。"""
    if not video.is_file():
        return [f"找不到成片：{video}"]
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(video), "-vf", f"scale={BLANK_W}:{BLANK_H},format=gray", "-f", "rawvideo", "-"],
        capture_output=True,
        check=False,
    )
    size = BLANK_W * BLANK_H
    raw = done.stdout or b""
    blanks = [index for index in range(len(raw) // size) if max(raw[index * size : (index + 1) * size]) - min(raw[index * size : (index + 1) * size]) <= BLANK_SPREAD]
    if not blanks:
        return []
    problems: list[str] = []
    if blanks[0] == 0:
        problems.append("第一帧是空白（近纯色、没有主体）——开场第一帧就要有标题、人物或主体，不能从一张空画面起。")
    longest = run = 0
    previous = None
    for index in blanks:
        run = run + 1 if previous is not None and index == previous + 1 else 1
        longest = max(longest, run)
        previous = index
    if longest >= max(1, round(30.0 * BLANK_RUN_SECONDS)):
        problems.append(f"有连续 {longest} 帧（约 {longest / 30.0:.1f} 秒）画面空白——长时间没有内容就是开场迟滞/空场，补上主体或缩短。")
    if not problems:
        problems.append(f"成片有 {len(blanks)} 帧空白（近纯色、没有内容）——画面不允许出现空白。")
    return problems


def check_video(video: Path) -> int:
    """成片空白帧检查（要 FFmpeg）：输出中文结论，有空白返回 1。"""
    problems = video_blank_problems(video)
    print("=== 动画·HyperFrames 版 · 成片空白帧检查 ===")
    print(f"成片：{video}")
    if problems:
        print(f"\n【必须改】{len(problems)} 条")
        for item in problems:
            print(f"  - {item}")
        return 1
    print("通过：每一帧都有内容，首帧有主体，没有长时间空场。")
    return 0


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
    ap.add_argument("--scan", help="交付前扫一个工程目录（或单个 HTML）里的画面文字：内部字样、空白 body、空 section")
    ap.add_argument("--check-video", help="查成片的空白帧与空白首帧（要 FFmpeg）")
    args = ap.parse_args(argv)

    if args.scan:
        return scan_pages(Path(args.scan).expanduser().resolve())
    if args.check_video:
        return check_video(Path(args.check_video).expanduser().resolve())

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
