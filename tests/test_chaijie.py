"""拆解：元数据、关键帧与联系单、转写接缝、大脑对标档案与报告。

全部离线：视频用 ffmpeg 现场合成的小样，转写用固定 JSON，不发任何网络请求、不跑真 whisper。
真 whisper 的冒烟要模型，不在 CI 里跑；下载也不在这里——拆解只读本地视频。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, run_python
from mmb import brain, chaijie, deliverable, zhuanxie

SCRIPT = REPO_ROOT / "skills" / "chaijie" / "mmb-chaijie" / "scripts" / "chaijie.py"
DUIBIAO = Path(".mmb") / "brain" / "duibiao"
DELIVERABLES = Path(".mmb") / "deliverables" / "mmb-baogao"
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
LINK = "https://www.douyin.com/video/7123456789012345678"

TRANSCRIPT = {
    "source": "作品.mp4",
    "model": "fixture",
    "language": "zh",
    "duration": 4.0,
    "prompt": "以下是普通话口播，用简体中文。",
    "segments": [
        {
            "start": 0.0,
            "end": 1.5,
            "text": "先别急着做内容，先看这一步。",
            "words": [
                {"word": "先", "start": 0.0, "end": 0.2, "probability": 1.0},
                {"word": "别急", "start": 0.2, "end": 0.6, "probability": 1.0},
                {"word": "着", "start": 0.6, "end": 0.8, "probability": 1.0},
                {"word": "做内容", "start": 0.8, "end": 1.5, "probability": 1.0},
            ],
        },
        {
            "start": 3.2,
            "end": 4.0,
            "text": "觉得有用就点赞关注。",
            "words": [
                {"word": "觉得", "start": 3.2, "end": 3.5, "probability": 1.0},
                {"word": "有用", "start": 3.5, "end": 3.8, "probability": 1.0},
                {"word": "点赞", "start": 3.8, "end": 3.9, "probability": 1.0},
                {"word": "关注", "start": 3.9, "end": 4.0, "probability": 1.0},
            ],
        },
    ],
}


def make_video(tmp_path: Path) -> Path:
    """合成一条 4 秒、竖屏、H.264 的小样；不联网、不依赖真实视频。"""
    video = tmp_path / "作品.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=25",
            "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", "3M", str(video),
        ],
        check=True,
    )
    return video


def write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def init_brain(home: Path) -> None:
    """把大脑建好并标成已初始化——拆解存结论要求先初始化。"""
    brain.make_skeleton(home)
    user = home / ".mmb" / "brain" / "USER.md"
    brain.write(user, brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"))


def analysis_data() -> dict[str, object]:
    return {
        "标题": "小店主用 AI 理账",
        "作者": "小美",
        "一句话结论": "把结论放在第一句，是这个视频留人的关键。",
        "钩子": {
            "类型": "结论前置 + 痛点",
            "开头": "先别急着做内容，先看这一步。",
            "分析": "第一句先拦住动作，再给一个具体步骤，观众想知道是哪一步。",
            "四维": [
                {"维度": "口播钩", "权重": 50, "理由": "结论前置"},
                {"维度": "视觉钩", "权重": 20, "理由": "真人出镜"},
                {"维度": "文字钩", "权重": 20, "理由": "字幕关键词高亮"},
                {"维度": "剧情钩", "权重": 10, "理由": "步骤悬念"},
            ],
        },
        "结构": {
            "骨架": "结论 → 方法 → CTA",
            "分段": [
                {"起": 0.0, "止": 1.5, "功能": "定调", "关键动作": "先拦住动作", "原句": "先别急着做内容"},
                {"起": 1.5, "止": 3.2, "功能": "方法", "关键动作": "给具体一步", "原句": "先看这一步"},
                {"起": 3.2, "止": 4.0, "功能": "CTA", "关键动作": "求点赞关注", "原句": "觉得有用就点赞关注"},
            ],
            "节奏": "快：短句，几乎没有铺垫。",
            "信息密度": "高：四秒里给了一个动作和一个理由。",
            "CTA": {"位置": "结尾 3.2–4.0 秒", "原句": "觉得有用就点赞关注", "分析": "用一句轻 CTA 收尾，不打断内容。"},
        },
        "可复刻": ["第一句先拦住动作，再给步骤"],
        "不要照抄": ["具体收入数字"],
        "关键帧": [{"文件": "frames/开头-01.jpg", "说明": "开场真人出镜"}],
        "账号": {
            "定位": "帮小店主用 AI 省时间",
            "内容主线": "一条视频教一个动作",
            "钩子习惯": "结论前置 + 痛点",
            "结构习惯": "结论 → 方法 → CTA",
            "节奏与CTA": "短句快节奏，结尾轻 CTA",
            "值得学": "第一句先拦住动作",
            "不要照抄": "具体收入数字",
        },
        "分析边界": "公开互动数据未获取；这是单条拆解，不是账号诊断。",
    }


def prepare(transcript: bool = True, home: Path | None = None, tmp_path: Path | None = None) -> chaijie.Work:
    assert home is not None and tmp_path is not None
    video = make_video(tmp_path)
    path = write_json(tmp_path / "转写.json", TRANSCRIPT) if transcript else None
    return chaijie.prepare(home, video, link=LINK, transcript_file=path)


# ---- 工程：元数据、关键帧、联系单 ----


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_准备_认出平台与作品_抽关键帧并拼联系单(home: Path, tmp_path: Path) -> None:
    work = prepare(home=home, tmp_path=tmp_path)

    assert work.key == "douyin-7123456789012345678"
    assert work.metadata["platform"] == "douyin"
    assert work.metadata["content_id"] == "7123456789012345678"
    assert work.directory == home / ".mmb" / "work" / "chaijie" / work.key
    kinds = [frame.kind for frame in work.frames]
    assert kinds.count("开头") == 3
    assert kinds.count("均匀") == 9
    assert len(kinds) >= 12  # 开头 3 + 均匀 9；有硬切时再多出场景帧
    assert (work.directory / "frames" / "开头-01.jpg").is_file()
    assert (work.directory / "联系单.jpg").is_file()
    assert (work.directory / "工程.json").is_file()
    assert (work.directory / "分析模板.json").is_file()
    assert work.transcript is not None and work.transcript.name == "转写.json"

    template = json.loads((work.directory / "分析模板.json").read_text(encoding="utf-8"))
    assert template["标题"] == "作品 7123456789012345678"
    assert template["钩子"]["四维"]


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_元数据文件_作者与互动数据照契约带进来(home: Path, tmp_path: Path) -> None:
    video = make_video(tmp_path)
    metadata = {
        "platform": "xiaohongshu",
        "content_id": "64f0abc123456789",
        "author": "小美",
        "metrics": {"点赞": 1200},
        "media": {"path": "/旧的/作品.mp4", "duration": 4.0, "width": 320, "height": 568, "codec": "h264", "size": 1},
    }
    work = chaijie.prepare(home, video, metadata_file=write_json(tmp_path / "元数据.json", metadata))

    assert work.metadata["author"] == "小美"
    assert work.metadata["metrics"] == {"点赞": 1200}
    assert work.metadata["platform"] == "xiaohongshu"
    media = work.metadata["media"]
    assert isinstance(media, dict) and media["path"] == str(video.resolve())


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_场景切换检测_硬切能认出来(tmp_path: Path) -> None:
    video = tmp_path / "切.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=red:s=320x568:d=2",
            "-f", "lavfi", "-i", "color=c=blue:s=320x568:d=2",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video),
        ],
        check=True,
    )

    times = chaijie.detect_scenes(video)

    assert any(abs(moment - 2.0) < 0.4 for moment in times), times


# ---- 转写接缝与指标 ----


def test_固定转写_读出开头三秒_长停顿与CTA(tmp_path: Path) -> None:
    transcript = chaijie.load_transcript(write_json(tmp_path / "转写.json", TRANSCRIPT))

    metrics = chaijie.analyse(transcript, 4.0, ())

    assert metrics.opening_text == "先别急着做内容"
    assert metrics.opening_chars == 7
    assert metrics.chars > metrics.opening_chars
    assert metrics.wpm > 0
    assert metrics.pauses and abs(metrics.pauses[0].start - 1.5) < 0.01
    assert {hit.word for hit in metrics.cta_hits} >= {"点赞", "关注"}
    assert metrics.scene_count == 0


def test_转写形状不对_中文说清是哪一句(tmp_path: Path) -> None:
    broken = {"segments": [{"start": 2.0, "end": 1.0, "text": "倒过来"}]}
    path = write_json(tmp_path / "转写.json", broken)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.load_transcript(path)

    assert "结束时间早于开始时间" in str(found.value)


def test_开头三秒只算窗口里的词_长句按词截断(tmp_path: Path) -> None:
    """一句从 0 秒说到 8 秒：开头 3 秒的指标只能算前三秒，不能把整句都算进去。"""
    names = ["一", "二", "三", "四", "五", "六", "七", "八"]
    data = {
        "duration": 8.0,
        "segments": [
            {
                "start": 0.0,
                "end": 8.0,
                "text": "".join(names),
                "words": [
                    {"word": name, "start": float(index), "end": float(index + 1), "probability": 1.0}
                    for index, name in enumerate(names)
                ],
            }
        ],
    }
    transcript = chaijie.load_transcript(write_json(tmp_path / "转写.json", data))

    metrics = chaijie.analyse(transcript, 8.0, ())

    assert metrics.opening_text == "一二三"
    assert metrics.opening_chars == 3
    assert metrics.chars == 8


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_转写缺包_原样给中文引导(home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = prepare(home=home, tmp_path=tmp_path)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise zhuanxie.TranscribeError("这台机器上还没有 faster-whisper（转写用的 Python 包）。")

    monkeypatch.setattr(zhuanxie, "transcribe", fail)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.transcribe_work(home, work, "small", False)

    assert "faster-whisper" in str(found.value)


# ---- 分析结论的校验 ----


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_分段重叠_拒绝并说清是哪两段(home: Path, tmp_path: Path) -> None:
    work = prepare(home=home, tmp_path=tmp_path)
    data = analysis_data()
    structure = data["结构"]
    assert isinstance(structure, dict)
    structure["分段"] = [
        {"起": 0.0, "止": 3.0, "功能": "前", "关键动作": "", "原句": ""},
        {"起": 2.0, "止": 4.0, "功能": "后", "关键动作": "", "原句": ""},
    ]
    path = write_json(tmp_path / "分析.json", data)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.load_analysis(path, work)

    assert "重叠" in str(found.value)


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_分段从片尾之后开始_拒绝(home: Path, tmp_path: Path) -> None:
    work = prepare(home=home, tmp_path=tmp_path)
    data = analysis_data()
    structure = data["结构"]
    assert isinstance(structure, dict)
    structure["分段"] = [{"起": 4.2, "止": 5.0, "功能": "尾巴", "关键动作": "", "原句": ""}]
    path = write_json(tmp_path / "分析.json", data)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.load_analysis(path, work)

    assert "片尾" in str(found.value)


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_关键帧不在工程里_拒绝(home: Path, tmp_path: Path) -> None:
    work = prepare(home=home, tmp_path=tmp_path)
    data = analysis_data()
    data["关键帧"] = [{"文件": "../../外面.jpg", "说明": "越界"}]
    path = write_json(tmp_path / "分析.json", data)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.load_analysis(path, work)

    assert "工程目录" in str(found.value)


# ---- 保存：大脑两页 + 报告 ----


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_保存_写对标账号与对标视频_报告进工作台(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    analysis = write_json(tmp_path / "分析.json", analysis_data())

    saved = chaijie.save(home, work, analysis)

    video_page = home / DUIBIAO / "视频-douyin-7123456789012345678.md"
    account_page = home / DUIBIAO / "账号-douyin-小美.md"
    assert saved.video_page == video_page and saved.account_page == account_page
    assert saved.report == home / DELIVERABLES / "001-v1" / "index.html"
    assert video_page.is_file() and account_page.is_file()

    assert brain.read_field(video_page, "页面") == "对标视频"
    assert brain.read_field(video_page, "平台") == "douyin"
    assert brain.read_field(video_page, "作者") == "小美"
    assert brain.read_field(video_page, "钩子类型") == "结论前置 + 痛点"
    assert brain.read_field(video_page, "结构骨架") == "结论 → 方法 → CTA"
    assert brain.read_field(video_page, "CTA位置") == "结尾 3.2–4.0 秒"
    assert (brain.read_field(video_page, "报告") or "").startswith("deliverables/mmb-baogao/")
    assert brain.read_field(account_page, "页面") == "对标账号"
    assert brain.read_field(account_page, "拆解视频数") == "1"
    assert "小店主用 AI 理账" in video_page.read_text(encoding="utf-8")
    assert "把结论放在第一句" in video_page.read_text(encoding="utf-8")

    manifest = json.loads((saved.report.parent / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "报告"
    assert manifest["skill"] == "mmb-baogao"
    assert manifest["模板"] == "report-template-v1"
    assert "brain/duibiao/视频-douyin-7123456789012345678.md" in manifest["大脑页面"]
    assert "brain/duibiao/账号-douyin-小美.md" in manifest["大脑页面"]

    html = saved.report.read_text(encoding="utf-8")
    siblings = [item.name for item in saved.report.parent.iterdir()]
    assert deliverable.self_contained(html, siblings) == [], deliverable.self_contained(html, siblings)
    for wanted in (
        "小店主用 AI 理账",
        "先别急着做内容",
        "结论 → 方法 → CTA",
        "点赞关注",
        "TEARDOWN",
        "画面系统与贴片语法",
        "data:image/jpeg;base64,",
    ):
        assert wanted in html, wanted
    for wanted in ("开场-01.jpg", "关键帧-01.jpg", "联系单.jpg"):
        assert (saved.report.parent / wanted).is_file(), wanted
    if saved.pdf is not None:
        assert manifest["PDF文件"] == saved.pdf.name
        assert saved.pdf.is_file()
        assert saved.pdf.read_bytes().startswith(b"%PDF-")
        assert saved.pdf.stat().st_size > 15 * 1024
        assert saved.work_pdf is not None and saved.work_pdf.is_file()
    assert any("拆解" in entry for entry in brain.recent_log_entries(home))


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_同一视频再拆_更新同一页_时间线追加_报告下一版(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    first = chaijie.save(home, work, write_json(tmp_path / "分析1.json", analysis_data()))

    changed = analysis_data()
    changed["一句话结论"] = "第二遍拆，重点看第一句怎么留住人。"
    second = chaijie.save(home, work, write_json(tmp_path / "分析2.json", changed))

    assert second.video_page == first.video_page
    assert second.account_page == first.account_page
    assert second.version == first.version + 1
    videos = list((home / DUIBIAO).glob("视频-*.md"))
    assert len(videos) == 1
    text = videos[0].read_text(encoding="utf-8")
    assert text.count("## 时间线") == 1
    assert "第二遍拆" in text
    assert timeline_entries(videos[0]) == 2
    assert brain.read_field(videos[0], "拆解视频数") is None  # 视频页不写账号的计数字段
    account = home / DUIBIAO / "账号-douyin-小美.md"
    assert brain.read_field(account, "拆解视频数") == "1"
    assert timeline_entries(account) == 2


def timeline_entries(path: Path) -> int:
    lines = path.read_text(encoding="utf-8").splitlines()
    span = brain.section_span(lines, brain.TIMELINE_HEADING)
    assert span is not None
    index, end = span
    return sum(1 for row in lines[index + 1 : end] if row.strip().startswith("- "))


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_分析不合格_中文说清_不写大脑(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    data = analysis_data()
    data["作者"] = ""
    data["可复刻"] = []

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.save(home, work, write_json(tmp_path / "分析.json", data))

    assert "作者" in str(found.value)
    assert list((home / DUIBIAO).glob("*.md")) == []


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_大脑没初始化_拒绝保存并请先采访(home: Path, tmp_path: Path) -> None:
    work = prepare(home=home, tmp_path=tmp_path)

    with pytest.raises(chaijie.ChaijieError) as found:
        chaijie.save(home, work, write_json(tmp_path / "分析.json", analysis_data()))

    assert "mmb-caifang" in str(found.value)


# ---- 命令行 ----


@pytest.fixture
def chaijie_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的拆解启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_命令行_不带参数_摆出三步_不写文件(home: Path, chaijie_cli: Callable[..., RunResult]) -> None:
    result = chaijie_cli()

    assert result.code == 0, result.output
    assert "三步" in result.output and "ffmpeg" in result.output and "faster-whisper" in result.output
    assert "Traceback" not in result.output
    assert not (home / ".mmb" / "brain").exists(), "只是摆出来看看，不写任何东西"


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_命令行_准备到保存_全离线跑通(home: Path, tmp_path: Path, chaijie_cli: Callable[..., RunResult]) -> None:
    init_brain(home)
    video = make_video(tmp_path)
    transcript = write_json(tmp_path / "转写.json", TRANSCRIPT)
    analysis = write_json(tmp_path / "分析.json", analysis_data())

    prepared = chaijie_cli("--prepare", str(video), "--link", LINK, "--transcript", str(transcript))
    assert prepared.code == 0, prepared.output
    assert "工程建好了" in prepared.output and "联系单" in prepared.output
    workdir = home / ".mmb" / "work" / "chaijie" / "douyin-7123456789012345678"
    assert (workdir / "工程.json").is_file()

    saved = chaijie_cli("--save", str(workdir), "--analysis", str(analysis))

    assert saved.code == 0, saved.output
    assert "拆解完成" in saved.output and "报告" in saved.output
    assert list((home / DELIVERABLES).glob("001-v1/manifest.json"))
    assert "Traceback" not in saved.output


def test_大脑页面带_BOM_照样更新_写回不带_BOM(tmp_path: Path) -> None:
    """会员用记事本存过的大脑页面可能带 UTF-8 BOM：不能因此报「这一页被改坏了」。"""
    page = tmp_path / "视频.md"
    text = (
        '---\n页面: "对标视频"\n标题: "旧"\n---\n\n# 对标视频\n\n'
        "## 时间线\n\n- 2026-12-12 旧。\n"
    )
    page.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))

    chaijie._write_brain_page(page, {"页面": "对标视频", "标题": "新"}, "对标视频", [], "2026-12-13 新。", False)

    assert brain.read_field(page, "标题") == "新"
    assert not page.read_bytes().startswith(b"\xef\xbb\xbf"), "MMB 写出来的页面不带 BOM"


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_命令行_render_editorial_直接渲染杂志风模型并写入大脑与工作台(
    home: Path, tmp_path: Path, chaijie_cli: Callable[..., RunResult]
) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    model = {
        "title": "视频号口播爆款拆解",
        "platform": "douyin",
        "platform_label": "抖音",
        "content_id": "7123456789012345678",
        "deck": "先抛判断再给步骤，最后用轻 CTA 收尾。",
        "meta": [{"label": "作者", "value": "野蛮测试账号"}, {"label": "时长", "value": "4.0 秒"}],
        "verdict": "开场 3 秒结论前置是核心留人点。",
        "evidence": [{"image": "frames/开头-01.jpg", "alt": "开场", "title": "0-3s 开场", "caption": "人物直视镜头"}],
        "visual_system": {
            "intro": "固定中近景 + 大字标题",
            "stats": [{"value": "1 处", "label": "硬切", "note": "干净利落"}],
            "layers": [{"index": "L01", "name": "主体层", "role": "出镜口播"}],
            "devices": [{"time": "0:00–0:03", "name": "大字标题", "purpose": "定调", "structure": "白字黑边"}],
            "rhythm": [{"time": "0:00–0:04", "base": "中近景", "change": "节奏紧凑", "information": "定调与 CTA"}],
            "best_practices": [{"status": "good", "name": "视觉层级", "verdict": "清晰", "action": "保持"}],
        },
        "hook": {
            "name": "结论前置钩",
            "insight": "第一句抛判断。",
            "dimensions": [{"name": "口播钩", "weight": 60, "note": "主驱动"}],
        },
        "beats": [{"time": "0:00–0:04", "title": "全片", "text": "结论前置 + 轻 CTA"}],
        "formula": ["结论前置", "具体动作", "轻 CTA"],
        "mechanics": [{"title": "短句定调", "text": "一句记住"}],
        "storyboard": {"image": "联系单.jpg", "alt": "联系单", "intro": "全片帧", "notes": []},
        "copyable": ["开头第一句给结论"],
        "avoid": ["照抄个人经历"],
        "transcript": [{"time": "0:00", "text": "先别急着做内容，先看这一步。"}],
        "scope": "单条拆解，不代表商业表现。",
    }
    model_path = write_json(work.directory / "report-model-v1.json", model)

    rendered = chaijie_cli("--render-editorial", str(work.directory), "--model", str(model_path), "--skip-pdf")

    assert rendered.code == 0, rendered.output
    assert "拆解完成" in rendered.output and "杂志风模板" in rendered.output
    manifest_files = list((home / DELIVERABLES).glob("001-v1/manifest.json"))
    assert len(manifest_files) == 1
    manifest = json.loads(manifest_files[0].read_text(encoding="utf-8"))
    assert manifest["模板"] == "report-template-v1"
    assert "brain/duibiao/视频-douyin-7123456789012345678.md" in manifest["大脑页面"]
    assert "brain/duibiao/账号-douyin-野蛮测试账号.md" in manifest["大脑页面"]
    html = (manifest_files[0].parent / "index.html").read_text(encoding="utf-8")
    assert "视频号口播爆款拆解" in html
    assert "data:image/jpeg;base64," in html


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_save_直接兼容原版_report_model_v1(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    model = {
        "title": "直接传入杂志风模型",
        "deck": "验证 --save --analysis 也能直接认 report-model-v1.json。",
        "meta": [{"label": "作者", "value": "小美"}],
        "verdict": "原版模型直接走杂志风模板渲染。",
        "hook": {"name": "反差钩", "insight": "反常识", "dimensions": [{"name": "口播钩", "weight": 50}]},
        "beats": [{"time": "0:00–0:04", "title": "开头", "text": "抛出反差"}],
        "formula": ["反差", "论证"],
        "mechanics": [{"title": "反差", "text": "打破预期"}],
        "copyable": ["反常识开头"],
        "avoid": ["编造数据"],
        "transcript": [{"time": "0:00", "text": "先别急着做内容。"}],
        "scope": "单条拆解。",
    }
    model_path = write_json(work.directory / "custom-model.json", model)

    saved = chaijie.save(home, work, model_path, skip_pdf=True)

    assert saved.title == "直接传入杂志风模型"
    assert saved.video_page is not None and saved.video_page.is_file()
    assert saved.account_page is not None and saved.account_page.is_file()
    html = saved.report.read_text(encoding="utf-8")
    assert "TEARDOWN" in html and "直接传入杂志风模型" in html


# ---- 票 72：结构化字段写进大脑对标视频 ----


def full_analysis_data() -> dict[str, object]:
    """在基础分析上补齐飞书 14 项要的结构化字段。"""
    data = analysis_data()
    data.update(
        {
            "发布日期": "2026-01-01",
            "互动数据": {"播放量": 50000, "点赞": 1},
            "赛道": "AI 工具",
            "核心观点": "用一张进货单讲清 AI 怎么替小店主理账",
            "金句": ["先把结论放第一句"],
            "使用案例": ["早餐店老板用进货单理账"],
            "名人名言": ["不测量就无法改进 —— 德鲁克"],
            "标签": ["AI", "早餐"],
        }
    )
    return data


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_保存_结构化字段写进对标视频_元数据优先_缺的写未获取(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    video = make_video(tmp_path)
    metadata = {
        "platform": "douyin",
        "content_id": "7123456789012345678",
        "author": "小美",
        "title": "小店主用 AI 理账",
        "source_url": LINK,
        "published_at": "2026-10-15",
        "metrics": {"likes": 1200, "收藏": 88, "comments": 9, "shares": 7},
        "media": {"path": str(video), "duration": 4.0, "width": 320, "height": 568, "codec": "h264", "size": 1},
    }
    work = chaijie.prepare(
        home,
        video,
        metadata_file=write_json(tmp_path / "元数据.json", metadata),
        transcript_file=write_json(tmp_path / "转写.json", TRANSCRIPT),
    )
    analysis = write_json(tmp_path / "分析.json", full_analysis_data())

    saved = chaijie.save(home, work, analysis)

    assert saved.video_page is not None and saved.account_page is not None
    video_page = saved.video_page
    assert brain.read_field(video_page, "原视频链接") == LINK
    assert brain.read_field(video_page, "来源链接") == LINK
    assert brain.read_field(video_page, "发布日期") == "2026-10-15"
    assert brain.read_field(video_page, "播放量") == "50000"
    assert brain.read_field(video_page, "点赞") == "1200"
    assert brain.read_field(video_page, "收藏") == "88"
    assert brain.read_field(video_page, "转发") == "7"
    assert brain.read_field(video_page, "评论") == "9"
    assert brain.read_field(video_page, "赛道") == "AI 工具"
    assert brain.read_field(video_page, "核心观点") == "用一张进货单讲清 AI 怎么替小店主理账"
    assert brain.read_field(video_page, "开头第一句话") == "先别急着做内容，先看这一步。"
    assert brain.read_list(video_page, "金句") == ["先把结论放第一句"]
    assert brain.read_list(video_page, "使用案例") == ["早餐店老板用进货单理账"]
    assert brain.read_list(video_page, "名人名言") == ["不测量就无法改进 —— 德鲁克"]
    assert brain.read_list(video_page, "标签") == ["AI", "早餐"]
    text = video_page.read_text(encoding="utf-8")
    for wanted in ("## 拆解信息", "发布日期：2026-10-15", "播放量：50000", "点赞：1200", "金句：先把结论放第一句"):
        assert wanted in text, wanted

    account_page = saved.account_page
    assert brain.read_field(account_page, "定位") == "帮小店主用 AI 省时间"
    assert brain.read_field(account_page, "内容主线") == "一条视频教一个动作"
    assert brain.read_field(account_page, "钩子习惯") == "结论前置 + 痛点"
    assert brain.read_field(account_page, "结构习惯") == "结论 → 方法 → CTA"


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_保存_缺少结构化字段如实写未获取_不编造(home: Path, tmp_path: Path) -> None:
    init_brain(home)
    work = prepare(home=home, tmp_path=tmp_path)
    analysis = write_json(tmp_path / "分析.json", analysis_data())

    saved = chaijie.save(home, work, analysis)

    assert saved.video_page is not None
    page = saved.video_page
    assert brain.read_field(page, "原视频链接") == LINK
    for key in ("发布日期", "播放量", "点赞", "收藏", "转发", "评论", "赛道", "核心观点"):
        assert brain.read_field(page, key) == "未获取", key
    assert brain.read_field(page, "开头第一句话") == "先别急着做内容，先看这一步。"
    assert brain.read_list(page, "金句") == []
    assert brain.read_list(page, "使用案例") == []
    assert brain.read_list(page, "名人名言") == []
    assert brain.read_list(page, "标签") == []
    text = page.read_text(encoding="utf-8")
    assert "发布日期：未获取" in text
    assert "播放量：未获取" in text
    assert "金句：未获取" in text
