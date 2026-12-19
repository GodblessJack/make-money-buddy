"""剪口播：录好的口播素材剪掉气口、重复与口误，出同比例净剪成片。只测对外行为——
运行启动脚本后看到什么、工程目录里出现了什么、成片量出来是什么。

一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude、~/.codex。启动脚本开头会顺手查一次更新，
测试里先把「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求、不下载模型。

样本媒体用 ffmpeg 现场合成（正弦音 + 静音段），不依赖任何真实视频；真 faster-whisper 的
冒烟测试默认跳过（要跑设 MMB_TEST_WHISPER=1），CI 里绝不下载模型。
"""

from __future__ import annotations

import json
import os
import shutil
import site
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain as brain_mod
from mmb import fusion
from mmb import shipin as shipin_mod

# 真身仓库的解释器环境里 faster-whisper 装在哪、模型缓存在哪（冒烟测试用；测试运行时家目录是假的）。
REAL_USER_SITE = site.getusersitepackages()
REAL_HF_CACHE = Path(os.environ.get("HF_HOME", str(Path.home() / ".cache" / "huggingface")))

SCRIPT = REPO_ROOT / "skills" / "jianji" / "mmb-jianji-koubo" / "scripts" / "jianji.py"
BRAIN = Path(".mmb") / "brain"

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
ffmpeg_required = pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")

# 真 faster-whisper 的冒烟：默认跳过。CI 里没有 faster-whisper，也绝不下载模型。
WHISPER_SMOKE = pytest.mark.skipif(
    not __import__("os").environ.get("MMB_TEST_WHISPER"), reason="真 faster-whisper 的冒烟测试默认跳过（MMB_TEST_WHISPER=1 才跑）"
)


@pytest.fixture
def jianji(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的剪口播启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def initialize(home: Path, speed: str | None = None, denoise: str | None = None) -> None:
    """造一个已经初始化过的大脑：画像 + 账号档案（品牌名、定位、专名表；可选倍速与降噪）。"""
    root = home / BRAIN
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-12\"\n---\n\n# 画像\n\n## 口吻与禁忌\n\n- 像跟朋友聊天\n",
        encoding="utf-8",
    )
    extra = f'默认倍速: "{speed}"\n' if speed else ""
    extra += f'降噪: "{denoise}"\n' if denoise else ""
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n品牌名: \"阿珍\"\n定位: \"讲 AI 怎么帮开小店的省力气\"\n"
        f"{extra}更新: \"2026-12-12\"\n---\n\n"
        "# 账号档案\n\n## 专名表\n\n- WorkBuddy：别写成 Workbody\n\n## 时间线\n\n- 2026-12-12 首次使用，初始化完成。\n",
        encoding="utf-8",
    )


def make_sample(target: Path, duration: int = 10) -> Path:
    """现场合成一条竖屏口播样的素材：正弦音当说话，2–4 秒与 8 秒之后是静音（停顿）。"""
    done = subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-y",
            "-f", "lavfi", "-i", f"color=c=teal:s=320x568:r=12:d={duration}",
            "-f", "lavfi", "-i", f"aevalsrc='sin(440*2*PI*t)*if(between(t\\,2\\,4)+gt(t\\,{duration - 2})\\,0\\,1)':s=44100:d={duration}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(target),
        ],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return target


def probe(video: Path) -> Any:
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)],
        capture_output=True, encoding="utf-8", errors="replace", check=True,
    )
    return json.loads(done.stdout)


def video_stream(data: Any) -> Any:
    return next(stream for stream in data["streams"] if stream["codec_type"] == "video")


def write_words(target: Path, words: list[tuple[str, float, float]]) -> None:
    """把一串词写成转写结果的 JSON（原片转写、成片重转写都是这个形状）。"""
    data = {
        "source": "样本",
        "model": "small",
        "language": "zh",
        "duration": 10.0,
        "segments": [
            {
                "start": start,
                "end": end,
                "text": text,
                "words": [{"word": text, "start": start, "end": end, "probability": 0.9}],
            }
            for text, start, end in words
        ],
    }
    target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def write_transcript(project: Path) -> None:
    """造一份转写结果（词级时间戳的 JSON）：转写是上游，这里不需要真模型。

    词的时间对上样本的声音：0–2 秒在说话，2–4 秒安静，4–8 秒在说话；4.5 秒处有一处重复
    （「我们能把」说了两遍，前面那遍该删）。
    """
    write_words(
        project / "raw_transcript.json",
        [
            ("今天聊进货账", 0.0, 2.0),
            ("我们", 4.0, 4.2), ("能把", 4.2, 4.5),
            ("我们", 4.6, 4.8), ("能把", 4.8, 5.1),
            ("账理好", 5.2, 5.6), ("就这么简单", 6.0, 6.8),
        ],
    )


def test_大脑还没初始化_请会员先运行采访(home: Path, jianji: Callable[..., RunResult]) -> None:
    result = jianji()

    assert result.code == 0, result.output
    assert "大脑还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert "Traceback" not in result.output


def test_不带参数_把环境与账号档案的口径摆出来(home: Path, jianji: Callable[..., RunResult]) -> None:
    initialize(home)
    result = jianji()

    assert result.code == 0, result.output
    assert "MMB 剪口播" in result.output, result.output
    assert "ffmpeg" in result.output, result.output  # 环境检查（在或不在都有一行中文说明）
    assert "原速" in result.output and "降噪：关" in result.output, result.output  # 默认都关
    assert "WorkBuddy" in result.output, result.output  # 专名表摆出来了
    assert "init" in result.output and "verify" in result.output, result.output  # 工序摆出来了
    assert "Traceback" not in result.output


def test_账号档案开了倍速与降噪_摆出来的是开的(home: Path, jianji: Callable[..., RunResult]) -> None:
    initialize(home, speed="默认 1.1 倍速", denoise="开")
    result = jianji()

    assert result.code == 0, result.output
    assert "1.1 倍" in result.output and "降噪：开" in result.output, result.output


def test_账号档案写着保持原速_就是不加快_也不说看不懂(home: Path, jianji: Callable[..., RunResult]) -> None:
    """初始化没问倍速时，档案里写的是「保持原速」（ADR-0003：倍速不进纯剪默认）：照原速剪，不提醒会员改档案。"""
    initialize(home, speed="保持原速")
    result = jianji()

    assert result.code == 0, result.output
    assert "原速" in result.output and "看不懂" not in result.output, result.output


@ffmpeg_required
def test_账号档案写着保持原速_建工程写下的倍速是一倍(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    """出片照的是建工程时写下的 brief.json：初始化默认的「保持原速」落到这里必须是 1.0，成片才不会被加快。"""
    initialize(home, speed="保持原速")
    sample = make_sample(tmp_path / "进货账口播.mp4")

    result = jianji("init", str(sample))

    assert result.code == 0, result.output
    brief = json.loads((tmp_path / "进货账口播_剪辑" / "brief.json").read_text(encoding="utf-8"))
    assert brief["倍速"] == 1.0, brief


def test_env_只查环境(home: Path, jianji: Callable[..., RunResult]) -> None:
    initialize(home)
    result = jianji("env")

    assert result.code == 0, result.output
    assert "环境检查" in result.output and "ffmpeg" in result.output, result.output


def test_写错的用法_用中文说清楚(home: Path, jianji: Callable[..., RunResult]) -> None:
    initialize(home)
    result = jianji("胡乱写")

    assert result.code == 1, result.output
    assert "没有「胡乱写」这个用法" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_init_给素材建工程_原始视频只读(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home, speed="默认 1.1 倍速", denoise="开")
    sample = make_sample(tmp_path / "进货账口播.mp4")
    before = (sample.stat().st_mtime_ns, sample.stat().st_size)

    result = jianji("init", str(sample))

    assert result.code == 0, result.output
    project = tmp_path / "进货账口播_剪辑"
    assert (project / "probe.json").is_file() and (project / "brief.json").is_file(), result.output
    probed = json.loads((project / "probe.json").read_text(encoding="utf-8"))
    assert (probed["display_width"], probed["display_height"]) == (320, 568)
    assert "竖屏" in result.output, result.output
    brief = json.loads((project / "brief.json").read_text(encoding="utf-8"))
    assert brief["倍速"] == 1.1 and brief["降噪"] is True and brief["专名"] == ["WorkBuddy"], brief
    assert (sample.stat().st_mtime_ns, sample.stat().st_size) == before  # 原始视频只读：没写过一个字节
    # 再来一次：不推倒重来
    again = jianji("init", str(sample))
    assert again.code == 1 and "已经在了" in again.output, again.output


@ffmpeg_required
def test_init_素材不存在_说人话(home: Path, jianji: Callable[..., RunResult]) -> None:
    initialize(home)
    result = jianji("init", "/没有这个文件.mp4")

    assert result.code == 1 and "找不到这条素材" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_还不是工程就往下走_说清先建工程(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = jianji("ng", str(tmp_path))

    assert result.code == 1 and "还不是一个剪辑工程" in result.output, result.output


@ffmpeg_required
def test_transcribe_不认识的模型_说清楚有哪几个(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = jianji("transcribe", str(tmp_path), "--model", "banana")

    assert result.code == 1, result.output
    assert "没有「banana」这个模型" in result.output and "small" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_完整工序_扫候选_标注_剪辑表_成片_核对(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    """init →（造一份转写）→ ng → 逐条标决定 → apply → cut → verify：全程对外行为。

    样本 10 秒：2–4 秒、8–10 秒两处静音（各 2 秒），4.5 秒处一处「我们能把」重复。
    """
    initialize(home)
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播_剪辑"
    write_transcript(project)

    scanned = jianji("ng", str(project))
    assert scanned.code == 0, scanned.output
    assert "NG 候选" in scanned.output, scanned.output
    candidates_file = project / "ng-candidates.json"
    data = json.loads(candidates_file.read_text(encoding="utf-8"))
    kinds = [c["类型"] for c in data["候选"]]
    assert kinds.count("长停顿") == 2, data  # 两处 2 秒的静音
    assert "重复" in kinds, data  # 「我们能把」说了两遍
    assert all(c["决定"] == "待确认" for c in data["候选"])

    # agent 逐条标：重复剪（删前留后）；第一处停顿剪，第二处是情绪停顿不剪
    for candidate in data["候选"]:
        if candidate["类型"] == "重复" or (candidate["类型"] == "长停顿" and candidate["from"] < 3):
            candidate["决定"] = "剪"
        else:
            candidate["决定"] = "不剪"
    candidates_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    applied = jianji("apply", str(project))
    assert applied.code == 0, applied.output
    assert "剪辑表写好了" in applied.output, applied.output
    table = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    removed_kinds = [r["kind"] for r in table["removed"]]
    assert "重复" in removed_kinds and "长停顿" in removed_kinds, table
    # 重复删前留后：删掉的是前面那遍（4.0–4.5），不是后面那遍
    repeat = next(r for r in table["removed"] if r["kind"] == "重复")
    assert repeat["from"] == pytest.approx(4.0, abs=0.01) and repeat["to"] == pytest.approx(4.5, abs=0.01), repeat

    cut = jianji("cut", str(project))
    assert cut.code == 0, cut.output
    output = project / "cut.mp4"
    assert output.is_file()

    verified = jianji("verify", str(project))
    assert verified.code == 0, verified.output
    assert "核对通过" in verified.output, verified.output

    # 成片用 ffprobe 量：比例跟原素材一样（720 度旋转也没有，320x568 竖屏进竖屏出）
    data = probe(output)
    picture = video_stream(data)
    assert (picture["width"], picture["height"]) == (320, 568), picture
    assert any(stream["codec_type"] == "audio" for stream in data["streams"])
    # 时长：10 − 重复(0.5) − 停顿压缩(2−0.14) ≈ 7.64 秒
    duration = float(data["format"]["duration"])
    assert duration == pytest.approx(10 - 0.5 - (2 - 0.14), abs=0.5), duration

    # 工作日志留了一条
    log_pages = list((home / BRAIN / "log").glob("*.md"))
    assert log_pages and "剪口播" in log_pages[0].read_text(encoding="utf-8"), log_pages


@ffmpeg_required
def test_账号档案开了倍速_成片变短_时长照倍速算(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    """倍速与降噪默认关、账号档案可开：开了 1.1 倍，成片按 1.1 变速、verify 照样过。"""
    initialize(home, speed="默认 1.1 倍速")
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    data = json.loads((project / "ng-candidates.json").read_text(encoding="utf-8"))
    for candidate in data["候选"]:
        candidate["决定"] = "不剪"  # 一处也不剪：只看倍速
    (project / "ng-candidates.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert jianji("apply", str(project)).code == 0

    cut = jianji("cut", str(project))
    assert cut.code == 0, cut.output
    assert "1.1 倍速" in cut.output, cut.output
    verified = jianji("verify", str(project))
    assert verified.code == 0, verified.output
    duration = float(probe(project / "cut.mp4")["format"]["duration"])
    assert duration == pytest.approx(10 / 1.1, abs=0.5), duration


@ffmpeg_required
def test_候选文件被改坏了_说清是哪的毛病(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    data = json.loads((project / "ng-candidates.json").read_text(encoding="utf-8"))
    data["候选"][0]["决定"] = "随便"
    data["候选"].append({"id": "NG-99", "类型": "手动", "from": 6.0, "to": 5.0, "决定": "剪"})
    (project / "ng-candidates.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = jianji("apply", str(project))

    assert result.code == 1, result.output
    assert "from 要比 to 小" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_待确认的候选_不剪_但逐条摆出来(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0

    applied = jianji("apply", str(project))  # 一条也没标，全是待确认

    assert applied.code == 0, applied.output
    assert "待确认" in applied.output, applied.output
    assert "一段也没剪" in applied.output, applied.output


@ffmpeg_required
def cut_ready(home: Path, jianji: Callable[..., RunResult], tmp_path: Path, name: str = "口播") -> Path:
    """走完 init →（造转写）→ ng → 逐条标 → apply → cut → verify，返回工程目录。

    标的口径跟完整工序的测试一样：重复剪（删前留后），第一处停顿剪，第二处是情绪停顿不剪。
    """
    initialize(home)
    sample = make_sample(tmp_path / f"{name}.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / f"{name}_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    candidates_file = project / "ng-candidates.json"
    data = json.loads(candidates_file.read_text(encoding="utf-8"))
    for candidate in data["候选"]:
        if candidate["类型"] == "重复" or (candidate["类型"] == "长停顿" and candidate["from"] < 3):
            candidate["决定"] = "剪"
        else:
            candidate["决定"] = "不剪"
    candidates_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert jianji("apply", str(project)).code == 0
    assert jianji("cut", str(project)).code == 0
    assert jianji("verify", str(project)).code == 0
    return project


def write_cut_transcript(project: Path) -> None:
    """造成片的重新转写（回查的上游）：剪完该在的词都在（「我们能把」只剩后面那遍）。"""
    write_words(
        project / "cut_transcript.json",
        [
            ("今天聊进货账", 0.0, 2.0),
            ("我们", 2.7, 2.9), ("能把", 2.9, 3.2),
            ("账理好", 3.3, 3.7), ("就这么简单", 4.1, 4.9),
        ],
    )


@ffmpeg_required
@WHISPER_SMOKE
def test_真模型转写冒烟_本地手动跑(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真 faster-whisper 跑通整条转写命令。默认跳过；本机手动验证用（模型已缓存，不下载）。

    家目录是假的，所以把真身环境的两样指给子进程：用户级 site-packages（faster-whisper 装在那）
    与 Hugging Face 缓存（模型在那）。local_files_only 生效，不下载。
    """
    monkeypatch.setenv("PYTHONPATH", REAL_USER_SITE + os.pathsep + os.environ.get("PYTHONPATH", ""))
    monkeypatch.setenv("HF_HOME", str(REAL_HF_CACHE))
    initialize(home)
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播_剪辑"

    result = jianji("transcribe", str(project), "--model", "small")

    assert result.code == 0, result.output
    assert (project / "raw_transcript.json").is_file()


@ffmpeg_required
def test_qa_技术指标与成片回查_语义评分的话摆给agent(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path)
    write_cut_transcript(project)  # 回查的上游：重新转写（不信旧时间线），这里不需要真模型

    result = jianji("qa", str(project))

    assert result.code == 0, result.output
    assert "QA 量完了" in result.output and "成片回查" in result.output, result.output
    assert "一个不少" in result.output, result.output  # 该在的词都在
    assert "语义评分" in result.output and "qa-rules.md" in result.output, result.output  # 第二层是 agent 的活
    report = json.loads((project / "qa.json").read_text(encoding="utf-8"))
    assert report["回查"]["应有多少字"] == report["回查"]["对上"]
    assert report["剪点"] >= 1 and "背景跳动" in report, report
    assert "响度" in report and "真峰值" in report, report


@ffmpeg_required
def test_qa_成片还没有_说先剪(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播.mp4")
    assert jianji("init", str(sample)).code == 0

    result = jianji("qa", str(tmp_path / "口播_剪辑"))

    assert result.code == 1 and "先 cut" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_preview_审查页_交付说明_内容记录_再出是下一版(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path)
    write_cut_transcript(project)
    assert jianji("qa", str(project)).code == 0

    result = jianji("preview", str(project))

    assert result.code == 0, result.output
    assert "审查页出好了" in result.output and "第 1 版" in result.output, result.output
    # 交付说明：成片路径、删了什么、QA 数字、待确认风险、确认前的纪律
    assert "成片在哪" in result.output and "删了什么" in result.output, result.output
    assert "QA 数字" in result.output, result.output
    assert "不清理工程、不覆盖旧版本" in result.output, result.output
    # 交付物：自包含页面 + 成片大件 + 清单（类型「审查页」）
    placed = home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1"
    assert (placed / "index.html").is_file() and (placed / "成片.mp4").is_file()
    page = (placed / "index.html").read_text(encoding="utf-8")
    assert "<del>" in page and "data-t=" in page, page[:400]  # 剪掉的划线、留着的能定位
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "审查页" and manifest["编号"] == "001"
    # 内容记录：brain/shipin/001.md，阶段「剪辑」（问问读得到）
    record = home / ".mmb" / "brain" / "shipin" / "001.md"
    assert record.is_file()
    text = record.read_text(encoding="utf-8")
    assert '阶段: "剪辑"' in text and "审查页第 1 版" in text, text

    again = jianji("preview", str(project))  # 重出一版：同一编号下一版，旧的一版一个字节不动
    assert again.code == 0 and "第 2 版" in again.output, again.output
    assert (home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v2" / "index.html").is_file()
    assert (placed / "index.html").is_file()
    assert "审查页第 2 版" in record.read_text(encoding="utf-8")  # 内容记录只追加

    # 阶段只前进不倒退：复盘推进过的记录，重出一版审查页不拽回「剪辑」
    shipin_mod.update(record, {"阶段": "复盘"}, "2026-12-12 复盘：首日数据进。")
    third = jianji("preview", str(project))
    assert third.code == 0 and "第 3 版" in third.output, third.output
    assert brain_mod.read_field(record, "阶段") == "复盘"


@ffmpeg_required
def test_amend_恢复与剪_改剪辑表_旧的QA作废(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path)
    write_cut_transcript(project)
    assert jianji("qa", str(project)).code == 0

    # 会员标「别剪这段」：删掉的那遍「我们能把」（4.0–4.5）恢复
    restored = jianji("amend", str(project), "--恢复", "4.0-4.5")
    assert restored.code == 0, restored.output
    assert "恢复" in restored.output and "cut → verify → qa → preview" in restored.output, restored.output
    table = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    assert all(not (r["from"] == 4.0 and r["to"] == 4.5) for r in table["removed"]), table
    assert not (project / "qa.json").exists() and not (project / "cut_transcript.json").exists()  # 时间线变了，旧的作废

    # 会员标「该剪没剪」：6.0–6.8 的「就这么简单」剪掉
    cut = jianji("amend", str(project), "--剪", "6.0-6.8")
    assert cut.code == 0, cut.output
    table = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    assert any(r["kind"] == "手动" and r["from"] == 6.0 and r["to"] == 6.8 for r in table["removed"]), table


@ffmpeg_required
def test_amend_恢复一段没剪过的_照实说现在剪了哪些(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path)

    result = jianji("amend", str(project), "--恢复", "9.0-9.5")

    assert result.code == 1 and "恢复不了" in result.output, result.output
    assert "Traceback" not in result.output


@ffmpeg_required
def test_重跑cut_旧的QA与成片转写作废(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    """不信旧时间线：cut 重出了成片，旧的 qa.json 与 cut_transcript.json 都不能再信。"""
    project = cut_ready(home, jianji, tmp_path)
    write_cut_transcript(project)
    assert jianji("qa", str(project)).code == 0
    assert (project / "qa.json").is_file()

    again = jianji("cut", str(project))

    assert again.code == 0 and "作废" in again.output, again.output
    assert not (project / "qa.json").exists() and not (project / "cut_transcript.json").exists()


def test_amend_时间写错了_中文说清楚(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = jianji("amend", str(tmp_path), "--剪", "随便")

    assert result.code == 1 and "45.6-48.3" in result.output, result.output
    assert "Traceback" not in result.output


def test_amend_什么也不带_说清要带什么(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    initialize(home)
    result = jianji("amend", str(tmp_path))

    assert result.code == 1 and "--剪" in result.output and "--恢复" in result.output, result.output


# ---- 剪点光流融合：有 opencv 就补 8 帧过渡，没装或 --硬切 就退回硬切 ----

needs_cv2 = pytest.mark.skipif(not fusion.available(), reason="这台机器没有 opencv（opencv-python-headless）")


@needs_cv2
def test_光流融合_两帧之间补出过渡帧(tmp_path: Path) -> None:
    import cv2
    import numpy as np

    first = tmp_path / "a.png"
    last = tmp_path / "b.png"
    # 用 imencode().tofile 写：tmp_path 里带着中文测试名，Windows 上 cv2.imwrite 认不了非 ASCII 路径。
    cv2.imencode(".png", np.zeros((48, 32, 3), dtype=np.uint8))[1].tofile(str(first))
    cv2.imencode(".png", np.full((48, 32, 3), 255, dtype=np.uint8))[1].tofile(str(last))

    frames = fusion.bridge(first, last, tmp_path / "out", 8)

    assert len(frames) == 8 and all(frame.is_file() for frame in frames), frames


@needs_cv2
def test_光流融合_中文路径的帧读得进也写得回(tmp_path: Path) -> None:
    """中文用户名、中文桌面、`<视频名>_剪辑` 都会走到这里：Windows 上 imread/imwrite 认不了非 ASCII 路径，要绕开它们。"""
    import cv2
    import numpy as np

    source = tmp_path / "中文 素材"
    source.mkdir()
    first = source / "第一帧.png"
    last = source / "第二帧.png"
    cv2.imencode(".png", np.zeros((48, 32, 3), dtype=np.uint8))[1].tofile(str(first))
    cv2.imencode(".png", np.full((48, 32, 3), 255, dtype=np.uint8))[1].tofile(str(last))

    frames = fusion.bridge(first, last, tmp_path / "视频名_剪辑" / "过渡", 2)

    assert len(frames) == 2 and all(frame.is_file() for frame in frames), frames
    brightness = []
    for frame in frames:
        image = cv2.imdecode(np.fromfile(str(frame), dtype=np.uint8), cv2.IMREAD_COLOR)
        assert image is not None, f"{frame} 写出来了，读不回来"
        brightness.append(float(image.mean()))
    assert brightness[0] < brightness[1], brightness  # 越往后越接近后一帧（白）


@needs_cv2
def test_光流融合_帧文件坏了_报中文的FusionError不甩opencv的错(tmp_path: Path) -> None:
    first = tmp_path / "空的.png"
    first.write_bytes(b"")
    last = tmp_path / "好的.png"

    import cv2
    import numpy as np

    cv2.imencode(".png", np.zeros((48, 32, 3), dtype=np.uint8))[1].tofile(str(last))

    with pytest.raises(fusion.FusionError, match="读不出来"):
        fusion.bridge(first, last, tmp_path / "out", 2)


@ffmpeg_required
@needs_cv2
def test_剪点_有opencv就做光流融合_成片时长不变(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path)

    again = jianji("cut", str(project))  # 再出一遍，看它自己怎么说

    assert again.code == 0, again.output
    assert "处做了光流融合" in again.output and "按硬切拼接" not in again.output, again.output
    assert (project / "fusion").is_dir(), "过渡帧的工程目录没留下"
    duration = float(probe(project / "cut.mp4")["format"]["duration"])
    assert duration == pytest.approx(10 - 0.5 - (2 - 0.14), abs=0.5), duration  # 时长不变


@ffmpeg_required
def test_剪点_指定硬切_就不做光流融合(home: Path, jianji: Callable[..., RunResult], tmp_path: Path) -> None:
    project = cut_ready(home, jianji, tmp_path, name="口播硬切")

    hard = jianji("cut", str(project), "--硬切")

    assert hard.code == 0, hard.output
    assert "按硬切拼接（这次指定了 --硬切）" in hard.output and "处做了光流融合" not in hard.output, hard.output


# ---- 音频先行：init 缓存音频，纯音频快剪（cut-audio）与快审（qa-audio） ----


@ffmpeg_required
def test_init_一次抽声音并缓存_ng直接读缓存音频不碰原视频(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播音频缓存.mp4")

    inited = jianji("init", str(sample))
    assert inited.code == 0, inited.output
    project = tmp_path / "口播音频缓存_剪辑"
    cached = project / "audio.wav"
    assert cached.is_file(), f"init 没抽出缓存音频：{inited.output}"
    audio_info = probe(cached)
    stream = next(s for s in audio_info["streams"] if s["codec_type"] == "audio")
    assert int(stream["sample_rate"]) == 16000 and int(stream["channels"]) == 1, stream
    assert float(audio_info["format"]["duration"]) == pytest.approx(10.0, abs=0.4)

    # 挪走原视频，验证 ng 真读的是缓存 audio.wav 而不是重新解大视频
    sample.unlink()
    write_transcript(project)
    scanned = jianji("ng", str(project))
    assert scanned.code == 0, scanned.output
    data = json.loads((project / "ng-candidates.json").read_text(encoding="utf-8"))
    assert [c["类型"] for c in data["候选"]].count("长停顿") == 2, data


@ffmpeg_required
def test_cut_audio_只剪缓存音频_不碰原视频_支持倍速(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home, speed="默认 1.1 倍速")
    sample = make_sample(tmp_path / "口播音频快剪.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播音频快剪_剪辑"
    sample.unlink()  # 原视频挪走，证明 cut-audio 完全走缓存 audio.wav
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    candidates_file = project / "ng-candidates.json"
    data = json.loads(candidates_file.read_text(encoding="utf-8"))
    for candidate in data["候选"]:
        if candidate["类型"] == "重复" or (candidate["类型"] == "长停顿" and candidate["from"] < 3):
            candidate["决定"] = "剪"
        else:
            candidate["决定"] = "不剪"
    candidates_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert jianji("apply", str(project)).code == 0

    result = jianji("cut-audio", str(project))

    assert result.code == 0, result.output
    assert "剪后音频出来了" in result.output and "1.1 倍速" in result.output, result.output
    out = project / "cut-audio.m4a"
    assert out.is_file()
    info = probe(out)
    assert not any(s["codec_type"] == "video" for s in info["streams"]), "纯音频快剪不该有视频流"
    assert any(s["codec_type"] == "audio" for s in info["streams"])
    expected = (10 - 0.5 - (2 - 0.14)) / 1.1
    assert float(info["format"]["duration"]) == pytest.approx(expected, abs=0.4)


@ffmpeg_required
def test_qa_audio_快审音频_核对吞字残余气口与疑似重复_改剪后作废(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播音频快审.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播音频快审_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    candidates_file = project / "ng-candidates.json"
    data = json.loads(candidates_file.read_text(encoding="utf-8"))
    for candidate in data["候选"]:
        if candidate["类型"] == "重复" or (candidate["类型"] == "长停顿" and candidate["from"] < 3):
            candidate["决定"] = "剪"
        else:
            candidate["决定"] = "不剪"
    candidates_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert jianji("apply", str(project)).code == 0

    # 还没剪音频时直接 qa-audio：中文说先 cut-audio
    before = jianji("qa-audio", str(project))
    assert before.code == 1 and "先 cut-audio" in before.output, before.output

    assert jianji("cut-audio", str(project)).code == 0
    # 模拟重转写发现：缺了「进货账」且残留一处「账理好」重复
    write_words(
        project / "cut_audio_transcript.json",
        [
            ("今天聊", 0.0, 1.0),
            ("我们", 2.7, 2.9), ("能把", 2.9, 3.2),
            ("账理好", 3.3, 3.7), ("账理好", 3.7, 4.1), ("就这么简单", 4.1, 4.9),
        ],
    )

    checked = jianji("qa-audio", str(project))

    assert checked.code == 0, checked.output
    assert "音频快审完了" in checked.output and "qa-audio.json" in checked.output, checked.output
    report = json.loads((project / "qa-audio.json").read_text(encoding="utf-8"))
    assert report["回查"]["缺"], f"应该查出吞字「进货账」：{report}"
    assert report["残余气口"], f"8–10 秒静音未剪应该报出残余气口：{report}"
    assert report["疑似残留重复"], f"应该查出残留重复「账理好」：{report}"
    assert report["疑点"], report

    # 重跑 cut-audio 后旧的音频 QA 与重转写作废
    recut = jianji("cut-audio", str(project))
    assert recut.code == 0 and "作废" in recut.output, recut.output
    assert not (project / "qa-audio.json").exists()
    assert not (project / "cut_audio_transcript.json").exists()


@ffmpeg_required
def test_preview_仅有剪后音频时出音频版审查页_带原片试听_出视频后再切视频版(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialize(home)
    sample = make_sample(tmp_path / "口播双模式.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播双模式_剪辑"
    write_transcript(project)
    assert jianji("ng", str(project)).code == 0
    candidates_file = project / "ng-candidates.json"
    data = json.loads(candidates_file.read_text(encoding="utf-8"))
    for candidate in data["候选"]:
        candidate["决定"] = "剪" if candidate["类型"] == "重复" else "不剪"
    candidates_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    assert jianji("apply", str(project)).code == 0
    assert jianji("cut-audio", str(project)).code == 0

    # 还没跑 cut（无 cut.mp4），直接 preview 出音频版审查页
    audio_preview = jianji("preview", str(project))
    assert audio_preview.code == 0, audio_preview.output
    assert "音频预览版" in audio_preview.output, audio_preview.output
    v1 = home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1"
    assert (v1 / "剪后音频.m4a").is_file() and (v1 / "原片音频.m4a").is_file()
    assert not (v1 / "成片.mp4").exists()
    html_v1 = (v1 / "index.html").read_text(encoding="utf-8")
    assert '<audio controls preload="metadata" src="剪后音频.m4a"></audio>' in html_v1
    assert "原片音频.m4a" in html_v1 and "试听原片" in html_v1

    # 确认后跑 cut 出最终视频，再 preview 自动切视频版第 2 版
    assert jianji("cut", str(project), "--硬切").code == 0
    video_preview = jianji("preview", str(project))
    assert video_preview.code == 0, video_preview.output
    assert "第 2 版" in video_preview.output, video_preview.output
    v2 = home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v2"
    assert (v2 / "成片.mp4").is_file() and (v2 / "原片音频.m4a").is_file()
    html_v2 = (v2 / "index.html").read_text(encoding="utf-8")
    assert '<video controls preload="metadata" src="成片.mp4"></video>' in html_v2

    # 再强制出一版音频预览：内容记录里的「成片」不能从 .mp4 被降级成 .m4a
    audio_again = jianji("preview", str(project), "--模式", "音频")
    assert audio_again.code == 0, audio_again.output
    assert "第 3 版" in audio_again.output, audio_again.output
    record = home / ".mmb" / "brain" / "shipin" / "001.md"
    saved_video = brain_mod.read_field(record, "成片") or ""
    assert saved_video.endswith(".mp4"), saved_video


@ffmpeg_required
def test_apply_marks_与_amend_from_marks_读取网页标记并改剪辑表(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    project = cut_ready(home, jianji, tmp_path, name="口播网页标记")
    marks_path = project / "review-marks.json"

    # 还没有 review-marks.json 时说清楚
    missing = jianji("apply-marks", str(project))
    assert missing.code == 1 and "review-marks.json" in missing.output, missing.output

    # 模拟网页提交的标记：恢复 4.0-4.5，新增剪 6.0-6.8
    marks_path.write_text(
        json.dumps(
            {
                "版本": 1,
                "提交时间": "2026-12-12T18:00:00",
                "状态": "待处理",
                "工程": str(project),
                "marks": [
                    {"action": "restore", "from": 4.0, "to": 4.5, "text": "我们能把", "source": "row"},
                    {"action": "cut", "from": 6.0, "to": 6.8, "text": "就这么简单", "source": "selection"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    applied = jianji("apply-marks", str(project))
    assert applied.code == 0, applied.output
    assert "恢复" in applied.output and "剪：" in applied.output, applied.output
    assert "cut-audio" in applied.output, applied.output
    table = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    assert all(not (r["from"] == 4.0 and r["to"] == 4.5) for r in table["removed"]), table
    assert any(r["kind"] == "手动" and r["from"] == 6.0 and r["to"] == 6.8 for r in table["removed"]), table
    saved_marks = json.loads(marks_path.read_text(encoding="utf-8"))
    assert saved_marks["状态"] == "已应用"

    # 重复执行 apply-marks 提示已应用过，不重复操作
    dup = jianji("apply-marks", str(project))
    assert dup.code == 1 and "已经应用" in dup.output, dup.output

    # 再写一批新标记，用 amend --from-marks 也能直接应用
    marks_path.write_text(
        json.dumps(
            {
                "版本": 1,
                "提交时间": "2026-12-12T18:05:00",
                "状态": "待处理",
                "工程": str(project),
                "marks": [
                    {"action": "restore", "from": 6.0, "to": 6.8, "text": "就这么简单"},
                    {"action": "restore", "from": 6.2, "to": 6.6, "text": "就这么", "source": "selection"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    via_amend = jianji("amend", str(project), "--from-marks")
    assert via_amend.code == 0, via_amend.output
    table2 = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    assert all(not (r["from"] == 6.0 and r["to"] == 6.8) for r in table2["removed"]), table2
    assert json.loads(marks_path.read_text(encoding="utf-8"))["状态"] == "已应用"


@ffmpeg_required
def test_amend_恢复一段的局部_拆段恢复_其余仍剪掉(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    """划词恢复一段已剪区间里的一部分：只恢复划到的那几个词，同一段剩下的仍然剪掉。"""
    initialize(home)
    sample = make_sample(tmp_path / "口播局部恢复.mp4")
    assert jianji("init", str(sample)).code == 0
    project = tmp_path / "口播局部恢复_剪辑"
    write_words(
        project / "raw_transcript.json",
        [("今天", 0.0, 1.0), ("我们", 4.0, 4.5), ("聊聊", 5.5, 6.0), ("明天", 8.0, 9.0)],
    )
    # 手工造一份剪辑表：4.0–6.0 整段被剪
    (project / "edl.json").write_text(
        json.dumps(
            {
                "source": str(sample),
                "duration": 10.0,
                "speed": 1.0,
                "denoise": False,
                "keep": [{"from": 0.0, "to": 4.0}, {"from": 6.0, "to": 10.0}],
                "removed": [{"from": 4.0, "to": 6.0, "kind": "手动", "text": "我们聊聊"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    restored = jianji("amend", str(project), "--恢复", "4.0-5.0")

    assert restored.code == 0, restored.output
    table = json.loads((project / "edl.json").read_text(encoding="utf-8"))
    # 4.0–4.5 的「我们」被恢复：没有删除段再完整覆盖它
    assert not any(r["from"] <= 4.0 + 0.01 and r["to"] >= 4.5 - 0.01 for r in table["removed"]), table
    # 5.0 之后的后半个词仍剪掉
    assert any(r["from"] >= 4.9 and r["to"] <= 6.0 for r in table["removed"]), table
    kept_ranges = [(k["from"], k["to"]) for k in table["keep"]]
    assert any(start <= 4.0 + 0.01 and end >= 4.5 - 0.01 for start, end in kept_ranges), kept_ranges


@ffmpeg_required
def test_preview_工程路径写成相对路径_也记成规范绝对路径(
    home: Path, jianji: Callable[..., RunResult], tmp_path: Path
) -> None:
    project = cut_ready(home, jianji, tmp_path, name="口播相对路径")
    # 相对路径相对 tmp_path 算，并在 tmp_path 里跑：Windows 上 tmp_path（C:）与仓库（D:）可能在
    # 不同盘符，os.path.relpath(project, REPO_ROOT) 会直接 ValueError。
    rel = os.path.relpath(project, tmp_path)

    result = jianji("preview", rel, cwd=tmp_path)

    assert result.code == 0, result.output
    manifest = json.loads((home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["工程"] == str(project.resolve()), manifest["工程"]




