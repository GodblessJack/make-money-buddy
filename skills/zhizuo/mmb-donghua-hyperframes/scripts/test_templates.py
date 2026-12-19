#!/usr/bin/env python3
"""模板库自测：逐条验证 index.jsonl 里的模板在今天这台机器上能不能用。

做法（与 2026-12-12 全量测试相同）：
- awesome 且 usable：init 项目 → 复制源码 → check（不自动修，报错即失败）→ snapshot
- awesome 不 usable / 无源码：只核对 prompt.md 存在（提示词完整性）
- HyperFrames 官方：init → add → 按规范挂载 → check → snapshot
- 三种典型需求各生成一次选单页

用法：
  node <hyperframes skill>/scripts/plugin-cli.mjs 可用时：
  python3 test_templates.py [--index library/index.jsonl] [--out ~/.mmb/xiangdao-tests]

注意：会创建并修改测试项目，约需数分钟；不要指向真实交付目录。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SKILL = Path(__file__).resolve().parent.parent
CLI = os.environ.get("HYPERFRAMES_CLI", "npx hyperframes").split()
RES: dict[str, dict[str, Any]] = {}


def run(args: list[str], timeout: int = 240) -> tuple[int, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def res_flag(w: int | None, h: int | None) -> str:
    if not w or not h or w > h:
        return "landscape"
    return "square" if w == h else "portrait"


def check_snap(proj: Path, rec: dict[str, Any]) -> None:
    run(CLI + ["check", "--json", "--dir", str(proj)])
    d = proj / ".hyperframes/artifacts/checks"
    fs = sorted(d.glob("*.json"), key=os.path.getmtime) if d.exists() else []
    rep = json.loads(fs[-1].read_text(encoding="utf-8")) if fs else {}
    rec["check_ok"] = bool(rep.get("ok"))
    rec["lint_errors"] = (rep.get("lint") or {}).get("errorCount")
    rec["layout_errors"] = (rep.get("layout") or {}).get("errorCount")
    if rec["check_ok"]:
        run(CLI + ["snapshot", "--review", "--dir", str(proj)])
        rec["frames"] = len(list((proj / ".hyperframes/artifacts/snapshots").glob("*/*.png")))


def test_awesome(rec: dict[str, Any], out: Path) -> None:
    raw = Path(rec.get("path", ""))
    tdir = raw if raw.is_absolute() else SKILL / "library" / raw
    rec["spec_ok"] = bool((tdir / "prompt.md").exists())
    if not rec.get("usable"):
        rec["status"] = "提示词模板（仅提示词/演示页，照提示词重建）"
        return
    proj = out / rec["id"].replace("/", "-")
    if proj.exists():
        shutil.rmtree(proj)
    if run(CLI + ["init", str(proj), "--resolution", res_flag(rec.get("w"), rec.get("h")),
                  "--non-interactive", "--skip-skills"])[0] != 0:
        rec["status"] = "init 失败"
        return
    shutil.copy(tdir / "index.html", proj / "index.html")
    check_snap(proj, rec)
    rec["status"] = "源码直用 ok" if rec.get("check_ok") else "源码直用 check 失败（跑三步修复）"


def test_official(rec: dict[str, Any], out: Path) -> None:
    name = rec["id"].split("/", 1)[1]
    proj = out / rec["id"].replace("/", "-")
    if proj.exists():
        shutil.rmtree(proj)
    if run(CLI + ["init", str(proj), "--resolution", res_flag(rec.get("w"), rec.get("h")),
                  "--non-interactive", "--skip-skills"])[0] != 0:
        rec["status"] = "init 失败"
        return
    code, o = run(CLI + ["add", name, "--dir", str(proj), "--no-clipboard", "--json"])
    if code != 0 or not re.search(r'\{"ok".*', o, re.S):
        time.sleep(3)  # 注册表偶发超时，重试一次
        code, o = run(CLI + ["add", name, "--dir", str(proj), "--no-clipboard", "--json"])
    m = re.search(r'\{"ok".*', o, re.S)
    if code != 0 or not m:
        rec["status"] = "add 失败"
        return
    sn = json.loads(m.group(0))
    dur_match = re.search(r'data-duration="([\d.]+)"', sn.get("snippet", ""))
    dur = dur_match.group(1) if dur_match else "10"
    clip = (f'<div id="clip-{name}" class="clip" data-composition-id="{name}" '
            f'data-composition-src="compositions/{name}.html" data-start="0" '
            f'data-duration="{dur}" data-track-index="0" '
            f'data-width="{rec.get("w") or 1080}" data-height="{rec.get("h") or 1920}"></div>')
    idx = proj / "index.html"
    s = idx.read_text(encoding="utf-8")
    s = re.sub(r'(<div\s+id="root"[^>]*>)(.*?)(</div>\s*<script>)',
               lambda mm: mm.group(1) + "\n      " + clip + "\n    " + mm.group(3), s, count=1, flags=re.S)
    idx.write_text(s, encoding="utf-8")
    check_snap(proj, rec)
    rec["status"] = "官方 ok" if rec.get("check_ok") else "官方 check 失败"


def test_pickers(index: Path, out: Path) -> list[dict[str, Any]]:
    cases = [
        ("竖屏推广", ["awesome/app-promo", "awesome/short-reel", "awesome/instagram-story"],
         {"request": "15 秒竖屏推广", "prefill": {}, "aspect": "1080x1920", "duration": 15}),
        ("图表解释", ["awesome/kpi-dashboard", "awesome/trend-analysis", "awesome/video-essay"],
         {"request": "20 秒图表视频", "prefill": {}, "aspect": "1920x1080", "duration": 20}),
        ("动态文字", ["awesome/kinetic-title", "awesome/text-reveal", "awesome/channel-intro"],
         {"request": "10 秒片头", "prefill": {}, "aspect": "1920x1080", "duration": 10}),
    ]
    rows: list[dict[str, Any]] = []
    for name, cands, ctx in cases:
        d = out / "pickers" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "candidates.json").write_text(json.dumps(cands), encoding="utf-8")
        (d / "context.json").write_text(json.dumps(ctx, ensure_ascii=False), encoding="utf-8")
        code, _ = run([sys.executable, str(SKILL / "scripts/build_picker_hyperframes.py"),
                       "--index", str(index), "--candidates", str(d / "candidates.json"),
                       "--context", str(d / "context.json"), "--out", str(d / "picker.html"), "--no-open"], 60)
        rows.append({"case": name, "ok": code == 0 and (d / "picker.html").exists()})
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--index", default=str(SKILL / "library/index.jsonl"))
    ap.add_argument("--out", default=str(Path.home() / ".mmb/xiangdao-tests"))
    a = ap.parse_args()
    out = Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)
    with open(a.index, encoding="utf-8") as fh:
        recs = [json.loads(line) for line in fh if line.strip()]
    for i, rec in enumerate(recs, 1):
        rec = dict(rec)
        (test_awesome if rec["source"].startswith("awesome") or rec["source"] == "Make Money Buddy" else test_official)(rec, out)
        RES[str(rec["id"])] = rec
        print(f"[{i}/{len(recs)}] {rec['id']} -> {rec['status']}", flush=True)
    picks = test_pickers(Path(a.index), out)
    (out / "results.json").write_text(json.dumps({"templates": RES, "pickers": picks, "ran_at": time.strftime("%F %T")},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
    failed = [k for k, v in RES.items() if "失败" in v.get("status", "")]
    print(f"完成：{len(RES) - len(failed)}/{len(RES)} 符合预期；失败：{failed or '无'}")


if __name__ == "__main__":
    main()
