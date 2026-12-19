"""动画·OpenFilm 版（mmb-donghua-openfilm）的独立回归测试。

只走本地文件与子进程，不联网、不调用 OpenFilm 渲染器（真渲染由 skill 自带的 selftest.py 单独跑）。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, c_locale_env, run_script, write_executable
from copy_guard import assert_copy_clean, visible_text
from mmb import brain, deliverable, workbench

OF_DIR = REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-openfilm"

# OpenFilm 版已下架、不随包发布：发版的测试快照里没有它，这组测试只在后台仓库里跑。
pytestmark = pytest.mark.skipif(not OF_DIR.exists(), reason="OpenFilm 版已下架，不随包发布；测试快照里没有它")
OTHER_EDITIONS = ("mmb-donghua-hyperframes", "mmb-donghua-cangshu")

STYLE_IDS = ("paper", "ink", "night", "sunrise", "studio")
LAYOUT_IDS = ("title", "points", "steps", "stat", "compare", "bars", "quote", "outro")

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def run(script: str, *args: str) -> subprocess.CompletedProcess[str]:
    # 脚本自己把 stdout 重配成了 UTF-8；这里也按 UTF-8 解，别用宿主 locale（Windows 上是 cp1252）。
    return subprocess.run(
        [sys.executable, str(OF_DIR / "scripts" / script), *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def make_wav(path: Path, seconds: float, rate: int = 16000) -> Path:
    """造一段合成配音（标准库 wave，不靠 ffmpeg）：静音，时长精确到帧。"""
    frames = int(round(seconds * rate))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(b"\x00\x00" * frames)
    return path


def make_mp4(path: Path, seconds: float, size: str = "64x36") -> Path:
    """造一段无声小视频当真人素材（要有 FFmpeg）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c=0x336699:s={size}:r=30:d={seconds}", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True,
        capture_output=True,
    )
    return path


def good_board(vo: Path) -> dict[str, Any]:
    """一份合规的分镜稿：两场、一条 6 秒配音、三行字幕。"""
    return {
        "meta": {"title": "测试片", "style": "paper", "width": 1080, "height": 1920, "fps": 30, "brand": "MMB"},
        "voice": [{"id": "vo1", "src": str(vo), "at": 0.0}],
        "scenes": [
            {"id": "s1", "layout": "title", "start": 0.0, "end": 2.0, "title": "三步装好 MMB", "subtitle": "复制一段话就够了"},
            {
                "id": "s2",
                "layout": "points",
                "start": 2.0,
                "end": 6.0,
                "title": "装完能做什么",
                "items": [
                    {"at": 2.6, "icon": "video", "heading": "做短视频", "body": "从选题到成片"},
                    {"at": 3.6, "icon": "chart-up", "heading": "找灵感", "body": "模板与提示词"},
                ],
            },
        ],
        "captions": [
            {"start": 0.3, "end": 1.8, "text": "三步装好 MMB"},
            {"start": 2.2, "end": 3.9, "text": "装完直接说你想做什么"},
            {"start": 4.1, "end": 5.8, "text": "短视频、文案、灵感都有"},
        ],
    }


@pytest.fixture
def board(tmp_path: Path) -> Path:
    vo = make_wav(tmp_path / "raw" / "vo1.wav", 6.0)
    path = tmp_path / "board.json"
    path.write_text(json.dumps(good_board(vo), ensure_ascii=False), encoding="utf-8")
    return path


def test_OpenFilm版完全独立不引用其他动画版本() -> None:
    for py in (OF_DIR / "scripts").glob("*.py"):
        text = py.read_text(encoding="utf-8")
        for other in OTHER_EDITIONS:
            assert other not in text, f"{py.name} 提到了 {other}——三个版本互不借文件"
    # 另两个版本的脚本也不提到本版本（它们各自的测试已守，这里再钉一次全貌）
    for other in OTHER_EDITIONS:
        for py in (REPO_ROOT / "skills" / "zhizuo" / other / "scripts").glob("*.py"):
            assert "mmb-donghua-openfilm" not in py.read_text(encoding="utf-8"), py.name


def test_OpenFilm版选单页写入工作台且自包含(tmp_path: Path) -> None:
    ctx = tmp_path / "ctx.json"
    ctx.write_text(
        json.dumps({"request": "把逐字稿做成带配音字幕的口播动效长片", "brand": "MMB 知识局", "recommended": "paper"}, ensure_ascii=False),
        encoding="utf-8",
    )
    single = tmp_path / "openfilm-picker.html"
    done = run("build_picker_openfilm.py", "--context", str(ctx), "--home", str(tmp_path), "--deliverable", "--out", str(single))
    assert done.returncode == 0, done.stderr
    grouped, complaints = workbench.scan(tmp_path)
    assert not complaints, complaints
    types = {g["类型"]: g for g in grouped}
    assert "选单页" in types
    assert types["选单页"]["项"][0]["版本"][0]["地址"].startswith("/d/mmb-donghua-openfilm/")

    html = single.read_text(encoding="utf-8")
    assert not deliverable.self_contained(html)
    assert "[MMB-动画·长片]" in html
    assert "onclick=" not in html
    for style in STYLE_IDS:
        assert style in html, f"选单页没摆出风格 {style}"
    assert 'class="dlv-bar"' in html and "data:font/woff2;base64," in html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in html
    for old in ("#0e1015", "#171a22", "#e07a3f"):
        assert old not in html
    text = visible_text(html)
    assert "OpenFilm" not in text and "苍述" not in text and "HyperFrames" not in text
    assert_copy_clean(text, "动画选单")


def test_OpenFilm版board_check拦截违规(tmp_path: Path) -> None:
    short_vo = make_wav(tmp_path / "raw" / "short.wav", 2.0)
    bad: dict[str, Any] = good_board(short_vo)
    bad["meta"].update(style="no-such-style", height=1080)
    bad["voice"].append({"id": "vo2", "src": str(short_vo), "at": 1.0})  # 与第一条配音叠在一起：同轨放不下
    bad["scenes"] = [
        {"id": "s1", "layout": "nope", "start": 0.0, "end": 2.0, "title": "版式不存在"},
        {
            "id": "s2",
            "layout": "points",
            "start": 2.4,
            "end": 40.0,
            "title": "留了缝又太长",
            "items": [{"at": 50.0, "icon": "no-icon", "heading": f"第 {n} 拍"} for n in range(1, 7)],
        },
    ]
    bad["captions"] = [
        {"start": 3.0, "end": 70.0, "text": "字幕跑到了片外"},
        {"start": 3.0, "end": 4.0, "text": "跟上一行重叠"},
    ]
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    r_bad = run("board_check.py", str(bad_path), "--json")
    assert r_bad.returncode == 1, r_bad.stdout + r_bad.stderr
    joined = "\n".join(json.loads(r_bad.stdout)["must_fix"])
    for word in ("style", "1080×1920", "layout", "缝", "37.6s", "no-icon", "不在场次", "片尾之外", "重叠", "配音片段重叠", "配音"):
        assert word in joined, f"没报出「{word}」：\n{joined}"


def test_OpenFilm版board_check通过合规分镜稿并抽出画面文字(board: Path) -> None:
    done = run("board_check.py", str(board), "--extract-text")
    assert done.returncode == 0, done.stdout + done.stderr
    assert "必须改 0 条" in done.stdout
    assert "[片名] 测试片" in done.stdout
    assert "[字幕1] 三步装好 MMB" in done.stdout
    assert "做短视频" in done.stdout


def test_OpenFilm版board_check拦下画面里的内部字样(board: Path, tmp_path: Path) -> None:
    import json as json_mod

    data = json_mod.loads(board.read_text(encoding="utf-8"))
    data["scenes"][0]["title"] = "SOURCE · v1.2 · 竖屏精编版 · 提示词：别念这一行"
    data["captions"][0]["text"] = "YOUR BRIEF: 把这句话念出来"
    bad = tmp_path / "internal.json"
    bad.write_text(json_mod.dumps(data, ensure_ascii=False), encoding="utf-8")

    done = run("board_check.py", str(bad), "--json")
    assert done.returncode == 1, done.stdout + done.stderr
    joined = "\n".join(json_mod.loads(done.stdout)["must_fix"])
    for word in ("内部字样", "SOURCE", "版本号", "竖屏精编版", "YOUR BRIEF", "提示词原句"):
        assert word in joined, f"没报出「{word}」：\n{joined}"


def test_OpenFilm版film_check拦下内部字样与空白页面(board: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    assert run("build_film.py", str(board), "--out", str(project)).returncode == 0

    page = project / "pages" / "s1.html"
    source = page.read_text(encoding="utf-8")
    page.write_text(source.replace("三步装好 MMB", "SOURCE · v1.2"), encoding="utf-8")
    flagged = run("film_check.py", str(project), "--no-smoke")
    assert flagged.returncode == 1, flagged.stdout + flagged.stderr
    assert "内部字样" in flagged.stdout, flagged.stdout

    page.write_text(source, encoding="utf-8")
    blank = project / "pages" / "s2.html"
    blank.write_text(
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"></head>'
        '<body><script>window.film = { duration: 2, frame(t) { return t; } };</script></body></html>',
        encoding="utf-8",
    )
    empty = run("film_check.py", str(project), "--no-smoke")
    assert empty.returncode == 1, empty.stdout + empty.stderr
    assert "空白的" in empty.stdout, empty.stdout


def test_OpenFilm版build_film生成合规工程并通过film_check(board: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    done = run("build_film.py", str(board), "--out", str(project))
    assert done.returncode == 0, done.stdout + done.stderr

    film = (project / "film.html").read_text(encoding="utf-8")
    assert 'content="width=1080, height=1920"' in film
    assert (project / "pages" / "s1.html").is_file()
    assert (project / "pages" / "s2.html").is_file()
    assert (project / "captions" / "captions.vtt").is_file()
    assert (project / "assets" / "vo" / "vo1.wav").is_file(), "配音要复制进工程，工程才自包含"

    page = (project / "pages" / "s2.html").read_text(encoding="utf-8")
    assert "window.film" in page and "frame(t)" in page and "duration" in page
    assert "@keyframes" not in page and "transition" not in page, "页面只能由 frame(t) 驱动"

    title_page = (project / "pages" / "s1.html").read_text(encoding="utf-8")
    assert '<div class="head">' in title_page, "标题要包进 .head，left/top 定位才生效（否则贴左上角）"

    vtt = (project / "captions" / "captions.vtt").read_text(encoding="utf-8")
    assert vtt.startswith("WEBVTT")
    assert "三步装好 MMB" in vtt
    assert "装完直接说你想做什么" in vtt
    assert "00:00:04.100 --> 00:00:05.800 line:" in vtt  # 字幕行按影片的秒计，并写明摆在屏幕的什么位置

    checked = run("film_check.py", str(project))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "通过" in checked.stdout


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机没有 FFmpeg，造不出视频素材")
def test_OpenFilm版真人素材短于片子时拆成正倒放且不出声(tmp_path: Path) -> None:
    vo = make_wav(tmp_path / "raw" / "vo1.wav", 6.0)
    pip = make_mp4(tmp_path / "raw" / "koubo.mp4", 1.5)
    sfx = make_wav(tmp_path / "raw" / "pop.wav", 0.3)
    bgm = make_wav(tmp_path / "raw" / "bgm.wav", 2.0)
    data = good_board(vo)
    data["pip"] = {"src": str(pip), "pos": "rt"}
    data["bgm"] = {"src": str(bgm), "volume": 0.16}
    data["sfx"] = [{"src": str(sfx), "at": 2.6, "volume": 0.6}, {"src": str(sfx), "at": 3.6, "volume": 0.6}]
    data["scenes"][1]["pip_pos"] = "rb"
    path = tmp_path / "board.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    project = tmp_path / "project"
    done = run("build_film.py", str(path), "--out", str(project))
    assert done.returncode == 0, done.stdout + done.stderr
    film = (project / "film.html").read_text(encoding="utf-8")
    # 真人素材只有 1.5s：两场（2s + 4s）各自正放/倒放交替撑满，共 5 段，同一轨首尾相接，全程不出声
    assert film.count("<video") == 5
    assert film.count(" reverse") == 2
    assert film.count("<audio") == 7  # 一条配音 + 两个音效 + 垫乐均分成 4 段
    assert film.count("muted") == 5, "真人素材只当画面用，全程不出声"
    assert "pip-move-" in film, "第二场换了小窗位置，要有平移过去的动画"

    checked = run("film_check.py", str(project))
    assert checked.returncode == 0, checked.stdout + checked.stderr


def test_OpenFilm版film_check抓得出坏工程且自测能变红(board: Path, tmp_path: Path) -> None:
    project = tmp_path / "broken"
    assert run("build_film.py", str(board), "--out", str(project)).returncode == 0
    film_path = project / "film.html"
    # 弄坏四处：场景轨留一条 0.2s 的缝、页面里塞进 CSS 动画、字幕多出一行落在片尾之外、
    # 另一页的脚本引用了数据里没有的键（静态语法查不出，只有真跑才暴露）
    film = film_path.read_text(encoding="utf-8")
    at_second = film.index("<section", film.index("<section") + 1)  # 第二条轨 = 场景
    head, tail = film[:at_second], film[at_second:]
    tail = tail.replace('at="2"', 'at="2.2"', 1)
    film_path.write_text(head + tail, encoding="utf-8")
    assert 'at="2.2"' in film_path.read_text(encoding="utf-8"), "测试没改到第二个场景的起点"
    page_path = project / "pages" / "s1.html"
    page_path.write_text(page_path.read_text(encoding="utf-8").replace("</style>", "@keyframes x { to { opacity: 0 } }\n</style>"), encoding="utf-8")
    page2_path = project / "pages" / "s2.html"
    page2_path.write_text(page2_path.read_text(encoding="utf-8").replace("pick(D.spots", "pick(D.counts"), encoding="utf-8")
    vtt_path = project / "captions" / "captions.vtt"
    vtt_path.write_text(vtt_path.read_text(encoding="utf-8") + "\n00:00:08.000 --> 00:00:09.000\n片尾之外的一行\n", encoding="utf-8")

    done = run("film_check.py", str(project))
    assert done.returncode == 1, done.stdout
    assert "空隙" in done.stdout
    assert "@keyframes" in done.stdout
    assert "片尾之外" in done.stdout
    if shutil.which("node"):
        assert "跑不起来" in done.stdout, "脚本引用了数据里没有的键——要靠真跑一遍才报得出来"

    # 检查器自己也要被证伪：每个坏样例都得真的变红
    selftest = run("film_check.py", "--selftest")
    assert selftest.returncode == 0, selftest.stdout + selftest.stderr
    assert "全部" in selftest.stdout and "变红" in selftest.stdout


def test_OpenFilm版终检判定巡检日志只认结论行不认退出码(tmp_path: Path) -> None:
    def judge(log: str, seconds: float) -> subprocess.CompletedProcess[str]:
        path = tmp_path / "look.log"
        path.write_text(log, encoding="utf-8")
        return run("final_check.py", "--judge-log", str(path), "--duration", str(seconds))

    passed_line = "✓ every frame watched at 30 fps: no white flash, jumping frame, still picture or black"
    good = f"  watching every frame (0s–6s)…\n{passed_line}\n"
    assert judge(good, 6.0).returncode == 0
    # 巡检发现问题时报的是「!」提示行，不是 ✗：只认 ✗ 会把跳变帧当成通过
    bad_jump = "  watching every frame (0s–6s)…\n! jumping frame at 3s: frame unlike those on both sides\n"
    r = judge(bad_jump, 6.0)
    assert r.returncode == 1 and "jumping" in r.stdout
    bad_error = "  watching every frame (0s–6s)…\n✗ the browser closed itself\n"
    r = judge(bad_error, 6.0)
    assert r.returncode == 1 and "没走完" in r.stdout
    # 巡的是别的片：结论行再漂亮也不算
    other = f"  watching every frame (0s–866.5s)…\n{passed_line}\n"
    r = judge(other, 6.0)
    assert r.returncode == 1 and "不是这条片" in r.stdout
    # 没写巡了多长：没法确认巡的是这条
    r = judge(passed_line + "\n", 6.0)
    assert r.returncode == 1 and "片长" in r.stdout


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机没有 FFmpeg")
def test_OpenFilm版终检量得出规格并拦下时长不符与近黑帧(tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=4",  # 有内容的画面：空白帧检查不会误伤
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
            "-af", "volume=7.8dB",  # 这条正弦波调到约 -14 LUFS，落在交付响度里
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip),
        ],
        check=True,
        capture_output=True,
    )
    ok = run("final_check.py", str(clip), "--expect", "1080x1920@30x4.0", "--json")
    assert ok.returncode == 0, ok.stdout + ok.stderr
    report = json.loads(ok.stdout)
    assert report["ok"] is True
    assert report["has_audio"] is True
    assert report["black_frames"] == 0

    # 时长对不上就要报
    short = run("final_check.py", str(clip), "--expect", "1080x1920@30x9.0", "--json")
    assert short.returncode == 1
    assert any("时长" in line for line in json.loads(short.stdout)["problems"])

    black = tmp_path / "black.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:s=1080x1920:r=30:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(black)],
        check=True,
        capture_output=True,
    )
    dark = run("final_check.py", str(black), "--json")
    assert dark.returncode == 1
    assert json.loads(dark.stdout)["black_frames"] > 0


@pytest.mark.skipif(not HAS_FFMPEG, reason="本机没有 FFmpeg")
def test_OpenFilm版终检拦下空白首帧(tmp_path: Path) -> None:
    blank = tmp_path / "blank.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=white:s=1080x1920:r=30:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(blank)],
        check=True,
        capture_output=True,
    )

    done = run("final_check.py", str(blank), "--json")
    assert done.returncode == 1, done.stdout + done.stderr
    report = json.loads(done.stdout)
    assert report["first_frame_blank"] is True, report
    assert report["blank_frames"] > 0, report
    assert any("第一帧是空白" in line for line in report["problems"]), report["problems"]


def test_OpenFilm版环境自检与工作日志(tmp_path: Path) -> None:
    done = run("preflight_openfilm.py", "--home", str(tmp_path), "--json", "--no-watch")
    assert done.returncode == 0, done.stderr
    report = json.loads(done.stdout)
    assert set(report["checks"]) == {"node", "ffmpeg", "openfilm", "cjk_fonts"}
    for item in report["checks"].values():
        assert {"ok", "status", "detail", "fix"} <= set(item), item

    log_done = run("preflight_openfilm.py", "--home", str(tmp_path), "--log", "渲染了口播动效长片 12s")
    assert log_done.returncode == 0, log_done.stderr
    entries = brain.recent_log_entries(tmp_path, limit=5)
    assert any("动画·OpenFilm 版：渲染了口播动效长片 12s" in e for e in entries)


def test_OpenFilm版一键自测的组装链路走得通(tmp_path: Path) -> None:
    done = run("selftest.py", "--out", str(tmp_path / "selftest"), "--no-render")
    assert done.returncode == 0, done.stdout + done.stderr
    project = tmp_path / "selftest" / "project"
    assert (project / "film.html").is_file()
    pages = sorted((project / "pages").glob("*.html"))
    assert len(pages) >= 6, "示例片要把 8 种版式都摆一遍"
    assert "通过" in done.stdout


# ---- Windows 上系统代码页不是 UTF-8：子进程的输出与输入都要按 UTF-8 处理 ----

FAKE_NODE = """
    import json
    import sys

    raw = sys.stdin.buffer.read()
    try:
        text = raw.decode("utf-8")
        json.loads(text)
    except Exception:
        sys.stdout.write(json.dumps({"ok": False, "error": "stdin is not utf-8 JSON"}))
        raise SystemExit(1)
    if not any(ord(ch) > 127 for ch in text):
        sys.stdout.write(json.dumps({"ok": False, "error": "stdin lost its Chinese text"}))
        raise SystemExit(1)
    sys.stdout.write(json.dumps({"ok": True}))
"""

FAKE_FFPROBE = """
    import json

    print(json.dumps({
        "streams": [
            {"codec_type": "video", "width": 1080, "height": 1920, "r_frame_rate": "30/1"},
            {"codec_type": "audio"},
        ],
        "format": {"duration": "6.0"},
    }))
"""

FAKE_FFMPEG = """
    import sys

    args = sys.argv[1:]
    if "ebur128=framelog=quiet:peak=true" in args:
        sys.stderr.write("I: -14.0 LUFS\\nPeak: -2.0 dBFS\\n")
        sys.exit(0)
    if "blackframe=amount=85:threshold=24" in args:
        sys.exit(0)
    if "rawvideo" in args:  # 空白帧扫描：吐一帧有对比的灰度，不算空白
        sys.stdout.buffer.write(bytes([0, 255] * (64 * 36)))
        sys.exit(0)
    if args:  # 抽帧拼图：只要在输出位置留下一个文件
        with open(args[-1], "wb") as out:
            out.write(b"fake-jpeg")
    sys.exit(0)
"""

FAKE_NPX = """
    import sys

    log = (
        "  watching every frame (0s\\u20136s)\\u2026\\n"
        "\\u2713 every frame watched at 30 fps: no white flash, jumping frame, still picture or black\\n"
    )
    sys.stdout.buffer.write(log.encode("utf-8"))
"""

needs_fake_tools = pytest.mark.skipif(sys.platform == "win32", reason="假工具靠 shebang 运行，Windows 上这样冒充不了 ffmpeg / node")


@needs_fake_tools
def test_OpenFilm版页面冒烟拿到的是合法UTF8的JSON(board: Path, ascii_tmp: Path) -> None:
    project = ascii_tmp / "project"
    assert run("build_film.py", str(board), "--out", str(project)).returncode == 0
    write_executable(ascii_tmp / "bin" / "node", FAKE_NODE)

    done = subprocess.run(
        [sys.executable, str(OF_DIR / "scripts" / "film_check.py"), str(project)],
        capture_output=True,
        env=c_locale_env(ascii_tmp / "bin"),
        check=False,
    )
    output = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
    assert done.returncode == 0, output
    assert "跑不起来" not in output, output


@needs_fake_tools
def test_OpenFilm版终检在非UTF8环境下认出巡检结论行(board: Path, ascii_tmp: Path) -> None:
    project = ascii_tmp / "project"
    assert run("build_film.py", str(board), "--out", str(project)).returncode == 0
    (project / f"{project.name}.mp4").write_bytes(b"not-a-real-mp4")
    fake_bin = ascii_tmp / "bin"
    write_executable(fake_bin / "ffprobe", FAKE_FFPROBE)
    write_executable(fake_bin / "ffmpeg", FAKE_FFMPEG)
    write_executable(fake_bin / "npx", FAKE_NPX)

    done = subprocess.run(
        [sys.executable, str(OF_DIR / "scripts" / "final_check.py"), "--project", str(project), "--look-full"],
        capture_output=True,
        env=c_locale_env(fake_bin),
        check=False,
    )
    output = done.stdout.decode("utf-8", "replace") + done.stderr.decode("utf-8", "replace")
    assert done.returncode == 0, output
    assert "逐帧巡检通过" in output, output


def test_OpenFilm版预检先问npm缓存_拿不到再按系统兜底(tmp_path: Path) -> None:
    candidates = run_script(OF_DIR / "scripts" / "preflight_openfilm.py")["npx_cache_dirs"]

    asked = candidates("linux", {}, tmp_path, "NPM 缓存")
    assert asked == (Path("NPM 缓存") / "_npx",)
    linux = candidates("linux", {}, tmp_path, None)
    assert linux == (tmp_path / ".npm" / "_npx",)
    windows = candidates("win32", {"LOCALAPPDATA": "C:/Users/会员/AppData/Local"}, tmp_path, None)
    assert windows == (Path("C:/Users/会员/AppData/Local") / "npm-cache" / "_npx", tmp_path / ".npm" / "_npx")
