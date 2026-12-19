"""海报：为活动与嘉宾做 3:4 竖版宣传海报——抽候选帧、联系单、统一系列排版、浏览器截图出 PNG、
文字可编辑的排版源文件、海报清单、改文案不重做。只测对外行为——运行启动脚本后看到什么、
工程与交付物目录里出现了什么、PNG 量出来是多大（断行、字号这些纯函数直接测）。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude。启动脚本开头会顺手查一次更新，测试里先把
「今天查过了」的记录写好，再封住 git 的网络传输。出图只开 file:// 的本地页面，不发网络请求。

样本素材用 ffmpeg 现场合成（纯色照片、三个纯色镜头接起来的竖屏片），不依赖任何真实图片、真实视频。
真浏览器的出图测试在没有 Chrome / Edge 的机器上跳过。
"""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import REPO_ROOT, RunResult, run_python
from copy_guard import assert_copy_clean, visible_text

from mmb import brain as brain_mod
from mmb import deliverable, haibao, workbench

SCRIPT = REPO_ROOT / "skills" / "yunying" / "mmb-haibao" / "scripts" / "haibao.py"
SKILL = "mmb-haibao"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
HAS_BROWSER = haibao.find_browser() is not None
needs = pytest.mark.skipif(not (HAS_FFMPEG and HAS_BROWSER), reason="这台机器没有 ffmpeg 或没有能出图的浏览器（Chrome / Edge）")
ffmpeg_only = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")

NAME = "王杰"
ROLE = "智子 Agent 联合创始人"
FACTS = "《AI Agent 实操指南》作者,微软 AI 咨询专家,浙大入库 AI 讲师"
POINT = "用 Agent 重写组织的协作和交付。"


@pytest.fixture
def poster(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的海报启动脚本：poster("env")。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def initialize(home: Path) -> None:
    """造一个已经初始化过的大脑：画像 + 账号档案（品牌名、专名表、禁用词）。"""
    root = home / BRAIN
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-12\"\n---\n\n# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天\n",
        encoding="utf-8",
    )
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"讲 AI 怎么帮开小店的省力气\"\n更新: \"2026-12-12\"\n---\n\n"
        "# 账号档案\n\n## 专名表\n\n- WorkBuddy：别写成 Workbody\n\n## 禁用词\n\n- 最强\n\n"
        "## 时间线\n\n- 2026-12-12 首次使用，十问初始化完成。\n",
        encoding="utf-8",
    )


def make_photo(target: Path, width: int = 720, height: int = 960) -> Path:
    """现场合成一张纯色照片（PNG/JPEG 由后缀决定）。"""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=0x335577:s={width}x{height}:r=1:d=1", "-frames:v", "1", str(target)],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return target


def make_sample(target: Path) -> Path:
    """现场合成一条竖屏视频：红、绿、蓝三个纯色镜头接起来，共 8 秒。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=540x960:r=12:d=3",
            "-f", "lavfi", "-i", "color=c=green:s=540x960:r=12:d=3",
            "-f", "lavfi", "-i", "color=c=blue:s=540x960:r=12:d=2",
            "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0,format=yuv420p", str(target),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return target


def png_size(path: Path) -> tuple[int, int]:
    """读 PNG 的文件头量尺寸（测试自己读，不借实现里的函数）。"""
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} 不是 PNG"
    return struct.unpack(">II", head[16:24])


def snapshot(folder: Path) -> dict[str, bytes]:
    return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def read_manifest(folder: Path) -> dict[str, object]:
    data = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def poster_entries(folder: Path) -> list[dict[str, object]]:
    """海报页清单里的「海报」一栏。"""
    entries = read_manifest(folder).get("海报")
    assert isinstance(entries, list) and entries, read_manifest(folder)
    for entry in entries:
        assert isinstance(entry, dict), entry
    return entries


# ---- 名字/标题怎么排（纯函数：输进去一行字，出来几行、多大） ----


def test_姓名_一行放得下就用基准字号() -> None:
    lines, size = haibao.fit_title(NAME, width=936, base=104)

    assert lines == [NAME]
    assert size == 104


def test_太长的标题_每一行都不出安全区() -> None:
    for text in ("伪 AI 时代|新利润从哪来", "一个特别特别特别特别特别长的活动标题谁来管一管它会不会溢出"):
        lines, size = haibao.fit_title(text, width=936, base=88)
        assert "".join(lines).replace("|", "") == text.replace("|", "")
        for line in lines:
            assert haibao.text_width(line, size) <= 936, (line, size)


def test_观点太长_缩到两行以内() -> None:
    lines, size = haibao.fit_block("如果 AI 只被装进旧流程，它不会自动长出利润；真正的机会是用 Agent 重写组织的协作和交付。", width=936, base=30, max_lines=2)

    assert len(lines) <= 2, lines
    assert size <= 30


def test_硬成绩不在_2到3_项_只提醒不改字() -> None:
    assert haibao.fact_note(("一", "二")) == ""
    assert haibao.fact_note(("一", "二", "三")) == ""
    assert "1 项" in haibao.fact_note(("一",))
    assert "4 项" in haibao.fact_note(("一", "二", "三", "四"))


# ---- 不带参数 / env ----


def test_大脑还没初始化_请会员先运行采访(home: Path, poster: Callable[..., RunResult]) -> None:
    result = poster()

    assert result.code == 0, result.output
    assert "大脑还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert "Traceback" not in result.output


def test_不带参数_把环境_账号口径_统一系列摆出来(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)
    result = poster()

    assert result.code == 0, result.output
    assert "MMB 海报" in result.output, result.output
    assert "ffmpeg" in result.output and "浏览器" in result.output and "中文字体" in result.output, result.output
    assert "品牌名：阿珍" in result.output and "WorkBuddy" in result.output, result.output
    assert "1080×1440" in result.output and "3:4" in result.output and "frames" in result.output and "render" in result.output, result.output
    assert "统一系列" in result.output and "姓名 104" in result.output, result.output
    assert "Traceback" not in result.output


def test_env_只查环境(home: Path, poster: Callable[..., RunResult]) -> None:
    result = poster("env")

    assert result.code == 0, result.output
    assert "环境检查" in result.output and "ffmpeg" in result.output and "浏览器" in result.output, result.output


def test_写错的用法_用中文说清楚(home: Path, poster: Callable[..., RunResult]) -> None:
    result = poster("胡乱写")

    assert result.code == 1, result.output
    assert "没有「胡乱写」这个用法" in result.output, result.output
    assert "Traceback" not in result.output


def test_找不到浏览器_说清怎么装(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(haibao, "find_browser", lambda: None)

    lines = haibao.environment()

    assert any("浏览器" in line and "没有" in line for line in lines), lines
    assert any("Edge" in line and "Chrome" in line for line in lines), lines  # Windows 自带的 Edge 也行
    assert "Traceback" not in "\n".join(lines)


# ---- frames：抽候选帧、拼联系单（视频只读） ----


@ffmpeg_only
def test_frames_抽候选帧拼联系单_视频只读(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "视频.mp4")
    before = (sample.stat().st_mtime_ns, sample.stat().st_size)

    result = poster("frames", str(sample))

    assert result.code == 0, result.output
    project = tmp_path / "视频_海报"
    data = json.loads((project / "candidates.json").read_text(encoding="utf-8"))
    assert data["视频"] == str(sample), data
    picks = data["候选"]
    assert 6 <= len(picks) <= 12, data
    times = [pick["时间"] for pick in picks]
    assert times == sorted(times) and all(0 < time < 8 for time in times), times
    assert all((project / pick["文件"]).is_file() for pick in picks), data
    assert (project / "联系单.jpg").is_file()
    assert "联系单" in result.output and "头部完整" in result.output, result.output
    assert (sample.stat().st_mtime_ns, sample.stat().st_size) == before  # 视频只读
    again = poster("frames", str(sample))
    assert again.code == 1 and "已经抽过了" in again.output, again.output


@ffmpeg_only
def test_联系单_机器不带文字滤镜也拼得出来(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS 托管机上 Homebrew 的 ffmpeg 不带 drawtext：联系单要照样拼成，只是不标编号。"""
    project = tmp_path / "工程"
    frames_dir = project / haibao.FRAMES_DIR
    frames_dir.mkdir(parents=True)
    for index in range(1, 4):
        make_photo(frames_dir / f"{index:03d}.jpg", width=360, height=640)
    monkeypatch.setattr(haibao, "ffmpeg_has_drawtext", lambda: False)

    sheet = haibao.contact_sheet(project, 3)

    assert sheet.is_file() and sheet.stat().st_size > 0, "没有 drawtext 也要拼出纯图片联系单"


@ffmpeg_only
def test_frames_视频不在了_说人话(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)
    result = poster("frames", "/没有这个文件.mp4")

    assert result.code == 1 and "找不到这条视频" in result.output, result.output
    assert "Traceback" not in result.output


def test_还不是海报工程就往下走_说清先抽帧(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = poster("render", str(tmp_path), "--帧", "1", "--姓名", NAME)

    assert result.code == 1 and "还不是一个海报工程" in result.output, result.output


# ---- render：嘉宾海报（照片 / 工程取帧） ----


@needs
def test_嘉宾海报_照片直接出图_海报页清单记全(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    photo = make_photo(tmp_path / "嘉宾.jpg")

    result = poster(
        "render", "--照片", str(photo), "--姓名", NAME, "--抬头", ROLE, "--成绩", FACTS, "--观点", POINT,
        "--活动", "伪 AI 时代", "--日期", "12 月 20 日 14:00", "--地点", "上海 · 静安", "--品牌", "阿珍",
    )

    assert result.code == 0, result.output
    assert "海报出好了" in result.output and "海报页" in result.output and "源文件" in result.output and "自查图" in result.output, result.output
    assert "Traceback" not in result.output
    page = home / DELIVERABLES / SKILL / "001-v1"
    assert png_size(page / "海报.png") == (1080, 1440)  # 3:4 竖版
    assert (page / "源.html").is_file() and (page / "照片.jpg").is_file()

    manifest = read_manifest(page)
    assert manifest["类型"] == "海报页" and manifest["skill"] == SKILL, manifest
    assert manifest["源文件"] == "源.html" and manifest["系列"] == "mmb-haibao-系列一", manifest
    assert manifest["大脑页面"] == [], manifest
    entry = poster_entries(page)[0]
    # 海报清单：姓名、抬头、成绩、观点、活动、日期、地点、路径、尺寸、版式、取景、源文件
    assert entry["类型"] == "嘉宾" and entry["姓名/标题"] == NAME and entry["抬头"] == ROLE, entry
    assert entry["成绩"] == FACTS.split(",") and entry["观点"] == POINT, entry
    assert entry["活动"] == "伪 AI 时代" and entry["日期文字"] == "12 月 20 日 14:00" and entry["地点"] == "上海 · 静安", entry
    assert entry["路径"] == "海报.png" and entry["取帧"] == "照片.jpg" and entry["尺寸"] == "1080×1440", entry
    assert entry["比例"] == "3:4" and entry["版式"] == "下图" and entry["取景"] == "50% 0%", entry
    assert entry["源文件"] == "源.html" and entry["字号"] == 104, entry

    # 海报页：自包含，海报图走同一个目录里的文件；排版源文件可编辑
    html = (page / "index.html").read_text(encoding="utf-8")
    siblings = [str(path.relative_to(page)) for path in page.rglob("*") if path.is_file()]
    assert deliverable.self_contained(html, siblings) == []
    assert 'src="海报.png"' in html and '<a href="源.html">' in html
    assert 'class="s"' in html and 'class="m"' in html and "160px" in html and "320px" in html
    source = (page / "源.html").read_text(encoding="utf-8")
    assert 'src="照片.jpg"' in source and NAME in source and "font-size:104px" in source
    # 姓名是主要视觉层级，排在角色抬头前面
    assert source.index('class="name"') < source.index('class="role"'), source

    kinds = {group["类型"] for group in workbench.scan(home)[0]}
    assert "海报页" in kinds, kinds

    log_pages = list((home / BRAIN / "log").glob("*.md"))
    assert log_pages and "海报" in log_pages[0].read_text(encoding="utf-8"), log_pages


@needs
def test_嘉宾海报_从工程取帧(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "视频.mp4")
    assert poster("frames", str(sample)).code == 0
    project = tmp_path / "视频_海报"
    picks = json.loads((project / "candidates.json").read_text(encoding="utf-8"))["候选"]

    result = poster("render", str(project), "--帧", "3", "--姓名", NAME, "--抬头", ROLE, "--成绩", FACTS, "--观点", POINT)

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL / "001-v1"
    assert png_size(page / "海报.png") == (1080, 1440)
    assert (page / "照片.jpg").read_bytes() == (project / picks[2]["文件"]).read_bytes()
    entry = poster_entries(page)[0]
    assert entry["取帧时间"] == picks[2]["时间"] and entry["候选帧"] == 3, entry
    assert entry["取帧源"] == str(sample), entry


@needs
def test_活动海报_没有照片也能纯排版(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)

    result = poster(
        "render", "--活动", "伪 AI 时代|新利润从哪来", "--副标题", "分享 + 圆桌自由讨论",
        "--日期", "12 月 20 日 14:00", "--地点", "上海 · 静安", "--嘉宾名单", "王杰｜联合创始人,阿珍｜AI 博主",
        "--观点", "如果 AI 只被装进旧流程，它不会自动长出利润。", "--品牌", "阿珍",
    )

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL / "001-v1"
    assert png_size(page / "海报.png") == (1080, 1440)
    assert not (page / "照片.jpg").exists()
    entry = poster_entries(page)[0]
    assert entry["类型"] == "活动" and entry["姓名/标题"] == "伪 AI 时代|新利润从哪来", entry
    assert entry["嘉宾名单"] == ["王杰｜联合创始人", "阿珍｜AI 博主"] and entry["副标题"] == "分享 + 圆桌自由讨论", entry
    assert entry["版式"] == "纯字" and entry["取景"] == "50% 0%", entry
    assert entry["取帧"] == "" and entry["取帧源"] == "", entry
    assert "纯排版" in result.output, result.output


def test_活动海报_没给标题_说清楚(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)
    result = poster("render", "--类型", "活动")

    assert result.code == 1 and "活动海报要带上 --活动" in result.output, result.output


def test_嘉宾海报_没给姓名_说清楚(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)
    result = poster("render", "--照片", "/x/不存在.jpg")

    assert result.code == 1 and "嘉宾海报要带上 --姓名" in result.output, result.output


@needs
def test_直接给的照片不在了_说人话(home: Path, poster: Callable[..., RunResult]) -> None:
    initialize(home)
    result = poster("render", "--照片", "/没有这张照片.jpg", "--姓名", NAME)

    assert result.code == 1 and "找不到这张照片" in result.output, result.output
    assert "Traceback" not in result.output


# ---- 文案：专名、禁用词、品牌名 ----


@needs
def test_专名写错_禁用词_品牌写错_都拦下_会员坚持就照写(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    photo = make_photo(tmp_path / "嘉宾.jpg")

    wrong = poster("render", "--照片", str(photo), "--姓名", "Workbody", "--抬头", ROLE)
    assert wrong.code == 1 and "Workbody" in wrong.output and "WorkBuddy" in wrong.output, wrong.output
    assert not (home / DELIVERABLES).exists()  # 没落盘

    banned = poster("render", "--照片", str(photo), "--姓名", NAME, "--成绩", "最强的AI工具")
    assert banned.code == 1 and "最强" in banned.output and "禁用词" in banned.output, banned.output

    brand = poster("render", "--照片", str(photo), "--姓名", NAME, "--品牌", "野蛮姐")
    assert brand.code == 1 and "账号档案" in brand.output and "阿珍" in brand.output, brand.output

    insisted = poster("render", "--照片", str(photo), "--姓名", "Workbody", "--抬头", ROLE, "--照写")
    assert insisted.code == 0, insisted.output  # 会员给的字以会员为准


@needs
def test_姓名和标题里的字都转义过_不会变成网页代码(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    photo = make_photo(tmp_path / "嘉宾.jpg")

    result = poster("render", "--照片", str(photo), "--姓名", "<b>最强</b>|<script>x</script>", "--照写")

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL / "001-v1"
    html = (page / "index.html").read_text(encoding="utf-8")
    source = (page / "源.html").read_text(encoding="utf-8")
    for text in (html, source):
        assert "<script>x</script>" not in text and "<b>最强</b>" not in text
    assert png_size(page / "海报.png") == (1080, 1440)


# ---- rewrite：改文案不重做（不重新取帧，旧版不动） ----


@needs
def test_改文案不重做_新出一版_照片不变_旧版不动(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    photo = make_photo(tmp_path / "嘉宾.jpg")
    assert poster("render", "--照片", str(photo), "--姓名", NAME, "--抬头", ROLE, "--成绩", FACTS, "--观点", POINT).code == 0
    first = home / DELIVERABLES / SKILL / "001-v1"
    before = snapshot(first)

    # 原照片已经清掉了：只凭海报页目录里记着的东西重出
    photo.unlink()
    result = poster("rewrite", str(first), "--姓名", "王杰老师", "--观点", "新的一句话观点。")

    assert result.code == 0, result.output
    assert "没有重新取帧" in result.output and "第 2 版" in result.output, result.output
    second = home / DELIVERABLES / SKILL / "001-v2"
    assert png_size(second / "海报.png") == (1080, 1440)
    assert snapshot(first) == before  # 旧的一版一个字节不动
    manifest = read_manifest(second)
    assert manifest["版本"] == 2 and manifest["编号"] == "001", manifest
    entry = poster_entries(second)[0]
    assert entry["姓名/标题"] == "王杰老师" and entry["观点"] == "新的一句话观点。", entry
    assert entry["取帧"] == "照片.jpg" and entry["抬头"] == ROLE and entry["成绩"] == FACTS.split(","), entry
    assert (second / "照片.jpg").read_bytes() == (first / "照片.jpg").read_bytes()
    assert "王杰老师" in (second / "index.html").read_text(encoding="utf-8")


@needs
def test_改文案_只给编号_就改最新那一版(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    photo = make_photo(tmp_path / "嘉宾.jpg")
    assert poster("render", "--照片", str(photo), "--姓名", NAME).code == 0
    assert poster("rewrite", "001", "--姓名", "王杰老师").code == 0

    result = poster("rewrite", "001", "--姓名", "杰哥")

    assert result.code == 0, result.output
    third = home / DELIVERABLES / SKILL / "001-v3"
    assert read_manifest(third)["版本"] == 3
    assert poster_entries(third)[0]["姓名/标题"] == "杰哥"


def test_改文案_给的目录不是海报页_说清楚(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (tmp_path / "随便").mkdir()
    result = poster("rewrite", str(tmp_path / "随便"), "--姓名", NAME)

    assert result.code == 1 and "不是海报页" in result.output, result.output


def test_改文案_什么都没改_说清至少改一样(home: Path, poster: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (tmp_path / "001-v1").mkdir()
    (tmp_path / "001-v1" / "manifest.json").write_text(
        json.dumps({"skill": SKILL, "版本": 1, "编号": "001", "海报": [{"类型": "嘉宾", "姓名/标题": NAME}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    result = poster("rewrite", str(tmp_path / "001-v1"))

    assert result.code == 1 and "至少改一样" in result.output, result.output


# ---- 版式校验：照片与版式要对得上 ----


def test_嘉宾海报_不能没有照片() -> None:
    copy = haibao.Copy(kind=haibao.GUEST, name=NAME)

    with pytest.raises(haibao.PosterError, match="嘉宾海报要有人物照片"):
        haibao.lay_out(copy, haibao.SERIES, haibao.PHOTO, False)


def test_活动纯字版_不要照片() -> None:
    copy = haibao.Copy(kind=haibao.ACTIVITY, name="伪 AI 时代", layout=haibao.TEXT_LAYOUT)

    with pytest.raises(haibao.PosterError, match="不带照片"):
        haibao.lay_out(copy, haibao.SERIES, haibao.PHOTO, True)


def test_活动下图版_要照片() -> None:
    copy = haibao.Copy(kind=haibao.ACTIVITY, name="伪 AI 时代", layout=haibao.PHOTO_LAYOUT)

    with pytest.raises(haibao.PosterError, match="要有人物照片"):
        haibao.lay_out(copy, haibao.SERIES, haibao.PHOTO, False)


def test_海报页新视觉_共享设计系统自包含_可见文字通过文案守卫() -> None:
    copy = haibao.Copy(
        kind=haibao.GUEST,
        name="王杰老师",
        role="主理人",
        facts=("年入百万",),
        point="一句话观点。",
    )
    entry = {"取帧时间": 1.5, "取帧源": "照片.jpg"}
    html = haibao.page_html("王杰老师 海报", "001", 2, copy, ["王杰老师"], haibao.PHOTO_LAYOUT, entry)

    assert 'class="dlv-bar"' in html and "data:font/woff2;base64," in html
    for color in ("#4E6A1C", "#E8B02E", "#F4EFDF", "#17220F"):
        assert color in html
    for old in ("#1f2328", "#f6f8fa", "-apple-system"):
        assert old not in html
    assert 'src="海报.png"' in html and '<a href="源.html">排版源稿</a>' in html
    assert deliverable.self_contained(html, ["海报.png"]) == []
    text = visible_text(html)
    assert "第 2 版" in text and "王杰老师" in text and "程序排的" not in text
    assert_copy_clean(text, "海报页")
