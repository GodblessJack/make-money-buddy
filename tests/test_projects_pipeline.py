"""各 skill 自动认领并挂项目（票 55）：选题采纳建项目 → 写稿带上 → 剪片带上全链路，
以及配音、动画三版与门面、封面、发布文案、自动发布、复盘、内容记录与「未归类」。

只测对外行为：跑脚本/入口函数后看大脑页面、交付物清单与项目聚合结果。
一律在假家目录里跑，不联网；剪口播的时长用假函数量，不需要 ffmpeg。
"""

from __future__ import annotations

import json
import sys
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, run_python
from mmb import (
    baogao,
    brain,
    deliverable,
    fabu,
    fabuwenan,
    fengmian,
    fupan,
    jianji,
    peiyin,
    qa,
    shipin,
    xiangmu,
    xuanti,
    zhuizigao,
)

XUANTI_SKILL = REPO_ROOT / "skills" / "xuanti" / "mmb-xuanti"
ZHUZIGAO_SKILL = REPO_ROOT / "skills" / "xiegao" / "mmb-zhuizigao"
JIANJI_SKILL = REPO_ROOT / "skills" / "jianji" / "mmb-jianji-koubo"
FABUWENAN_SKILL = REPO_ROOT / "skills" / "jianji" / "mmb-fabuwenan"
FENGMIAN_SKILL = REPO_ROOT / "skills" / "jianji" / "mmb-fengmian"
DONGHUA_FACADE = REPO_ROOT / "skills" / "zhizuo" / "mmb-donghua" / "scripts" / "donghua.py"
DONGHUA_PICKERS = {
    name: entry
    for name, entry in {
        "mmb-donghua-hyperframes": (
            REPO_ROOT / "skills" / "zhizuo" / "mmb-donghua-hyperframes" / "scripts" / "build_picker_hyperframes.py",
            ["--candidates", "hyperframes/ai-chat-reveal"],
        ),
        "mmb-donghua-cangshu": (
            REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-cangshu" / "scripts" / "cangshu_build_picker.py",
            [],
        ),
        "mmb-donghua-openfilm": (
            REPO_ROOT / "skills" / "deprecated" / "mmb-donghua-openfilm" / "scripts" / "build_picker_openfilm.py",
            [],
        ),
    }.items()
    if entry[0].exists()  # 已下架的版本不随包发布：测试快照里没有它们，只在后台仓库里跑
}


def initialize(home: Path) -> None:
    """造一个已经初始化过的大脑：画像 + 账号档案。"""
    root = brain.folder(home)
    (root / "zhanghao").mkdir(parents=True, exist_ok=True)
    (root / "USER.md").write_text(
        '---\n页面: "画像"\n初始化: "已完成"\n更新: "2026-12-14"\n---\n\n# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天\n',
        encoding="utf-8",
    )
    (root / "zhanghao" / "main.md").write_text(
        '---\n页面: "账号档案"\n平台: "抖音"\n品牌名: "阿珍"\n定位: "讲 AI 帮小店主省时间"\n更新: "2026-12-14"\n---\n\n'
        "# 账号档案\n\n## 专名表\n\n## 禁用词\n\n## 时间线\n\n- 2026-12-14 初始化。\n",
        encoding="utf-8",
    )


def topic_page(home: Path, serial: str, title: str, status: str = "待定") -> Path:
    root = brain.folder(home) / "xuanti"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{serial}.md"
    path.write_text(
        brain.page(
            {
                "页面": "选题",
                "编号": serial,
                "标题": title,
                "角度": "用小店的进货单演示：拍一张，AI 把账算好念出来。",
                "理由": "账号定位对得上。",
                "状态": status,
                "赛道": "小店主用 AI",
                "日期": "2026-12-14",
                "更新": "2026-12-14",
            },
            f"选题：{title}",
            "一条候选选题。",
            [("状态", [f"当前状态：{status}"])],
            [f"2026-12-14 选题：列入选题《{title}》，状态{status}。"],
        ),
        encoding="utf-8",
    )
    return path


def draft_data(title: str, topic_ref: str = "", **changes: object) -> dict[str, object]:
    data: dict[str, object] = {
        "选题": "用 AI 帮小店主把进货账理清楚",
        "标题": title,
        "正文": "## 钩子\n进货账还在手工记？\n\n## 办法\n拍一张进货单，让 AI 念给你听。",
        "标题候选": ["小店主别再手记账了"],
        "标签": ["AI", "小生意", "开店"],
    }
    if topic_ref:
        data["关联选题"] = topic_ref
    data.update(changes)
    return data


def manifest_of(home: Path, skill: str, name: str) -> dict[str, Any]:
    data = json.loads((deliverable.place(home, skill, name) / "manifest.json").read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def make_cut_project(tmp_path: Path, name: str = "早餐店用 AI 对账") -> Path:
    """造一个能直接 preview 的最小剪辑工程（音频预览模式，不需要 ffmpeg）。"""
    project_dir = tmp_path / "口播_剪辑"
    project_dir.mkdir(parents=True)
    (project_dir / "probe.json").write_text(
        json.dumps(
            {
                "source": str(tmp_path / "口播.mp4"),
                "duration": 10.0,
                "width": 540,
                "height": 960,
                "fps": "30/1",
                "rotation": 0,
                "display_width": 540,
                "display_height": 960,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "brief.json").write_text(
        json.dumps({"名字": name, "倍速": 1.0, "降噪": False, "专名": []}, ensure_ascii=False),
        encoding="utf-8",
    )
    transcript = {
        "source": "样本",
        "model": "small",
        "language": "zh",
        "duration": 10.0,
        "segments": [
            {
                "start": 0.0,
                "end": 2.0,
                "text": "今天聊进货账",
                "words": [{"word": "今天聊进货账", "start": 0.0, "end": 2.0, "probability": 0.9}],
            }
        ],
    }
    (project_dir / "raw_transcript.json").write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    (project_dir / "edl.json").write_text(
        json.dumps(
            {
                "source": str(tmp_path / "口播.mp4"),
                "duration": 10.0,
                "speed": 1.0,
                "denoise": False,
                "keep": [{"from": 0.0, "to": 2.0}],
                "removed": [],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (project_dir / "cut-audio.m4a").write_bytes(b"fake cut audio")
    (project_dir / "source-audio.m4a").write_bytes(b"fake source audio")
    return project_dir


# ---- 全链路：采纳选题 → 写稿 → 剪片 → 发布 → 复盘 ----


def test_采纳选题建项目_写稿带上_剪片带上_全链路(tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    initialize(home)
    topic = topic_page(home, "001", "早餐店用 AI 对账", status="待定")

    # 选题状态改「采纳」：自动建项目并把选题页挂上
    xuanti.set_status(home, [("001", "采纳")])
    projects = xiangmu.find(home)
    assert len(projects) == 1
    project = projects[0]
    assert project.serial == "p001" and project.title == "早餐店用 AI 对账" and project.topic == "001"
    assert brain.read_field(topic, "项目") == "p001"
    topic_manifest = manifest_of(home, xuanti.SKILL, "001-v1")
    assert topic_manifest["类型"] == "选题页"

    # 写稿：带着关联选题，稿页与逐字稿清单都带上同一个项目
    draft = zhuizigao.parse_draft(draft_data("早餐店用 AI 对账", "brain/xuanti/001.md"), "测试稿子 ")
    zhuizigao.save(home, ZHUZIGAO_SKILL, draft)
    script_page = brain.folder(home) / "zhuizigao" / "001-v1.md"
    assert brain.read_field(script_page, "项目") == "p001"
    assert manifest_of(home, zhuizigao.SKILL, "001-v1")["项目"] == "p001"
    assert xiangmu.page(home, "p001").stage == "逐字稿"

    # 剪口播：审查页清单与内容记录都带上同一个项目，项目阶段推进到「剪辑」
    project_dir = make_cut_project(tmp_path, "早餐店用 AI 对账")
    monkeypatch.setattr(qa, "duration", lambda _path: 4.0)
    jianji.preview(home, JIANJI_SKILL, str(project_dir), "brain/zhuizigao/001-v1.md")
    record = brain.folder(home) / "shipin" / "001.md"
    assert brain.read_field(record, "项目") == "p001"
    assert manifest_of(home, jianji.SKILL, "001-v1")["项目"] == "p001"
    assert xiangmu.page(home, "p001").stage == "剪辑"
    grouped = xiangmu.聚合(home, "p001")
    assert any(a.path == "brain/zhuizigao/001-v1.md" for a in grouped["逐字稿"])
    assert any(a.path == "brain/shipin/001.md" for a in grouped["剪辑"])
    assert any(a.path.startswith("deliverables/mmb-jianji-koubo/") for a in grouped["剪辑"])

    # 自动发布推进阶段：项目页跟着到「已发布」，仍能聚到这条内容记录
    fabu.record_publish(home, "001", "抖音", "https://www.douyin.com/video/1")
    assert brain.read_field(record, "项目") == "p001"
    assert xiangmu.page(home, "p001").stage == "已发布"
    assert any(a.path == "brain/shipin/001.md" for a in xiangmu.聚合(home, "p001")["已发布"])

    # 复盘追加数据与报告：清单带项目，项目阶段到「复盘」
    report = tmp_path / "复盘.md"
    report.write_text("# 《早餐店用 AI 对账》复盘\n\n## 数据概览\n\n- 首日播放 1200。来源：后台截图\n", encoding="utf-8")
    fupan.save(
        home,
        fupan.resolve_record(home, "001"),
        [shipin.DataPoint("2026-12-14", "后台截图", "播放量", "1200", "首日")],
        [],
        report,
    )
    assert brain.read_field(record, "阶段") == "复盘" and brain.read_field(record, "项目") == "p001"
    assert manifest_of(home, baogao.SKILL, "001-v1")["项目"] == "p001"
    assert xiangmu.page(home, "p001").stage == "复盘"
    assert any(a.path == "brain/shipin/001.md" for a in xiangmu.聚合(home, "p001")["复盘"])


# ---- 显式指定优先、不硬造项目、未归类 ----


def test_显式项目优先_不存在的项目说清楚且不落盘(home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "甲项目", platform="抖音")
    xiangmu.new(home, "乙项目", platform="抖音")

    draft = zhuizigao.parse_draft(draft_data("跟项目标题不一样的稿子", 项目="p002"), "测试稿子 ")
    zhuizigao.save(home, ZHUZIGAO_SKILL, draft)

    assert len(xiangmu.find(home)) == 2
    page = brain.folder(home) / "zhuizigao" / "001-v1.md"
    assert brain.read_field(page, "项目") == "p002"
    assert manifest_of(home, zhuizigao.SKILL, "001-v1")["项目"] == "p002"
    assert "brain/zhuizigao/001-v1.md" in xiangmu.page(home, "p002").links

    bad = zhuizigao.parse_draft(draft_data("第二稿", 项目="p999"), "测试稿子 ")
    with pytest.raises(zhuizigao.ScriptError, match="p999"):
        zhuizigao.save(home, ZHUZIGAO_SKILL, bad)
    assert not (brain.folder(home) / "zhuizigao" / "001-v2.md").exists()
    assert len(xiangmu.find(home)) == 2


def test_不传项目也对不上选题标题的产物_不硬造项目_留在未归类(tmp_path: Path, home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "已有项目")

    record = shipin.create(
        home,
        serial="001",
        title="没挂项目的旧记录",
        platform="抖音",
        stage="剪辑",
        video="",
        timeline="2026-12-14 剪辑：旧记录。",
    )
    assert brain.read_field(record, "项目") is None
    report = tmp_path / "随手报告.md"
    report.write_text("# 随手报告\n\n一段文字。\n", encoding="utf-8")
    placed, _, _ = baogao.write(home, report, None, [])
    assert "项目" not in json.loads((placed / "manifest.json").read_text(encoding="utf-8"))

    assert len(xiangmu.find(home)) == 1  # 没有硬造新项目
    loose = {item.path for item in xiangmu.未归类(home)}
    assert "brain/shipin/001.md" in loose
    assert "deliverables/mmb-baogao/001-v1/index.html" in loose


# ---- 其余 skill 的产物带项目 ----


def test_配音清单带项目_并按标题认领(tmp_path: Path, home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "早餐店配音", platform="抖音")
    audio = tmp_path / "配音.wav"
    audio.write_bytes(b"RIFF" + b"0" * 100)

    def fake_run(_argv: Sequence[str]) -> tuple[int, str, str]:
        return 0, "3.0\n", ""

    placed = peiyin.publish(home, "早餐店配音", audio, {"分段": []}, run=fake_run)

    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["项目"] == "p001"
    assert len(xiangmu.find(home)) == 1
    assert any(
        item.path.startswith("deliverables/mmb-peiyin/") for item in xiangmu.聚合(home, "p001")["制作"]
    )


def test_动画三版与门面_带项目(home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "动画项目", platform="抖音")

    for skill_name, (script, extra) in DONGHUA_PICKERS.items():
        done = subprocess.run(
            [sys.executable, str(script), *extra, "--home", str(home), "--project", "p001"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert done.returncode == 0, done.stderr + done.stdout
        folders = [path for path in (deliverable.folder(home) / skill_name).glob("*/manifest.json")]
        assert len(folders) == 1, (skill_name, folders)
        manifest = json.loads(folders[0].read_text(encoding="utf-8"))
        assert manifest["项目"] == "p001", manifest

    facade = run_python(DONGHUA_FACADE, "--home", str(home), "--json", "--no-watch", "--项目", "p001")
    assert facade.code == 0, facade.output
    info = json.loads(facade.output)
    assert info["claimed_project"]["编号"] == "p001"
    assert any(item["编号"] == "p001" for item in info["projects"])
    assert len(xiangmu.find(home)) == 1

    # 不显式指定项目时：按标题新建一个项目（苍述版已下架，只在后台仓库里覆盖这一步）
    if "mmb-donghua-cangshu" in DONGHUA_PICKERS:
        script, extra = DONGHUA_PICKERS["mmb-donghua-cangshu"]
        done = subprocess.run(
            [sys.executable, str(script), *extra, "--home", str(home), "--title", "新动画选单"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        assert done.returncode == 0, done.stderr + done.stdout
        newest = sorted((deliverable.folder(home) / "mmb-donghua-cangshu").glob("*/manifest.json"))[-1]
        assert json.loads(newest.read_text(encoding="utf-8"))["项目"] == "p002"
        assert xiangmu.page(home, "p002").title == "新动画选单"


def test_发布文案_清单与内容记录都带项目(home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "文案项目", platform="抖音")
    record = shipin.create(
        home,
        serial="001",
        title="文案项目",
        platform="抖音",
        stage="剪辑",
        video="",
        timeline="2026-12-14 剪辑：剪完。",
    )
    copy = fabuwenan.parse_copy(
        {
            "标题": "文案项目",
            "CTA": "评论区扣 1",
            "内容记录": "001",
            "平台版本": [
                {
                    "平台": "小红书",
                    "标题": "文案项目",
                    "首句": "还在手工算账？",
                    "正文": "还在手工算账？三件小事交给 AI。评论区扣 1",
                    "标签": ["AI", "个人IP", "开店"],
                    "置顶评论候选": ["你店里哪件事最费时间？"],
                },
                {
                    "平台": "抖音",
                    "标题": "文案项目",
                    "首句": "还在手工算账？",
                    "正文": "还在手工算账？三件小事交给 AI。评论区扣 1",
                    "标签": ["AI", "开店"],
                    "置顶评论候选": ["你店里哪件事最费时间？"],
                },
            ],
        },
        "测试文案 ",
    )

    fabuwenan.save(home, FABUWENAN_SKILL, copy, "")

    assert manifest_of(home, fabuwenan.SKILL, "001-v1")["项目"] == "p001"
    assert brain.read_field(record, "项目") == "p001"
    assert len(xiangmu.find(home)) == 1
    assert any(
        item.path.startswith("deliverables/mmb-fabuwenan/") for item in xiangmu.聚合(home, "p001")["制作"]
    )


def test_统一封面生图版_清单带项目(home: Path) -> None:
    initialize(home)
    xiangmu.new(home, "封面项目", platform="小红书")
    order = fengmian.GeneratedOrder(
        title="封面项目",
        style="网感爆款",
        person="",
        materials=(),
        image="",
        subtitle="",
        items=(),
        number="",
        number_note="",
    )

    fengmian.generate(home, "fengmian", FENGMIAN_SKILL, order)

    older = list((deliverable.folder(home) / "mmb-fengmian").glob("*/manifest.json"))
    assert len(older) == 1
    manifest = json.loads(older[0].read_text(encoding="utf-8"))
    assert manifest["项目"] == "p001"
    assert len(xiangmu.find(home)) == 1
    assert any(
        item.path.startswith("deliverables/mmb-fengmian/") for item in xiangmu.聚合(home, "p001")["制作"]
    )


# ---- 统一封面引擎：默认抽帧渲染横竖两张，清单都带项目 ----


HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
HAS_BROWSER = fengmian.find_browser() is not None
needs_cover = pytest.mark.skipif(not (HAS_FFMPEG and HAS_BROWSER), reason="这台机器没有 ffmpeg 或没有能出图的浏览器")


@needs_cover
def test_统一封面渲染_横竖两张都带项目并挂上内容记录(tmp_path: Path, home: Path) -> None:
    initialize(home)
    sample = tmp_path / "成片.mp4"
    done = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "color=c=red:s=540x960:r=12:d=3",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=540x960:r=12:d=2",
            "-filter_complex",
            "[0][1]concat=n=2:v=1:a=0,format=yuv420p",
            str(sample),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    xiangmu.new(home, "封面成片", platform="抖音")
    script = FENGMIAN_SKILL / "scripts" / "fengmian.py"
    cover_dir = tmp_path / "统一封面"
    assert run_python(script, "frames", str(sample), "--工程", str(cover_dir)).code == 0
    done_render = run_python(
        script,
        "render",
        str(cover_dir),
        "--竖帧",
        "1",
        "--横帧",
        "2",
        "--标题",
        "小老板也能用AI省人力",
        "--项目",
        "p001",
    )
    assert done_render.code == 0, done_render.output
    manifests = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (deliverable.folder(home) / "mmb-fengmian").glob("*/manifest.json")
    ]
    assert len(manifests) == 1
    assert {entry["方向"] for entry in manifests[0]["封面"]} == {"竖", "横"}
    for manifest in manifests:
        assert manifest["项目"] == "p001", manifest
    assert xiangmu.page(home, "p001").links  # 两份封面都挂上了
