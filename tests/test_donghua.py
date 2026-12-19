"""动画门面（mmb-donghua）与动画·HyperFrames 版（mmb-donghua-hyperframes）的回归测试。

只走本地文件与子进程，不联网、不调用外部渲染器。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import REPO_ROOT
from copy_guard import assert_copy_clean, visible_text
from mmb import brain, deliverable, workbench

FACADE_DIR = REPO_ROOT / "skills" / "zhizuo" / "mmb-donghua"
HF_DIR = REPO_ROOT / "skills" / "zhizuo" / "mmb-donghua-hyperframes"


def test_门面不持模板且能启动读大脑(tmp_path: Path) -> None:
    assert not (FACADE_DIR / "library").exists(), "门面不持有模板库（ADR-0012）"
    assert not (FACADE_DIR / "scripts" / "build_picker.py").exists(), "门面不做选单页（ADR-0012）"

    brain.make_skeleton(tmp_path)
    done = subprocess.run(
        [sys.executable, str(FACADE_DIR / "scripts" / "donghua.py"), "--home", str(tmp_path), "--json", "--no-watch"],
        capture_output=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    data = json.loads(done.stdout)
    editions = {e["skill"]: e for e in data["editions"]}
    assert editions["mmb-donghua-hyperframes"]["available"] is True
    assert editions["mmb-donghua-cangshu"]["available"] is False
    assert editions["mmb-donghua-openfilm"]["available"] is False


def test_HyperFrames模板索引完整且零本机绝对路径() -> None:
    index_path = HF_DIR / "library" / "index.jsonl"
    recs = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(recs) == 38

    official = [r for r in recs if "HyperFrames" in str(r.get("source", ""))]
    usable = [r for r in recs if r.get("usable") is True]
    assert len(official) == 9
    assert len(usable) == 6

    for r in recs:
        raw = json.dumps(r, ensure_ascii=False)
        assert "/home/" not in raw, f"{r['id']} 残留开发机绝对路径"
        assert "prompt-motion-library" not in raw, f"{r['id']} 残留已废弃路径"
        assert r.get("poster"), f"{r['id']} 缺少缩略图"
        poster_file = HF_DIR / "library" / str(r["poster"])
        assert poster_file.is_file(), f"{r['id']} 随包缩略图不存在：{poster_file}"

    for r in usable:
        tpl_dir = HF_DIR / "library" / str(r["path"])
        assert (tpl_dir / "index.html").is_file(), f"{r['id']} 随包直用模板缺失：{tpl_dir}"


def test_HyperFrames选单页写入工作台且完全自包含(tmp_path: Path) -> None:
    ctx = tmp_path / "ctx.json"
    ctx.write_text(
        json.dumps(
            {
                "request": "做一条竖屏产品宣传动画",
                "content": "三步上手 Make Money Buddy",
                "brand": "MMB",
                "prefill": {"产品名": "Make Money Buddy", "主色": "#ff7a1a"},
                "aspect": "1080x1920",
                "duration": 15,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    single_out = tmp_path / "picker-single.html"
    done = subprocess.run(
        [
            sys.executable,
            str(HF_DIR / "scripts" / "build_picker_hyperframes.py"),
            "--candidates",
            "hyperframes/ai-chat-reveal,awesome/app-promo,awesome/short-reel,awesome/kpi-dashboard",
            "--context",
            str(ctx),
            "--home",
            str(tmp_path),
            "--deliverable",
            "--out",
            str(single_out),
        ],
        capture_output=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr

    grouped, complaints = workbench.scan(tmp_path)
    assert not complaints, complaints
    types = {g["类型"]: g for g in grouped}
    assert "选单页" in types
    item = types["选单页"]["项"][0]
    ver = item["版本"][0]
    assert ver["地址"].startswith("/d/mmb-donghua-hyperframes/")

    # 验证单文件副本与交付物入口均通过自包含校验，且包含选择协议标记
    single_html = single_out.read_text(encoding="utf-8")
    assert not deliverable.self_contained(single_html)
    assert "[MMB-动画·选择]" in single_html
    assert "onclick=" not in single_html
    assert 'class="dlv-bar"' in single_html and "data:font/woff2;base64," in single_html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in single_html
    style_text = single_html.split("<style>", 1)[1].split("</style>", 1)[0]
    for old in ("#0e0f12", "#17191f", "#ff7a1a"):
        assert old not in style_text
    text = visible_text(single_html)
    assert "HyperFrames" not in text and "苍述" not in text and "OpenFilm" not in text
    assert_copy_clean(text, "动画选单")


def test_模板库对会员的话术叫提示词模板_38条组成写清(tmp_path: Path) -> None:
    """38 条模板 = 15 条现成工程模板（MMB 自有 1 + 外部 14）+ 23 条提示词模板。

    提示词模板也是模板；选单页与索引笔记里不再出现「照 SPEC 重建」「仅 SPEC」这类内部说法。
    """
    index_path = HF_DIR / "library" / "index.jsonl"
    recs = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    official = [r for r in recs if "HyperFrames" in str(r.get("source", ""))]
    usable = [r for r in recs if r.get("usable") is True]
    prompt_templates = [r for r in recs if r not in official and r not in usable]
    assert len(official) + len(usable) == 15, "现成工程模板：官方 9 + MMB 自有 1 + 源码直用 5"
    assert len(prompt_templates) == 23, "提示词模板：带演示页 15 + 仅提示词 8"

    for r in recs:
        note = str(r.get("note", ""))
        assert "SPEC" not in note, f"{r['id']} 的笔记还带着内部说法：{note}"
        if r in prompt_templates:
            assert "提示词模板" in note, f"{r['id']} 的笔记要写明它是提示词模板：{note}"

    # 选单页 HTML：跑一遍真的生成脚本，看会员看到的字
    ctx = tmp_path / "ctx.json"
    ctx.write_text(json.dumps({"request": "做个动画", "content": "试试"}, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "picker.html"
    done = subprocess.run(
        [
            sys.executable,
            str(HF_DIR / "scripts" / "build_picker_hyperframes.py"),
            "--candidates",
            "hyperframes/ai-chat-reveal,awesome/app-promo,awesome/kpi-dashboard,awesome/instagram-story",
            "--context",
            str(ctx),
            "--home",
            str(tmp_path),
            "--out",
            str(out),
        ],
        capture_output=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    html = out.read_text(encoding="utf-8")
    assert "提示词模板" in html, "选单页要把这类模板叫「提示词模板」"
    assert "15 条现成工程模板" in html and "23 条提示词模板" in html, "选单页要写清 38 条模板的组成"
    assert "照 SPEC" not in html and "仅 SPEC" not in html and "SPEC 模板" not in html, "选单页不许再出现 SPEC 内部说法"

    # 随包缩略图上的字样也同步改名
    for svg in (HF_DIR / "library" / "thumbs").glob("*.svg"):
        assert "SPEC" not in svg.read_text(encoding="utf-8"), f"{svg.name} 上还写着 SPEC 模板"


def test_HyperFrames扫描拦下内部字样与空白页面(tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    good = project / "good.html"
    good.write_text('<!doctype html><html><body><div>标题</div></body></html>', encoding="utf-8")

    def scan() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(HF_DIR / "scripts" / "preflight_hyperframes.py"), "--scan", str(project)],
            capture_output=True,
            encoding="utf-8", errors="replace",
            check=False,
        )

    passed = scan()
    assert passed.returncode == 0, passed.stdout + passed.stderr
    assert "通过" in passed.stdout

    bad = project / "bad.html"
    bad.write_text('<!doctype html><html><body>SOURCE · v1.2 · 竖屏精编版</body></html>', encoding="utf-8")
    flagged = scan()
    assert flagged.returncode == 1, flagged.stdout + flagged.stderr
    for word in ("内部字样", "SOURCE", "版本号", "竖屏精编版"):
        assert word in flagged.stdout, f"没报出「{word}」：\n{flagged.stdout}"

    bad.write_text('<!doctype html><html><body><section></section></body></html>', encoding="utf-8")
    empty = scan()
    assert empty.returncode == 1, empty.stdout + empty.stderr
    assert "空白的" in empty.stdout and "空 <section>" in empty.stdout, empty.stdout


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="本机没有 FFmpeg")
def test_HyperFrames成片检查拦下空白首帧(tmp_path: Path) -> None:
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

    def check(video: Path) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(HF_DIR / "scripts" / "preflight_hyperframes.py"), "--check-video", str(video)],
            capture_output=True,
            encoding="utf-8", errors="replace",
            check=False,
        )

    flagged = check(blank)
    assert flagged.returncode == 1, flagged.stdout + flagged.stderr
    assert "第一帧是空白" in flagged.stdout, flagged.stdout
    passed = check(good)
    assert passed.returncode == 0, passed.stdout + passed.stderr


def test_HyperFrames环境自检与工作日志(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(HF_DIR / "scripts" / "preflight_hyperframes.py"), "--home", str(tmp_path), "--json", "--no-watch"],
        capture_output=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert set(report["checks"]) == {"node", "ffmpeg", "hyperframes", "cjk_fonts", "library"}
    assert report["checks"]["library"]["ok"] is True

    log_done = subprocess.run(
        [sys.executable, str(HF_DIR / "scripts" / "preflight_hyperframes.py"), "--home", str(tmp_path), "--log", "渲染了产品宣传片 15s"],
        capture_output=True,
        encoding="utf-8", errors="replace",
        check=False,
    )
    assert log_done.returncode == 0, log_done.stderr
    entries = brain.recent_log_entries(tmp_path, limit=5)
    assert any("动画·HyperFrames 版：渲染了产品宣传片 15s" in e for e in entries)
