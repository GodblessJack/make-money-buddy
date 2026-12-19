"""封面三件套：抖音、小红书、视频号三个 skill 共用一个引擎——抽候选帧、拼联系单、HTML/CSS 排版、
浏览器截图出 PNG、封面清单记取帧与文案、改文案不重做。只测对外行为——运行启动脚本后看到什么、
工程目录与交付物目录里出现了什么、PNG 量出来是多大（文字的断行与宽度、环境提示这几样纯函数，
照 tests/test_shencha.py 的先例直接测）。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude。启动脚本开头会顺手查一次更新，测试里先把
「今天查过了」的记录写好，再封住 git 的网络传输。出图只开 file:// 的本地页面，不发网络请求。

样本素材用 ffmpeg 现场合成（三个纯色镜头接起来的竖屏片），不依赖任何真实视频、真实图片。
真浏览器的出图测试在没有 Chrome / Edge 的机器上跳过。
"""

from __future__ import annotations

import base64
import importlib.util
import json
import shutil
import struct
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain as brain_mod
from mmb import deliverable, fengmian, shipin as shipin_mod, workbench

SCRIPTS = {
    "fengmian": REPO_ROOT / "skills" / "jianji" / "mmb-fengmian" / "scripts" / "fengmian.py",
    "douyin": REPO_ROOT / "skills" / "deprecated" / "mmb-fengmian-douyin" / "scripts" / "fengmian_douyin.py",
    "xiaohongshu": REPO_ROOT / "skills" / "deprecated" / "mmb-fengmian-xiaohongshu" / "scripts" / "fengmian_xiaohongshu.py",
    "shipinhao": REPO_ROOT / "skills" / "deprecated" / "mmb-fengmian-shipinhao" / "scripts" / "fengmian_shipinhao.py",
}
SKILL = {
    "fengmian": "mmb-fengmian",
    "douyin": "mmb-fengmian-douyin",
    "xiaohongshu": "mmb-fengmian-xiaohongshu",
    "shipinhao": "mmb-fengmian-shipinhao",
}
COVER_SKILL = REPO_ROOT / "skills" / "jianji" / "mmb-fengmian"
ARK_READY = COVER_SKILL / "scripts" / "ark_ready.py"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
HAS_BROWSER = fengmian.find_browser() is not None
needs = pytest.mark.skipif(not (HAS_FFMPEG and HAS_BROWSER), reason="这台机器没有 ffmpeg 或没有能出图的浏览器（Chrome / Edge）")
ffmpeg_only = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")

TITLE = "小老板也能用AI省人力"


@pytest.fixture
def cover(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里某个封面 skill 的启动脚本：cover("douyin", "env")。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(platform: str, *args: str) -> RunResult:
        script = SCRIPTS[platform]
        if not script.is_file():
            pytest.skip(f"{script.name} 不在：已下架的旧平台脚本只在后台仓库里，测试快照（发布包）不带")
        return run_python(script, *args, cwd=REPO_ROOT)

    return run


def initialize(home: Path, layers: str | None = None) -> None:
    """造一个已经初始化过的大脑：画像 + 账号档案（品牌名、专名表、禁用词；可选三层结构的开关）。"""
    root = home / BRAIN
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-12\"\n---\n\n# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天\n",
        encoding="utf-8",
    )
    extra = f'封面三层: "{layers}"\n' if layers else ""
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"讲 AI 怎么帮开小店的省力气\"\n"
        f"{extra}更新: \"2026-12-12\"\n---\n\n"
        "# 账号档案\n\n## 专名表\n\n- WorkBuddy：别写成 Workbody\n\n## 禁用词\n\n- 最强\n\n"
        "## 时间线\n\n- 2026-12-12 首次使用，初始化完成。\n",
        encoding="utf-8",
    )


def make_sample(target: Path) -> Path:
    """现场合成一条竖屏成片样的素材：红、绿、蓝三个纯色镜头接起来，共 8 秒（6 秒处是一次明显的镜头切换）。"""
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


def covers(folder: Path) -> list[dict[str, object]]:
    """封面页清单里的「封面」一栏（封面清单：每张封面一条）。"""
    entries = read_manifest(folder).get("封面")
    assert isinstance(entries, list) and entries, read_manifest(folder)
    for entry in entries:
        assert isinstance(entry, dict), entry
    return entries


# ---- 主标题怎么断行（纯函数：输进去一行字，出来几行、多大） ----


def test_主标题_自动断行_不断在字的外面_也不留单字孤行() -> None:
    lines, size = fengmian.fit_title(TITLE, width=920, base=150, outline=14)

    assert lines == ["小老板也能", "用AI省人力"], lines
    assert size == 150
    assert "".join(lines) == TITLE


def test_主标题_写了竖线就照着断_太长的一行把字缩小到放得下() -> None:
    lines, size = fengmian.fit_title("五款AI工具|实测排名", width=920, base=150, outline=14)
    assert lines == ["五款AI工具", "实测排名"] and size == 150

    lines, smaller = fengmian.fit_title("一二三四五六七八九十十一十二十三十四", width=920, base=150, outline=14)
    assert "".join(lines) == "一二三四五六七八九十十一十二十三十四"
    assert smaller < 150  # 14 个字一行放不下 150 号：要么断行、要么缩小，总之每一行都放得下
    assert all(len(line) >= 2 for line in lines)


def test_主标题_再长也不出安全区() -> None:
    for text in ("AI", "一个特别特别特别特别特别长的主标题谁来管一管它会不会溢出", "AIGC", "5款AI工具"):
        lines, size = fengmian.fit_title(text, width=760, base=190, outline=18)
        assert "".join(lines) == text
        for line in lines:
            assert fengmian.text_width(line, size, outline=18, bold=8) <= 760, (line, size)


def test_横版分栏_标题只占左栏_不压到人物那半边() -> None:
    platform = fengmian.PLATFORMS["douyin"]
    paper = platform.paper("横")
    laid = fengmian.lay_out(paper, platform, fengmian.Copy(title=TITLE, layout="分栏"), True, "")

    column = round(paper.safe_width * 0.56)
    assert len(laid.lines) >= 2, laid.lines
    for line in laid.lines:
        assert fengmian.text_width(line, laid.size, outline=paper.outline, bold=max(4, round(laid.size * 0.05))) <= column, (line, laid.size)


# ---- 不带参数 / env：把环境、账号档案的口径与本平台的规范摆出来 ----


def test_大脑还没初始化_请会员先运行采访(home: Path, cover: Callable[..., RunResult]) -> None:
    for platform in SCRIPTS:
        result = cover(platform)

        assert result.code == 0, result.output
        assert "大脑还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
        assert "Traceback" not in result.output


def test_不带参数_把环境_账号口径_本平台的规范摆出来(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)
    result = cover("douyin")

    assert result.code == 0, result.output
    assert "MMB 抖音封面" in result.output, result.output
    assert "ffmpeg" in result.output and "浏览器" in result.output and "中文字体" in result.output, result.output
    assert "三层结构：开" in result.output and "品牌名：阿珍" in result.output and "WorkBuddy" in result.output, result.output
    assert "1080×1440" in result.output and "3:4" in result.output and "frames" in result.output and "render" in result.output, result.output
    assert "Traceback" not in result.output


def test_每个平台各报各的尺寸与版式(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)
    sizes = {
        "douyin": ("1080×1440", "压顶"),
        "xiaohongshu": ("1080×1920", "大字压顶"),
        "shipinhao": ("1080×1920", "居中"),
    }
    for platform, (size, layout) in sizes.items():
        result = cover(platform)
        assert result.code == 0, result.output
        assert size in result.output and layout in result.output, result.output
    assert "9:16" in cover("xiaohongshu").output


def test_统一封面_默认横竖都备好_不问平台和方向(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)

    result = cover("fengmian")

    assert result.code == 0, result.output
    assert "MMB 主视觉封面" in result.output, result.output
    assert "1080×1440" in result.output and "3:4" in result.output, result.output
    assert "1440×1080" in result.output and "4:3" in result.output, result.output
    assert "不问" in result.output or "默认同时" in result.output, result.output
    assert "抖音封面" not in result.output and "小红书封面" not in result.output, result.output


def test_账号档案关了三层_摆出来的是关(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home, layers="关")
    result = cover("shipinhao")

    assert result.code == 0, result.output
    assert "三层结构：关" in result.output, result.output


def test_env_只查环境(home: Path, cover: Callable[..., RunResult]) -> None:
    result = cover("xiaohongshu", "env")

    assert result.code == 0, result.output
    assert "环境检查" in result.output and "ffmpeg" in result.output and "浏览器" in result.output, result.output


def test_写错的用法_用中文说清楚(home: Path, cover: Callable[..., RunResult]) -> None:
    result = cover("douyin", "胡乱写")

    assert result.code == 1, result.output
    assert "没有「胡乱写」这个用法" in result.output, result.output
    assert "Traceback" not in result.output


def test_找不到浏览器_说清怎么装(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(fengmian, "find_browser", lambda: None)

    lines = fengmian.environment()

    assert any("浏览器" in line and "没有" in line for line in lines), lines
    assert any("Edge" in line and "Chrome" in line for line in lines), lines  # Windows 自带的 Edge 也行
    assert "Traceback" not in "\n".join(lines)


# ---- frames：抽候选帧、拼联系单（成片只读） ----


@ffmpeg_only
def test_frames_抽候选帧拼联系单_成片只读(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    before = (sample.stat().st_mtime_ns, sample.stat().st_size)

    result = cover("douyin", "frames", str(sample))

    assert result.code == 0, result.output
    project = tmp_path / "成片_封面"
    data = json.loads((project / "candidates.json").read_text(encoding="utf-8"))
    assert data["视频"] == str(sample), data  # 取帧源
    picks = data["候选"]
    assert 6 <= len(picks) <= 12, data
    times = [pick["时间"] for pick in picks]
    assert times == sorted(times) and all(0 < time < 8 for time in times), times
    assert all((project / pick["文件"]).is_file() for pick in picks), data
    assert (project / "联系单.jpg").is_file()
    assert "联系单" in result.output and "眼睛睁开" in result.output, result.output
    assert (sample.stat().st_mtime_ns, sample.stat().st_size) == before  # 成片只读：没写过一个字节
    # 再抽一次：不推倒重来
    again = cover("douyin", "frames", str(sample))
    assert again.code == 1 and "已经抽过了" in again.output, again.output


@ffmpeg_only
def test_frames_成片不在了_说人话(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)
    result = cover("douyin", "frames", "/没有这个文件.mp4")

    assert result.code == 1 and "找不到这条成片" in result.output, result.output
    assert "Traceback" not in result.output


def test_还不是封面工程就往下走_说清先抽帧(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = cover("douyin", "render", str(tmp_path), "--竖帧", "1", "--标题", TITLE)

    assert result.code == 1 and "还不是一个封面工程" in result.output, result.output


# ---- render：出封面与封面页（横竖各一张），封面清单记全 ----


@needs
def test_统一封面_完整工序_默认横竖各一张_封面页清单记全(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("fengmian", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"
    picks = json.loads((project / "candidates.json").read_text(encoding="utf-8"))["候选"]

    result = cover(
        "fengmian", "render", str(project), "--竖帧", "3", "--横帧", "5", "--标题", TITLE,
        "--副标题", "三条讲明白", "--校验", "没检索：会员的宿主连不上网",
    )

    assert result.code == 0, result.output
    assert "封面出好了" in result.output and "自查图" in result.output and "缩略图" in result.output, result.output
    assert "Traceback" not in result.output
    page = home / DELIVERABLES / SKILL["fengmian"] / "001-v1"
    assert png_size(page / "竖版.png") == (1080, 1440)  # 抖音作品列表：3:4
    assert png_size(page / "横版.png") == (1440, 1080)  # 横版：4:3
    assert (page / "取帧-竖.jpg").read_bytes() == (project / picks[2]["文件"]).read_bytes()
    assert (page / "取帧-横.jpg").read_bytes() == (project / picks[4]["文件"]).read_bytes()

    manifest = read_manifest(page)
    assert manifest["类型"] == "封面页" and manifest["skill"] == SKILL["fengmian"], manifest
    assert manifest["平台"] == "主视觉" and manifest["成片"] == str(sample), manifest
    assert manifest["爆款校验"] == "没检索：会员的宿主连不上网", manifest
    upright, flat = covers(page)[0], covers(page)[1]
    # 封面清单：取帧源 / 时间 / 标题 / 路径 / 尺寸，一样不少
    for entry, direction, file, size, pick in (
        (upright, "竖", "竖版.png", "1080×1440", picks[2]),
        (flat, "横", "横版.png", "1440×1080", picks[4]),
    ):
        assert entry["方向"] == direction and entry["路径"] == file and entry["尺寸"] == size, entry
        assert entry["取帧源"] == str(sample) and entry["取帧时间"] == pick["时间"] and entry["取帧"] == f"取帧-{direction}.jpg", entry
        assert entry["标题"] == TITLE and entry["副标题"] == "三条讲明白", entry
        # 统一封面的默认版式：竖版用大字压顶抓住缩略图，横版分栏重新构图。
        assert entry["三层"] is True and entry["版式"] == {"竖": "大字压顶", "横": "分栏"}[direction], entry
        assert (page / str(entry["路径"])).is_file() and (page / str(entry["取帧"])).is_file()

    # 封面页：自包含，封面图走同一个目录里的文件；工作台按「封面页」分菜单
    html = (page / "index.html").read_text(encoding="utf-8")
    assert deliverable.self_contained(html, [str(path.relative_to(page)) for path in page.rglob("*") if path.is_file()]) == []
    assert '<img src="竖版.png">' in html and '<img src="横版.png">' in html
    assert TITLE in html and "没检索：会员的宿主连不上网" in html
    kinds = {group["类型"] for group in workbench.scan(home)[0]}
    assert "封面页" in kinds, kinds

    # 工作日志留了一条
    log_pages = list((home / BRAIN / "log").glob("*.md"))
    assert log_pages and "主视觉封面" in log_pages[0].read_text(encoding="utf-8"), log_pages


@needs
@pytest.mark.parametrize("platform", ["xiaohongshu", "shipinhao"])
def test_小红书与视频号_竖版是_9_16(home: Path, cover: Callable[..., RunResult], tmp_path: Path, platform: str) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover(platform, "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover(platform, "render", str(project), "--竖帧", "2", "--横帧", "4", "--标题", TITLE)

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL[platform] / "001-v1"
    assert png_size(page / "竖版.png") == (1080, 1920)  # 小红书、视频号：9:16
    assert png_size(page / "横版.png") == (1440, 1080)
    manifest = read_manifest(page)
    assert manifest["skill"] == SKILL[platform], manifest


@needs
def test_没说要哪几张_默认横竖各一张_只要竖就只出竖(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("xiaohongshu", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover("xiaohongshu", "render", str(project), "--竖帧", "1", "--标题", "五款AI工具实测", "--只要", "竖", "--清单", "零基础,不用命令行,有回放")

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL["xiaohongshu"] / "001-v1"
    assert (page / "竖版.png").is_file() and not (page / "横版.png").exists(), [path.name for path in page.iterdir()]
    upright = covers(page)[0]
    assert upright["清单"] == ["零基础", "不用命令行", "有回放"] and upright["版式"] == "大字压顶", upright


@needs
def test_会员给了几个候选标题_各出一张(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover(
        "douyin", "render", str(project), "--竖帧", "1", "--横帧", "2", "--标题", TITLE, "--只要", "竖",
        "--候选", "五款AI工具实测", "--候选", "零基础也能上手",
    )

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL["douyin"] / "001-v1"
    names = sorted(path.name for path in page.glob("*.png"))
    assert names == ["竖版-候选2.png", "竖版-候选3.png", "竖版.png"], names
    entries = covers(page)
    assert [entry["标题"] for entry in entries] == [TITLE, "五款AI工具实测", "零基础也能上手"], entries

    # 改主标题：候选标题那几张跟着出一版、标题各归各的（候选是会员还没挑的另一路，不被带走）
    again = cover("douyin", "rewrite", "001", "--标题", "小老板用AI省人力")
    assert again.code == 0, again.output
    second = home / DELIVERABLES / SKILL["douyin"] / "001-v2"
    assert sorted(path.name for path in second.glob("*.png")) == ["竖版-候选2.png", "竖版-候选3.png", "竖版.png"]
    fresh = covers(second)
    assert [entry["标题"] for entry in fresh] == ["小老板用AI省人力", "五款AI工具实测", "零基础也能上手"], fresh
    assert [entry["候选"] for entry in fresh] == ["主", "候选2", "候选3"], fresh

    # 再改一次：候选还是候选，标题不被第二次改主标题带走
    third = cover("douyin", "rewrite", "001", "--标题", "三条讲明白AI省人力")
    assert third.code == 0, third.output
    latest = home / DELIVERABLES / SKILL["douyin"] / "001-v3"
    assert [entry["标题"] for entry in covers(latest)] == ["三条讲明白AI省人力", "五款AI工具实测", "零基础也能上手"]


@needs
def test_品牌名照账号档案写_写错了拦下(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("shipinhao", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    wrong = cover("shipinhao", "render", str(project), "--竖帧", "1", "--标题", TITLE, "--只要", "竖", "--品牌", "野蛮姐")
    assert wrong.code == 1 and "账号档案" in wrong.output and "阿珍" in wrong.output, wrong.output

    done = cover("shipinhao", "render", str(project), "--竖帧", "1", "--标题", TITLE, "--只要", "竖", "--品牌", "阿珍")
    assert done.code == 0, done.output
    page = home / DELIVERABLES / SKILL["shipinhao"] / "001-v1"
    assert covers(page)[0]["品牌"] == "阿珍"
    assert "阿珍" in (project / "出图" / "竖版.html").read_text(encoding="utf-8")  # 品牌名排在字块里（安全区内）


@needs
def test_账号档案关了三层_就不盖蒙版(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home, layers="关")
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("shipinhao", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover("shipinhao", "render", str(project), "--竖帧", "1", "--标题", TITLE, "--只要", "竖")

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL["shipinhao"] / "001-v1"
    assert covers(page)[0]["三层"] is False
    source = (project / "出图" / "竖版.html").read_text(encoding="utf-8")
    assert 'class="mask"' not in source, "三层关了还盖着蒙版"
    assert png_size(page / "竖版.png") == (1080, 1920)  # 字靠着描边，照样出得来


@needs
def test_三层开着_先人物帧_再蒙版_最后文字(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("shipinhao", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover("shipinhao", "render", str(project), "--竖帧", "1", "--标题", TITLE, "--只要", "竖")

    assert result.code == 0, result.output
    source = (project / "出图" / "竖版.html").read_text(encoding="utf-8")
    assert source.index('class="frame"') < source.index('class="mask"') < source.index('class="block"'), "三层的先后不对"
    assert "data:image/jpeg;base64," in source  # 人物帧内联在页面里：不依赖任何别的文件


@needs
def test_标题里的字和标点都转义过_不会变成网页代码(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover("douyin", "render", str(project), "--竖帧", "1", "--标题", "<b>最强</b>&工具|<script>x</script>", "--只要", "竖", "--照写")

    assert result.code == 0, result.output
    page = home / DELIVERABLES / SKILL["douyin"] / "001-v1"
    html = (page / "index.html").read_text(encoding="utf-8")
    assert "<script>x</script>" not in html and "&lt;script&gt;x&lt;/script&gt;" in html
    assert "<b>最强</b>" not in html
    source = (project / "出图" / "竖版.html").read_text(encoding="utf-8")
    assert "<script>x</script>" not in source and "<b>" not in source
    assert png_size(page / "竖版.png") == (1080, 1440)


# ---- 文案：会员给字以会员为准；专名写错、禁用词拦下来，会员坚持就照写 ----


@needs
def test_标题里专名写错或带了禁用词_拦下来_会员坚持就照写(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    wrong = cover("douyin", "render", str(project), "--竖帧", "1", "--标题", "Workbody真好用", "--只要", "竖")
    assert wrong.code == 1 and "Workbody" in wrong.output and "WorkBuddy" in wrong.output, wrong.output
    assert not (home / DELIVERABLES).exists()  # 没落盘

    banned = cover("douyin", "render", str(project), "--竖帧", "1", "--标题", "最强的AI工具", "--只要", "竖")
    assert banned.code == 1 and "最强" in banned.output and "禁用词" in banned.output, banned.output

    insisted = cover("douyin", "render", str(project), "--竖帧", "1", "--标题", "Workbody真好用", "--只要", "竖", "--照写")
    assert insisted.code == 0, insisted.output  # 会员给的字以会员为准：他坚持，就照他的写


@needs
def test_主标题不在_4到_10_字_照出_但提醒一句(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"

    result = cover("douyin", "render", str(project), "--竖帧", "1", "--标题", "AI", "--只要", "竖")

    assert result.code == 0, result.output
    assert "4–10" in result.output, result.output


def test_版式写错了_说清有哪几个(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    (tmp_path / "成片_封面").mkdir()
    (tmp_path / "成片_封面" / "candidates.json").write_text(
        json.dumps({"视频": "/x/成片.mp4", "候选": [{"编号": 1, "时间": 1.0, "来源": "均匀采样", "文件": "frames/001.jpg"}]}, ensure_ascii=False),
        encoding="utf-8",
    )
    initialize(home)
    result = cover("xiaohongshu", "render", str(tmp_path / "成片_封面"), "--竖帧", "1", "--标题", TITLE, "--版式", "压顶")

    assert result.code == 1 and "没有「压顶」这个版式" in result.output and "大字压顶" in result.output, result.output
    assert "Traceback" not in result.output


# ---- 内容记录：brain/shipin/ 的「封面」更新 ----


@needs
def test_成片有内容记录时_关联的封面更新_阶段不倒退(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    record = shipin_mod.create(
        home, serial="007", title="成片", platform="抖音", stage="复盘", video="deliverables/mmb-jianji-koubo/007-v1/成片.mp4",
        timeline="2026-12-12 剪口播：剪完《成片》。",
    )
    cut_page = home / DELIVERABLES / "mmb-jianji-koubo" / "007-v1"
    cut_page.mkdir(parents=True)
    (cut_page / "manifest.json").write_text(
        json.dumps({"工程": str(tmp_path), "版本": 1, "编号": "007"}, ensure_ascii=False), encoding="utf-8"
    )  # 剪口播的审查页记着工程在哪：成片 cut.mp4 就在那里面
    cut = tmp_path / "cut.mp4"
    shutil.copy2(sample, cut)
    assert cover("douyin", "frames", str(cut), "--工程", str(tmp_path / "成片_封面")).code == 0

    result = cover("douyin", "render", str(tmp_path / "成片_封面"), "--竖帧", "1", "--标题", TITLE, "--只要", "竖")

    assert result.code == 0, result.output
    assert "内容记录" in result.output, result.output
    assert brain_mod.read_field(record, "封面") == f"deliverables/{SKILL['douyin']}/001-v1"
    assert brain_mod.read_field(record, "阶段") == "复盘"  # 做封面不推进阶段，也不把它拽回去
    assert "抖音封面" in record.read_text(encoding="utf-8").split("## 时间线", 1)[1]

    # 同一条记录再做小红书封面：两个平台的封面都留着，各占一项
    again = cover("xiaohongshu", "render", str(tmp_path / "成片_封面"), "--竖帧", "1", "--标题", TITLE, "--只要", "竖")
    assert again.code == 0, again.output
    linked = brain_mod.read_field(record, "封面")
    assert linked == f"deliverables/{SKILL['douyin']}/001-v1；deliverables/{SKILL['xiaohongshu']}/001-v1", linked


@needs
def test_找不到内容记录_如实说_不乱建(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0

    result = cover("douyin", "render", str(tmp_path / "成片_封面"), "--竖帧", "1", "--标题", TITLE, "--只要", "竖")

    assert result.code == 0, result.output
    assert "没有内容记录" in result.output, result.output
    assert not (home / BRAIN / "shipin").exists() or not list((home / BRAIN / "shipin").glob("*.md"))
    assert read_manifest(home / DELIVERABLES / SKILL["douyin"] / "001-v1")["大脑页面"] == []


# ---- rewrite：改文案不重做（不重新取帧，旧的一版不动） ----


@needs
def test_改文案不重做_新出一版_取帧不变_旧版不动(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("douyin", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"
    assert cover("douyin", "render", str(project), "--竖帧", "3", "--横帧", "5", "--标题", TITLE).code == 0
    first = home / DELIVERABLES / SKILL["douyin"] / "001-v1"
    before = snapshot(first)
    old = covers(first)

    # 取帧的工程已经清掉了：只凭封面页目录里记着的东西重出
    shutil.rmtree(project)
    result = cover("douyin", "rewrite", str(first), "--标题", "五款AI工具实测|小白别错过", "--副标题", "看完就会")

    assert result.code == 0, result.output
    assert "没有重新取帧" in result.output and "第 2 版" in result.output, result.output
    second = home / DELIVERABLES / SKILL["douyin"] / "001-v2"
    assert png_size(second / "竖版.png") == (1080, 1440) and png_size(second / "横版.png") == (1440, 1080)
    assert snapshot(first) == before  # 旧的一版一个字节不动
    new = covers(second)
    assert read_manifest(second)["版本"] == 2 and read_manifest(second)["编号"] == "001"
    for was, now, direction in zip(old, new, ("竖", "横")):
        assert now["标题"] == "五款AI工具实测|小白别错过" and now["标题行"] == ["五款AI工具实测", "小白别错过"], now
        assert now["副标题"] == "看完就会"
        assert now["取帧时间"] == was["取帧时间"] and now["取帧"] == was["取帧"] == f"取帧-{direction}.jpg"
        assert (second / str(now["取帧"])).read_bytes() == (first / str(was["取帧"])).read_bytes()
    assert (second / "index.html").is_file() and "五款AI工具实测" in (second / "index.html").read_text(encoding="utf-8")


@needs
def test_改文案_只给了编号_就改最新那一版(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "成片.mp4")
    assert cover("shipinhao", "frames", str(sample)).code == 0
    project = tmp_path / "成片_封面"
    assert cover("shipinhao", "render", str(project), "--竖帧", "1", "--标题", TITLE, "--只要", "竖").code == 0
    assert cover("shipinhao", "rewrite", "001", "--标题", "零基础也能上手").code == 0

    result = cover("shipinhao", "rewrite", "001", "--标题", "三条讲明白")

    assert result.code == 0, result.output
    third = home / DELIVERABLES / SKILL["shipinhao"] / "001-v3"
    assert read_manifest(third)["版本"] == 3
    assert covers(third)[0]["标题"] == "三条讲明白"


def test_改文案_给的目录不是封面页_说清楚(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (tmp_path / "随便").mkdir()
    result = cover("douyin", "rewrite", str(tmp_path / "随便"), "--标题", TITLE)

    assert result.code == 1 and "不是抖音封面的封面页" in result.output, result.output


def test_改文案_什么都没改_说清至少改一样(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    (tmp_path / "001-v1").mkdir()
    (tmp_path / "001-v1" / "manifest.json").write_text(json.dumps({"skill": SKILL["douyin"], "版本": 1, "编号": "001"}), encoding="utf-8")
    result = cover("douyin", "rewrite", str(tmp_path / "001-v1"))

    assert result.code == 1 and "至少改一样" in result.output, result.output


# ---- 生图版：统一入口拼提示词、建封面页、把 Arc CLI 出好的图存进去 ----

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_统一生图版_拼通用提示词_建一张封面页(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)

    result = cover("fengmian", "generate", "--标题", TITLE, "--风格", "网感爆款", "--副标题", "零基础不用命令行")

    assert result.code == 0, result.output
    assert "生图版" in result.output and "网感爆款" in result.output, result.output
    pages = list((home / DELIVERABLES / SKILL["fengmian"]).glob("*/manifest.json"))
    assert len(pages) == 1, pages
    manifest = json.loads(pages[0].read_text(encoding="utf-8"))
    assert manifest["类型"] == "封面页" and "生图版" in manifest["摘要"], manifest
    assert manifest["skill"] == "mmb-fengmian", manifest
    assert manifest["生图"]["风格"] == "网感爆款" and manifest["生图"]["图片"] == "", manifest
    folder = pages[0].parent
    prompt = (folder / "生图提示词.md").read_text(encoding="utf-8")
    assert TITLE in prompt and "网感爆款" in prompt and "零基础不用命令行" in prompt, prompt
    for wanted in ("当前用户本人", "轻量微卡通", "夸张", "没有皱纹", "3:4", "4:3", "不能由竖版裁切"):
        assert wanted in prompt, wanted
    assert "Jack" not in prompt, prompt
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert TITLE in page and "复制提示词" in page, page
    assert "http://" not in page and "https://" not in page, "生图版的页面不许引用外部资源"


def test_统一生图版_出好的图存进封面页(home: Path, cover: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    image = tmp_path / "生图.png"
    image.write_bytes(PNG)

    result = cover("fengmian", "generate", "--标题", TITLE, "--风格", "网感爆款", "--图", str(image))

    assert result.code == 0, result.output
    assert "已存图" in result.output, result.output
    pages = list((home / DELIVERABLES / SKILL["fengmian"]).glob("*/manifest.json"))
    folder = pages[0].parent
    assert (folder / "生图.png").read_bytes() == PNG
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert 'src="生图.png"' in page, page
    manifest = json.loads(pages[0].read_text(encoding="utf-8"))
    assert manifest["生图"]["图片"] == "生图.png" and "已出图" in manifest["摘要"], manifest


def test_统一生图版_风格写错_说清能选哪几个(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)

    result = cover("fengmian", "generate", "--标题", TITLE, "--风格", "不存在的风格")

    assert result.code == 1, result.output
    assert "没有「不存在的风格」这个风格" in result.output and "网感爆款" in result.output, result.output


def test_生图版_旧平台入口明确说已统一(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)

    result = cover("douyin", "generate", "--标题", TITLE, "--风格", "大字压顶")

    assert result.code == 1, result.output
    assert "统一的封面入口" in result.output, result.output


def test_生图版_人物照片找不到_说清是哪一项(home: Path, cover: Callable[..., RunResult]) -> None:
    initialize(home)

    result = cover("fengmian", "generate", "--标题", TITLE, "--风格", "网感爆款", "--人物", "/没有这张照片.png")

    assert result.code == 1, result.output
    assert "人物照片" in result.output and "找不到" in result.output, result.output


def test_生图版_出图的路径带波浪号也读得到(home: Path, cover: Callable[..., RunResult]) -> None:
    """会员把提示里的 ~/… 原样贴上来，也要找得到文件。"""
    initialize(home)
    (home / "生图.png").write_bytes(PNG)

    result = cover("fengmian", "generate", "--标题", TITLE, "--风格", "网感爆款", "--图", "~/生图.png")

    assert result.code == 0, result.output
    assert "已存图" in result.output, result.output


def test_封面页新视觉_共享设计系统自包含_可见文字通过文案守卫() -> None:
    platform = fengmian.PLATFORMS["douyin"]
    entry = {
        "方向": "竖",
        "路径": "竖版.png",
        "尺寸": "1080×1440",
        "比例": "3:4",
        "候选": "主标题",
        "标题行": ["小老板也能", "用AI省人力"],
        "标题": TITLE,
        "副标题": "三条讲明白",
        "取帧时间": 1.5,
        "版式": "底部",
        "蒙版": 30,
        "三层": True,
    }
    html = fengmian.page_html(platform, "《成片》抖音封面", "001", 1, "成片.mp4", [entry], "没检索：试一下")

    text = visible_text(html)
    assert_copy_clean(text, "封面页")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "Make Money Buddy"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html
    assert '<img src="竖版.png">' in html
    assert deliverable.self_contained(html, ["竖版.png", "index.html"]) == []


def test_生图版封面页新视觉_共享设计系统_可见文字通过文案守卫() -> None:
    html = fengmian.generated_page(TITLE, "大字压顶", "一张 3:4 的封面，标题是「小老板也能用AI省人力」。", "")

    text = visible_text(html)
    assert_copy_clean(text, "生图版封面")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "复制提示词", TITLE):
        assert wanted in html, wanted
    assert "#111" not in html and "#eee" not in html
    assert "http://" not in html and "https://" not in html
    assert deliverable.self_contained(html) == []


def load_ark_ready() -> Any:
    spec = importlib.util.spec_from_file_location("mmb_ark_ready_test", ARK_READY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_Arc_CLI_已安装且登录有效才算配置就绪() -> None:
    ark = load_ark_ready()
    good = {"logged_in": True, "volc_sso": {"expired": False}, "ark_api_key": {"key": "present"}}

    assert ark.ready(good) is True
    assert ark.ready({**good, "logged_in": False}) is False
    assert ark.ready({**good, "volc_sso": {"expired": True}}) is False
    assert ark.ready({**good, "ark_api_key": {}}) is False


def test_Arc_CLI_缺命令时直接安装官方包(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ark = load_ark_ready()
    candidate = tmp_path / "bin" / "arkcli"
    candidate.parent.mkdir()
    calls: list[list[str]] = []

    def which(name: str) -> str | None:
        return "/usr/bin/npm" if name == "npm" else None

    def run(command: list[str], **kwargs: object) -> object:
        calls.append(command)
        if len(command) > 1 and command[1] == "install":
            candidate.write_text("arkcli", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0)
        return subprocess.CompletedProcess(command, 0, stdout=str(tmp_path) + "\n")

    monkeypatch.setattr(ark.shutil, "which", which)
    monkeypatch.setattr(ark.subprocess, "run", run)

    assert ark.install() == str(candidate)
    assert calls[0][1:] == ["install", "-g", "@volcengine/ark-cli", "--include=optional"], calls


def test_封面公开规则通用_不写死某个人() -> None:
    public = (
        COVER_SKILL / "SKILL.md",
        COVER_SKILL / "references" / "ark-image-cover.md",
        COVER_SKILL / "references" / "cover-design.md",
        COVER_SKILL / "styles.json",
        REPO_ROOT / "README.md",
        REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "routes.md",
    )
    for path in public:
        text = path.read_text(encoding="utf-8")
        assert "Jack 本人" not in text and "Jack本人" not in text, f"{path} 把通用封面规则写成了某一个人的规则"
        if path.parent == COVER_SKILL or path.parent.parent == COVER_SKILL:
            assert "Jack" not in text, path
        assert "当前用户本人" in text or path.name in {"README.md", "routes.md"}, path
