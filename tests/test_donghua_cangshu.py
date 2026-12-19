"""动画·苍述版（mmb-donghua-cangshu）的独立回归测试。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import REPO_ROOT, c_locale_env, run_script
from copy_guard import assert_copy_clean, visible_text
from mmb import brain, deliverable, workbench

CS_DIR = REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-cangshu"

# 苍述版已下架、不随包发布：发版的测试快照里没有它，这组测试只在后台仓库里跑。
pytestmark = pytest.mark.skipif(not CS_DIR.exists(), reason="苍述版已下架，不随包发布；测试快照里没有它")


def test_苍述版完全独立不引用其他动画版本() -> None:
    for py in (CS_DIR / "scripts").glob("*.py"):
        text = py.read_text(encoding="utf-8")
        assert "mmb-donghua-hyperframes" not in text
        assert "mmb-donghua-openfilm" not in text


def test_苍述版选单页写入工作台且自包含(tmp_path: Path) -> None:
    ctx = tmp_path / "ctx.json"
    ctx.write_text(json.dumps({"request": "3:4 知识口播穿插图形段", "brand": "MMB 知识局", "recommended": "dark"}, ensure_ascii=False), encoding="utf-8")
    single = tmp_path / "cangshu-picker.html"
    done = subprocess.run(
        [
            sys.executable,
            str(CS_DIR / "scripts" / "cangshu_build_picker.py"),
            "--context", str(ctx),
            "--home", str(tmp_path),
            "--deliverable",
            "--out", str(single),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    grouped, complaints = workbench.scan(tmp_path)
    assert not complaints, complaints
    types = {g["类型"]: g for g in grouped}
    assert "选单页" in types
    assert types["选单页"]["项"][0]["版本"][0]["地址"].startswith("/d/mmb-donghua-cangshu/")

    html = single.read_text(encoding="utf-8")
    assert not deliverable.self_contained(html)
    assert "[MMB-动画·画风]" in html
    assert "onclick=" not in html
    assert 'class="dlv-bar"' in html and "data:font/woff2;base64," in html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in html
    for old in ("#0e1015", "#171a22", "#38bdf8"):
        assert old not in html
    text = visible_text(html)
    assert "苍述" not in text and "OpenFilm" not in text and "HyperFrames" not in text
    assert_copy_clean(text, "动画选单")


def test_苍述版plan_check拦截违规与抽出画面文字(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text(
        json.dumps(
            {
                "meta": {"title": "测试", "style": "dark", "width": 1080, "height": 1440},
                "segments": [
                    {"id": "s1", "world": "person", "start": 0, "end": 3, "overlay": {"pill": "禁止胶囊"}},
                    {"id": "s2", "world": "graphic", "start": 3, "end": 30, "layout": "chain"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    r_bad = subprocess.run([sys.executable, str(CS_DIR / "scripts" / "plan_check.py"), str(bad), "--json"], capture_output=True, encoding="utf-8", errors="replace")
    assert r_bad.returncode == 1
    out_bad = json.loads(r_bad.stdout)
    assert any("pill" in x for x in out_bad["must_fix"])
    assert any(">20s" in x for x in out_bad["must_fix"])

    good = tmp_path / "good.json"
    good.write_text(
        json.dumps(
            {
                "meta": {"title": "合规测试", "style": "wall", "brand": "MMB", "wall": True, "width": 1080, "height": 1440},
                "segments": [
                    {"id": "s1", "world": "person", "start": 0, "end": 3.5, "overlay": {"bigText": {"main": "先看结构"}}},
                    {"id": "s2", "world": "graphic", "start": 3.5, "end": 10.0, "layout": "chain", "title": "三步链", "items": [{"heading": "第一步"}]},
                ],
                "captions": [{"start": 0.2, "end": 3.0, "text": "先看[核心结构]"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    r_good = subprocess.run([sys.executable, str(CS_DIR / "scripts" / "plan_check.py"), str(good), "--json"], capture_output=True, encoding="utf-8", errors="replace")
    assert r_good.returncode == 0
    out_good = json.loads(r_good.stdout)
    assert out_good["ok"] is True
    assert any("先看核心结构" in t for t in out_good["texts"])


def test_苍述版plan_check拦下画面里的内部字样(tmp_path: Path) -> None:
    bad = tmp_path / "internal.json"
    bad.write_text(
        json.dumps(
            {
                "meta": {"title": "SOURCE · v1.2", "style": "dark", "width": 1080, "height": 1440},
                "segments": [
                    {"id": "s1", "world": "person", "start": 0, "end": 3, "overlay": {"bigText": {"main": "YOUR BRIEF"}}},
                    {"id": "s2", "world": "graphic", "start": 3, "end": 8, "layout": "chain", "title": "竖屏精编版"},
                ],
                "captions": [{"start": 0.2, "end": 2.8, "text": "提示词：把这句话念出来"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, str(CS_DIR / "scripts" / "plan_check.py"), str(bad), "--json"], capture_output=True, encoding="utf-8", errors="replace")
    assert done.returncode == 1, done.stdout + done.stderr
    joined = "\n".join(json.loads(done.stdout)["must_fix"])
    for word in ("内部字样", "SOURCE", "版本号", "YOUR BRIEF", "竖屏精编版", "提示词原句"):
        assert word in joined, f"没报出「{word}」：\n{joined}"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="本机没有 FFmpeg")
def test_苍述版空白帧检查拦下空白首帧(tmp_path: Path) -> None:
    blank = tmp_path / "blank.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=white:s=360x480:r=30:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(blank)],
        check=True,
        capture_output=True,
    )
    good = tmp_path / "good.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=s=360x480:r=30:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(good)],
        check=True,
        capture_output=True,
    )

    module = run_script(CS_DIR / "scripts" / "render_cangshu.py")
    problems = module["blank_frame_problems"](blank, 30.0)
    assert any("第一帧是空白" in item for item in problems), problems
    assert module["blank_frame_problems"](good, 30.0) == []


def test_苍述版环境自检与工作日志(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(CS_DIR / "scripts" / "cangshu_preflight.py"), "--home", str(tmp_path), "--json", "--no-watch"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert set(report["checks"]) == {"ffmpeg", "browser", "cjk_fonts"}

    log_done = subprocess.run(
        [sys.executable, str(CS_DIR / "scripts" / "cangshu_preflight.py"), "--home", str(tmp_path), "--log", "渲染了 3:4 知识片 12s"],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert log_done.returncode == 0, log_done.stderr
    entries = brain.recent_log_entries(tmp_path, limit=5)
    assert any("动画·苍述版：渲染了 3:4 知识片 12s" in e for e in entries)


def test_苍述版Windows浏览器候选包含Chrome与Edge的常见位置() -> None:
    candidates = run_script(CS_DIR / "scripts" / "cangshu_preflight.py")["browser_candidates"]("win32", {
        "PROGRAMFILES": "C:\\Program Files",
        "PROGRAMFILES(X86)": "C:\\Program Files (x86)",
        "LOCALAPPDATA": "C:\\Users\\会员\\AppData\\Local",
    })
    for where in (
        "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
        "C:\\Users\\会员\\AppData\\Local\\Google\\Chrome\\Application\\chrome.exe",
        "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
        "C:\\Users\\会员\\AppData\\Local\\Microsoft\\Edge\\Application\\msedge.exe",
    ):
        assert where in candidates, f"Windows 上没去 {where} 找浏览器：{candidates}"


@pytest.mark.skipif(sys.platform == "win32", reason="这个测试靠 C locale 模拟非 UTF-8 的系统代码页")
def test_苍述版子进程输出按UTF8解码(ascii_tmp: Path) -> None:
    harness = ascii_tmp / "harness.py"
    harness.write_text(
        "import json\n"
        "import sys\n"
        f"sys.path.insert(0, {str(CS_DIR / 'scripts')!r})\n"
        "import render_cangshu\n"
        "code = \"import sys; sys.stderr.buffer.write('\\\\u2713 boom'.encode('utf-8')); sys.exit(1)\"\n"
        "try:\n"
        "    render_cangshu.run_cmd([sys.executable, '-c', code], '测试')\n"
        "except RuntimeError as error:\n"
        "    sys.stdout.buffer.write(json.dumps({'ok': '\\u2713' in str(error)}).encode('utf-8'))\n"
        "except Exception as error:\n"
        "    sys.stdout.buffer.write(json.dumps({'ok': False, 'error': type(error).__name__}).encode('utf-8'))\n",
        encoding="utf-8",
    )

    done = subprocess.run([sys.executable, str(harness)], capture_output=True, env=c_locale_env(), check=False)

    output = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
    assert json.loads(done.stdout.decode("utf-8", "replace")) == {"ok": True}, output
