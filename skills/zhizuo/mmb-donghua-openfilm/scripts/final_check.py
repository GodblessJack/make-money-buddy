#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）的成片终检：渲染之后，对着成片量，不靠眼睛。

量这些（任何一条不过都不算做完）：
  - 规格：宽高、帧率、时长与分镜稿对得上
  - 声音：有音频轨；整片响度落在交付范围（目标 -14 LUFS）；真峰值不超过 -1 dBTP
  - 画面：没有近黑帧（片头 / 接缝 / 片尾的黑场一帧都算）；没有空白帧（近纯色、无主体），首帧必须有主体
  - 逐帧巡检的结论行：`film look --full` 查出问题时退出码也是 0，而且传错目录它会静默巡别的片——
    所以只认日志里的两样：巡的片长 = 这条片的片长，最后一行是 ✓ 结论行（--look-full / --judge-log）

--project 把工程目录整个走一遍：量完成片，写 qa/report.txt 与 qa/storyboard.jpg（抽帧拼图，交付前要目检）。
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

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import film_check  # noqa: E402

# 交付响度（社交平台）：整片落在 -15.5 ~ -12.5 LUFS，渲染时用 --loudness=-14 收口；真峰值不超过 -1 dBTP。
LOUD_MIN = -15.5
LOUD_MAX = -12.5
LOUD_TARGET = -14.0
PEAK_MAX = -1.0
DURATION_TOLERANCE = 0.1

LUFS = re.compile(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")
PEAK = re.compile(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS")
BLACK = re.compile(r"pblack:\d+")
# 空白帧：缩到 64×36 灰度后，一帧里最亮与最暗只差几级灰度，就是一片纯色、没有主体。
BLANK_W, BLANK_H = 64, 36
BLANK_SPREAD = 12
# 连续空白超过 0.5 秒就算「长时间画面空白」。
BLANK_RUN_SECONDS = 0.5
RATIO = re.compile(r"(\d+)\s*/\s*(\d+)")
WATCHED = re.compile(r"watching every frame \(0s[–-]([\d.]+)s\)")
PASSED = "every frame watched"
# 巡检报出的问题在日志里是「! 白闪 / 跳变帧 / 静止画面 / 黑场 at …」这样的提示行；✗ 只留给走不下去的错误。
FAULTS = ("white flash", "jumping frame", "still picture", "black")
EXPECT = re.compile(r"^(\d+)x(\d+)(?:@([\d.]+)(?:x([\d.]+))?)?$")


def _ff(cmd: list[str], timeout: float = 600.0, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    # ffmpeg / ffprobe / npx 的输出一律是 UTF-8；Windows 上管道默认按本地代码页解码，会把巡检结论行里的 ✓ 变成乱码。
    return subprocess.run(cmd, capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=timeout, cwd=cwd)


def _ff_bytes(cmd: list[str], timeout: float = 600.0) -> subprocess.CompletedProcess[bytes]:
    """要读 ffmpeg 的二进制输出（rawvideo 灰度帧）时用它，不能按文本解码。"""
    return subprocess.run(cmd, capture_output=True, check=False, timeout=timeout)


def blank_frames(path: Path) -> list[int]:
    """成片里哪些帧是空白的（近纯色、没有主体）。返回帧号，从 0 起。

    缩到 64×36 转灰度，逐帧看最亮与最暗的灰度差：差不超过 BLANK_SPREAD 就是一片纯色。
    渐变背景这类「没有主体但颜色有变化」的画面机械查不出，留给交付前的亲眼验收清单。
    """
    done = _ff_bytes(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"scale={BLANK_W}:{BLANK_H},format=gray", "-f", "rawvideo", "-"]
    )
    size = BLANK_W * BLANK_H
    raw = done.stdout or b""
    blanks: list[int] = []
    for index in range(len(raw) // size):
        frame = raw[index * size : (index + 1) * size]
        if max(frame) - min(frame) <= BLANK_SPREAD:
            blanks.append(index)
    return blanks


def blank_run(blanks: list[int]) -> int:
    """最长的一段连续空白有多少帧。"""
    longest = run = 0
    previous = None
    for index in blanks:
        run = run + 1 if previous is not None and index == previous + 1 else 1
        longest = max(longest, run)
        previous = index
    return longest


def probe(path: Path) -> dict[str, Any]:
    """成片的宽、高、帧率、时长、有没有声音。"""
    done = _ff(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate", "-of", "json", str(path)],
        timeout=60.0,
    )
    if done.returncode != 0:
        raise RuntimeError(f"ffprobe 读不了 {path.name}：{done.stderr.strip()[-300:]}")
    data = json.loads(done.stdout or "{}")
    video: dict[str, Any] = next((s for s in data.get("streams") or [] if s.get("codec_type") == "video"), {})
    ratio = RATIO.search(str(video.get("r_frame_rate") or ""))
    fps = float(ratio.group(1)) / float(ratio.group(2)) if ratio and float(ratio.group(2)) else 0.0
    return {
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": round(fps, 3),
        "duration": float((data.get("format") or {}).get("duration") or 0.0),
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams") or []),
    }


def measure(path: Path, expect: tuple[int, int, float, float] | None = None) -> dict[str, Any]:
    """量一条成片。expect 是（宽、高、帧率、秒数），给了就逐项对。返回的报告里 ok 为真才算过。"""
    report: dict[str, Any] = {
        "file": str(path),
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "duration": 0.0,
        "has_audio": False,
        "lufs": None,
        "true_peak": None,
        "black_frames": 0,
        "blank_frames": 0,
        "first_frame_blank": False,
        "problems": [],
    }
    if not path.is_file():
        report["problems"].append(f"找不到成片：{path}")
        report["ok"] = False
        return report
    try:
        info = probe(path)
    except (RuntimeError, json.JSONDecodeError, subprocess.TimeoutExpired) as error:
        report["problems"].append(str(error))
        report["ok"] = False
        return report
    report.update(info)
    problems: list[str] = report["problems"]

    if expect is not None:
        width, height, fps, seconds = expect
        if (info["width"], info["height"]) != (width, height):
            problems.append(f"分辨率是 {info['width']}×{info['height']}，应该是 {width}×{height}。")
        if abs(info["fps"] - fps) > 0.05:
            problems.append(f"帧率是 {info['fps']:g}，应该是 {fps:g}（渲染时加 --fps {fps:g}）。")
        if abs(info["duration"] - seconds) > DURATION_TOLERANCE:
            problems.append(f"时长是 {info['duration']:.3f} 秒，应该是 {seconds:.3f} 秒（差 {info['duration'] - seconds:+.3f} 秒）。")

    if not info["has_audio"]:
        problems.append("成片没有声音轨——配音、垫乐、音效一条都没进去。")
    else:
        done = _ff(["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128=framelog=quiet:peak=true", "-f", "null", "-"])
        loud = LUFS.findall(done.stderr)
        peaks = PEAK.findall(done.stderr)
        if loud and peaks:
            report["lufs"] = float(loud[-1])
            report["true_peak"] = float(peaks[-1])
            if not LOUD_MIN <= report["lufs"] <= LOUD_MAX:
                problems.append(
                    f"整片响度 {report['lufs']:.1f} LUFS，不在 {LOUD_MIN} ~ {LOUD_MAX} 里（目标 {LOUD_TARGET:g}）：渲染时加 --loudness={LOUD_TARGET:g}。"
                )
            if report["true_peak"] > PEAK_MAX:
                problems.append(f"真峰值 {report['true_peak']:.1f} dBTP，超过 {PEAK_MAX:g}：会破音，渲染时加 --loudness={LOUD_TARGET:g} 收口。")
        else:
            problems.append("量不出响度（ffmpeg 的 ebur128 没给出结果）——成片的声音轨可能坏了。")

    done = _ff(["ffmpeg", "-nostats", "-i", str(path), "-vf", "blackframe=amount=85:threshold=24", "-an", "-f", "null", "-"])
    report["black_frames"] = len(BLACK.findall(done.stderr))
    if report["black_frames"]:
        problems.append(f"成片有 {report['black_frames']} 帧近黑画面——片头、接缝或片尾有黑场（0.01 秒的缝在 30fps 下就是一帧）。")

    # 空白帧：每一帧都要有内容；首帧必须有主体，不能从一张空画面起。
    blanks = blank_frames(path)
    report["blank_frames"] = len(blanks)
    report["first_frame_blank"] = 0 in blanks
    if report["first_frame_blank"]:
        problems.append("第一帧是空白（近纯色、没有主体）——开场第一帧就要有标题、人物或主体，不能从一张空画面起。")
    if blanks and not report["first_frame_blank"]:
        problems.append(f"成片有 {len(blanks)} 帧空白（近纯色、没有内容）——画面不允许出现空白。")
    fps = float(info["fps"] or 30.0)
    longest = blank_run(blanks)
    if longest >= max(1, round(fps * BLANK_RUN_SECONDS)):
        problems.append(f"有连续 {longest} 帧（约 {longest / fps:.1f} 秒）画面空白——长时间没有内容就是开场迟滞/空场，补上主体或缩短。")

    report["problems"] = problems
    report["ok"] = not problems
    return report


def judge_look_log(text: str, seconds: float) -> tuple[bool, str]:
    """判定 `film look --full` 的日志：巡的必须是这条片，既没有 ✗ 错误、也没有 ! 问题行，还要有 ✓ 结论行。退出码说明不了问题，不看它。"""
    watched = WATCHED.search(text)
    if not watched:
        return False, "巡检日志没写巡了多长：缺了写明片长的那一行（watching every frame (0s–…s)），没法确认巡的是这条片。"
    scanned = float(watched.group(1))
    if abs(scanned - seconds) > 0.2:
        return False, f"巡的是一条 {scanned:g} 秒的片，不是这条片（这条 {seconds:g} 秒）——要在这一条的工程目录里巡。"
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    errors = [line for line in lines if line.startswith("✗")]
    if errors:
        return False, "逐帧巡检没走完：" + "；".join(errors[:5])
    findings = [line for line in lines if line.startswith("!") and any(word in line for word in FAULTS)]
    if findings:
        return False, "逐帧巡检报了问题（逐条处理，或确认是故意的）：" + "；".join(findings[:5])
    passed = [line for line in lines if line.startswith("✓") and PASSED in line]
    if not passed:
        return False, "巡检日志里没有「✓ every frame watched …」结论行——巡检没走完，不能当作通过。"
    return True, f"逐帧巡检通过：{passed[-1]}"


def storyboard(video: Path, out_jpg: Path) -> bool:
    """整条片均匀抽 8 帧拼一张分镜图（交付前目检用）。"""
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    duration = probe(video)["duration"] or 1.0
    done = _ff(
        [
            "ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
            "-vf", f"fps={8.0 / duration:.5f},scale=270:-2,tile=4x2", "-frames:v", "1", "-q:v", "3", str(out_jpg),
        ],
        timeout=120.0,
    )
    if done.returncode == 0 and out_jpg.is_file():
        return True
    done = _ff(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-vf", "fps=1,scale=270:-2,tile=4x2", "-frames:v", "1", "-q:v", "3", str(out_jpg)], timeout=120.0)
    return done.returncode == 0 and out_jpg.is_file()


def run_look_full(project: Path) -> str:
    """在这一条的工程目录里跑逐帧巡检，拿回它的全部输出（不在它的目录里跑会静默巡成别的片）。

    预置 opened 标记：命令就不会去把会员正开着的 Studio 切到这条片上。"""
    (project / ".openfilm").mkdir(exist_ok=True)
    (project / ".openfilm" / "opened").touch()
    npx = shutil.which("npx")
    if npx is None:
        raise RuntimeError("找不到 npx：请先安装 Node.js。")
    done = _ff([npx, "-y", "openfilm@latest", "film", "look", "--full"], timeout=3600.0, cwd=project)
    return (done.stdout or "") + (done.stderr or "")


def parse_expect(text: str) -> tuple[int, int, float, float] | None:
    """「1080x1920@30x6.2」→（宽、高、帧率、秒数）；「1080x1920」只核分辨率。"""
    found = EXPECT.match(text.strip())
    if not found:
        return None
    fps = float(found.group(3)) if found.group(3) else 0.0
    seconds = float(found.group(4)) if found.group(4) else -1.0
    return int(found.group(1)), int(found.group(2)), fps, seconds


def project_report(project: Path, video: Path | None, fps: float, look: bool) -> tuple[int, list[str]]:
    """把工程目录整个走一遍：量成片、（可选）逐帧巡检，写 qa/。"""
    lines: list[str] = ["=== 动画·OpenFilm 版 成片终检 ===", f"工程目录：{project}"]
    film_path = project / "film.html"
    if not film_path.is_file():
        return 1, lines + [f"{project} 里没有 film.html，这不是一个 OpenFilm 工程。"]
    film = film_check.read_film(film_path.read_text(encoding="utf-8"))
    total = film_check.check_tracks(film, project)[1]
    target = video or (project / f"{project.name}.mp4")
    lines.append(f"成片文件：{target}")
    if not target.is_file():
        return 1, lines + ["找不到成片：先渲染（npx -y openfilm@latest film render --loudness=-14），或用 --video 指定成片路径。"]
    report = measure(target, (film.width, film.height, fps, total) if film.width and film.height and total > 0 else None)
    lines.append(
        f"成片规格：{report['width']}×{report['height']} · {report['fps']:g} fps · 时长 {report['duration']:.2f}s · "
        f"音频：{'有' if report['has_audio'] else '无'}"
    )
    if report["lufs"] is not None:
        lines.append(f"整片响度：{report['lufs']:.1f} LUFS（交付范围 {LOUD_MIN} ~ {LOUD_MAX}）· 真峰值 {report['true_peak']:.1f} dBTP（上限 {PEAK_MAX:g}）")
    lines.append(f"近黑帧：{report['black_frames']} 帧 · 空白帧：{report['blank_frames']} 帧（首帧{'空白' if report['first_frame_blank'] else '有主体'}）")
    ok = bool(report["ok"])
    if look and total > 0:
        try:
            log = run_look_full(project)
            (project / "qa").mkdir(exist_ok=True)
            (project / "qa" / "look-full.log").write_text(log, encoding="utf-8")
            passed, why = judge_look_log(log, report["duration"] or total)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            passed, why = False, f"逐帧巡检没跑起来：{error}"
        lines.append(why)
        ok = ok and passed
    lines.append("")
    if report["problems"]:
        lines.append("【必须改】")
        lines += [f"  - {item}" for item in report["problems"]]
    else:
        lines.append("规格、声音、黑帧都过了。")
    shot = project / "qa" / "storyboard.jpg"
    if storyboard(target, shot):
        lines.append(f"分镜拼图：{shot}（交付前目检：字幕有没有压住内容、真人小窗有没有挡住字、首帧空不空）")
    lines.append("")
    lines.append("质检结论：" + ("通过（再目检一遍 qa/storyboard.jpg）" if ok else "没过——改分镜稿重新组装、重渲，别说做好了。"))
    report_path = project / "qa" / "report.txt"
    report_path.parent.mkdir(exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return (0 if ok else 1), lines


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：成片终检")
    ap.add_argument("video", nargs="?", help="成片 MP4")
    ap.add_argument("--expect", help="该有的规格：1080x1920@30x6.2（宽x高@帧率x秒数；秒数可省）")
    ap.add_argument("--project", help="工程目录：量它的成片并写 qa/report.txt")
    ap.add_argument("--video", help="配合 --project：成片路径（默认是工程目录下与目录同名的 MP4）")
    ap.add_argument("--fps", type=float, default=30.0, help="配合 --project：该有的帧率（默认 30）")
    ap.add_argument("--look-full", action="store_true", help="配合 --project：再跑一遍逐帧巡检并核对结论行")
    ap.add_argument("--judge-log", help="只判定一份 film look --full 的日志（配 --duration）")
    ap.add_argument("--duration", type=float, help="这条片的秒数（配 --judge-log）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args(argv)

    if args.judge_log:
        log_path = Path(args.judge_log).expanduser()
        if not log_path.is_file() or args.duration is None:
            ap.print_usage(sys.stderr)
            return 2
        ok, why = judge_look_log(log_path.read_text(encoding="utf-8", errors="replace"), args.duration)
        print(why)
        return 0 if ok else 1
    if args.project:
        code, lines = project_report(Path(args.project).expanduser().resolve(), Path(args.video).expanduser() if args.video else None, args.fps, args.look_full)
        print("\n".join(lines))
        return code
    if not args.video:
        ap.print_usage(sys.stderr)
        return 2
    expect = parse_expect(args.expect) if args.expect else None
    if args.expect and expect is None:
        print(f"--expect 看不懂：{args.expect}。写成 1080x1920@30x6.2 这样（宽x高@帧率x秒数）。", file=sys.stderr)
        return 2
    if expect is not None and expect[3] < 0:
        try:
            expect = (expect[0], expect[1], expect[2], probe(Path(args.video).expanduser())["duration"])
        except RuntimeError as error:
            print(f"读不出成片：{error}", file=sys.stderr)
            return 1
    report = measure(Path(args.video).expanduser().resolve(), expect)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"终检：{report['file']}")
        print(
            f"  规格 {report['width']}×{report['height']} · {report['fps']:g} fps · {report['duration']:.2f}s · 音频{'有' if report['has_audio'] else '无'} · "
            f"响度 {report['lufs']} LUFS · 真峰 {report['true_peak']} dBTP · 近黑帧 {report['black_frames']} · 空白帧 {report['blank_frames']}"
        )
        for item in report["problems"]:
            print(f"  - {item}")
        print("  结论：" + ("通过" if report["ok"] else "没过"))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
