"""下载：统一元数据契约、媒体校验、平台能力矩阵与合规降级。

全部离线：链接解析用人工构造的固定样本，不发任何请求；媒体校验用 ffprobe 输出的固定 JSON，
另有一条用 ffmpeg 现场合成小样的端到端测试（没有 ffmpeg 就跳过）。GPL 工具只作为「会员自装的外部程序」
检测与说明——测试不安装、不运行任何第三方外部工具。

确定性逻辑（解析、元数据校验、媒体校验）直接打 `mmb.xiazai` 的公开函数，跟 `test_edl` / `test_ngscan`
同一个做法；启动脚本另有端到端测试，查的是命令的输入输出与工作日志里出现了什么。
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, run_python
from mmb.xiazai import (
    MediaProbe,
    XiazaiError,
    capability_rows,
    degrade_message,
    media_problems,
    metadata_json,
    metadata_problems,
    normalize_metadata,
    parse_share,
    probe_from_ffprobe,
    tool_report,
)

SCRIPT = REPO_ROOT / "skills" / "chaijie" / "mmb-xiazai" / "scripts" / "xiazai.py"
HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


# ---- 分享链接：只解析公开链接，短链不展开、推荐流不接 ----


def test_抖音完整链接_认出平台与作品ID_查询参数不进结果() -> None:
    target = parse_share(
        "7.43 复制打开抖音，看看【小美】的作品 "
        "https://www.douyin.com/video/7123456789012345678?previous_page=app_code_link 复制此链接"
    )

    assert target.platform == "douyin"
    assert target.label == "抖音"
    assert target.content_id == "7123456789012345678"
    assert target.url == "https://www.douyin.com/video/7123456789012345678"


def test_小红书链接里的_xsec_token_被剥掉_任何输出都不带它() -> None:
    target = parse_share(
        "https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET-TOKEN-123&xsec_source=pc_share"
    )

    assert target.platform == "xiaohongshu"
    assert target.content_id == "64f0abc123456789"
    assert target.url == "https://www.xiaohongshu.com/explore/64f0abc123456789"
    assert "SECRET-TOKEN-123" not in target.url


def test_短链不联网展开_说清用_App_复制完整链接() -> None:
    with pytest.raises(XiazaiError) as found:
        parse_share("https://v.douyin.com/iAbCdEf/")

    assert "短链" in str(found.value)
    assert "复制链接" in str(found.value)
    assert "不发" in str(found.value) or "不联网" in str(found.value)


def test_推荐流页面被拒绝_中文说清这不是一条作品() -> None:
    for link in (
        "https://www.douyin.com/discover",
        "https://www.douyin.com/hot",
        "https://www.xiaohongshu.com/explore",
        "https://www.xiaohongshu.com/discovery",
    ):
        with pytest.raises(XiazaiError) as found:
            parse_share(link)
        assert "推荐流" in str(found.value) or "单条作品" in str(found.value), found.value


def test_视频号链接认得出_下载走专用浏览器窗口_失败降级本地文件() -> None:
    target = parse_share("https://weixin.qq.com/sph/AbCdEf123456")

    assert target.platform == "shipinhao"
    assert target.content_id == "AbCdEf123456"

    said = degrade_message(target.platform)
    assert "专用" in said and "浏览器" in said
    assert "本地" in said


def test_其他平台走外部工具_不改写链接里的作品路径() -> None:
    target = parse_share("https://www.bilibili.com/video/BV1xx411c7mD?spm_id_from=333.999")

    assert target.platform == "other"
    assert target.content_id == "BV1xx411c7mD"
    assert target.url == "https://www.bilibili.com/video/BV1xx411c7mD"


def test_作品ID在查询参数里的平台_只留_v_其余查询参数丢掉() -> None:
    target = parse_share("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42&token=SECRET")

    assert target.platform == "other"
    assert target.content_id == "dQw4w9WgXcQ"
    assert target.url == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert "SECRET" not in target.url


def test_查询参数里没有作品ID时_不拿_watch_当ID() -> None:
    with pytest.raises(XiazaiError) as found:
        parse_share("https://www.youtube.com/watch")

    assert "作品 ID" in str(found.value)


def test_分享文字里夹着链接也能认出来() -> None:
    target = parse_share("快看这条 https://www.douyin.com/video/7123456789012345678 ，太有用了！")

    assert target.content_id == "7123456789012345678"


def test_链接末尾多一个斜杠也认得出() -> None:
    target = parse_share("https://www.xiaohongshu.com/explore/64f0abc123456789/?xsec_token=SECRET")

    assert target.content_id == "64f0abc123456789"
    assert target.url == "https://www.xiaohongshu.com/explore/64f0abc123456789"


def test_能力矩阵三种路线都有_抖音与小红书均可免登录直下() -> None:
    text = "\n".join(capability_rows())

    for label in ("抖音", "小红书", "视频号", "其他平台"):
        assert label in text, text
    assert "可用" in text and "需外部工具" in text and "暂不支持" in text
    assert "免登录" in text and "SSR" in text  # 抖音与小红书均免登录直下
    assert "Playwright" in text  # 视频号与抖音兜底
    assert "github.com/yt-dlp/yt-dlp" in text
    assert "XHS-Downloader" not in text  # 不再依赖任何 GPL 工具


def test_下载失败时_给中文降级话术_引导用本地文件继续() -> None:
    said = degrade_message("douyin")

    assert "SSR" in said
    assert "Playwright" in said and "yt-dlp" in said
    assert "App" in said and "保存" in said

    xhs = degrade_message("xiaohongshu")
    assert "App" in xhs and "保存" in xhs
    assert "XHS-Downloader" not in xhs


def test_工具检测_缺的说明怎么装_在的如实说在() -> None:
    def none(_name: str) -> None:
        return None

    missing = "\n".join(tool_report(none))
    assert "ffmpeg" in missing and "yt-dlp" in missing
    assert "缺" in missing or "没有" in missing
    assert "github.com/yt-dlp/yt-dlp" in missing

    def every(name: str) -> str:
        return f"/usr/bin/{name}"

    found = "\n".join(tool_report(every))
    assert "在" in found
    assert "缺" not in found


# ---- 统一元数据契约：platform / content_id / author / metrics / media ----


def metadata(**overrides: object) -> dict[str, object]:
    data: dict[str, object] = {
        "platform": "douyin",
        "content_id": "7123456789012345678",
        "author": "小美",
        "metrics": {"点赞": 1200, "评论": 34},
        "media": {
            "path": "/tmp/作品.mp4",
            "duration": 61.2,
            "width": 1080,
            "height": 1920,
            "codec": "h264",
            "size": 8_000_000,
            "container": "mp4",
            "has_audio": True,
        },
    }
    data.update(overrides)
    return data


def test_元数据契约_五个字段齐全_补上版本与作品键() -> None:
    normalized = normalize_metadata(metadata(source_url="https://www.douyin.com/video/7123456789012345678"))

    assert normalized["schema_version"] == 1
    assert normalized["platform"] == "douyin"
    assert normalized["content_id"] == "7123456789012345678"
    assert normalized["video_key"] == "douyin-7123456789012345678"
    assert normalized["author"] == "小美"
    assert normalized["metrics"] == {"点赞": 1200, "评论": 34}
    media = normalized["media"]
    assert isinstance(media, dict)
    assert media["width"] == 1080


def test_元数据缺字段_中文说清缺的是哪一条() -> None:
    data = metadata()
    del data["author"]
    problems = metadata_problems(data)
    assert any("author" in problem for problem in problems), problems

    with pytest.raises(XiazaiError) as found:
        normalize_metadata(data)
    assert "author" in str(found.value)


def test_元数据的平台必须认得_乱写的不放过() -> None:
    problems = metadata_problems(metadata(platform="kuaishou"))

    assert any("platform" in problem for problem in problems), problems


def test_元数据的时长不是有限数_不放过() -> None:
    media = {
        "path": "/tmp/作品.mp4",
        "duration": float("nan"),
        "width": 1080,
        "height": 1920,
        "codec": "h264",
        "size": 8_000_000,
    }
    problems = metadata_problems(metadata(media=media))

    assert any("duration" in problem for problem in problems), problems


def test_元数据的互动数据不是有限数_不放过() -> None:
    problems = metadata_problems(metadata(metrics={"点赞": float("nan")}))

    assert any("metrics" in problem for problem in problems), problems


def test_媒体大小为零是合法的_契约只要求不小于零() -> None:
    media = {
        "path": "/tmp/作品.mp4",
        "duration": 61.2,
        "width": 1080,
        "height": 1920,
        "codec": "h264",
        "size": 0,
    }
    problems = metadata_problems(metadata(media=media))

    assert problems == [], problems


def test_本地路径像手机号也原样留着_不改契约里的路径() -> None:
    media = {
        "path": "/tmp/13912345678.mp4",
        "duration": 61.2,
        "width": 1080,
        "height": 1920,
        "codec": "h264",
        "size": 8_000_000,
    }

    normalized = normalize_metadata(metadata(media=media))
    saved = normalized["media"]
    assert isinstance(saved, dict)
    assert saved["path"] == "/tmp/13912345678.mp4"


def test_元数据里的网址带账号口令_输出前把口令与用户名都去掉() -> None:
    data = metadata(
        source_url="https://jack:SECRET-PASSWORD@www.douyin.com/video/7123456789012345678?token=SECRET-TOKEN"
    )

    text = metadata_json(normalize_metadata(data))

    assert "SECRET-PASSWORD" not in text, text
    assert "SECRET-TOKEN" not in text, text
    assert "jack@" not in text, text
    assert "www.douyin.com/video/7123456789012345678" in text


def test_其他平台的_v_参数在元数据里保留_不然链接就丢了作品ID() -> None:
    data = metadata(
        platform="other",
        content_id="dQw4w9WgXcQ",
        source_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42",
    )

    text = metadata_json(normalize_metadata(data))

    assert "https://www.youtube.com/watch?v=dQw4w9WgXcQ" in text, text
    assert "t=42" not in text, text


def test_临时直链与_token_落盘前被抹掉() -> None:
    data = metadata(
        platform="xiaohongshu",
        content_id="64f0abc123456789",
        source_url="https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET-TOKEN-123",
        title="原片 https://sns-video-bd.xhscdn.com/stream/abc?sign=SECRET-SIGN&expires=1700000000",
    )

    text = metadata_json(normalize_metadata(data))

    assert "SECRET-TOKEN-123" not in text, text
    assert "SECRET-SIGN" not in text, text
    assert "xsec_token" not in text, text
    assert "sign=" not in text, text
    assert "sns-video-bd.xhscdn.com" not in text, text
    assert "<临时直链已隐去>" in text, text
    assert "explore/64f0abc123456789" in text


def test_媒体路径可以是本地文件_不是网址() -> None:
    bad_media = {
        "path": "https://example.com/a.mp4",
        "duration": 61.2,
        "width": 1080,
        "height": 1920,
        "codec": "h264",
        "size": 8_000_000,
    }
    problems = metadata_problems(metadata(media=bad_media))

    assert any("本地" in problem for problem in problems), problems


# ---- 媒体校验：占位动画、错作品、时长/编码/尺寸异常 ----


def good_probe(**overrides: object) -> MediaProbe:
    base = MediaProbe(
        filename="作品.mp4",
        duration=61.2,
        width=1080,
        height=1920,
        codec="h264",
        size=8_000_000,
        container="mov,mp4",
        has_audio=True,
        content_id="",
    )
    return replace(base, **overrides)  # type: ignore[arg-type]


def test_正常的竖屏视频通过_没有任何问题() -> None:
    assert media_problems(good_probe()) == []


@pytest.mark.parametrize(
    ("probe", "words"),
    [
        (good_probe(filename="uuu_265.mp4"), "占位"),
        (good_probe(duration=0.4), "占位"),
        (good_probe(duration=20_000.0), "3 小时"),
        (good_probe(size=20 * 1024), "KB"),
        (good_probe(codec="gif"), "编码"),
        (good_probe(width=1079), "奇数"),
        (good_probe(width=300, height=3000), "画幅"),
        (good_probe(width=10_000), "太大"),
    ],
)
def test_媒体异常逐条拒绝_中文说清哪一条不过(probe: MediaProbe, words: str) -> None:
    problems = media_problems(probe)

    assert problems, probe
    assert any(words in problem for problem in problems), problems


def test_作品_ID_对不上_拒绝并说可能是推荐流或下错了() -> None:
    problems = media_problems(good_probe(content_id="999"), expected_id="7123456789012345678")

    assert problems
    assert any("不一致" in problem and "推荐流" in problem for problem in problems), problems


def test_ffprobe_的_JSON_读成统一媒体信息() -> None:
    probe = probe_from_ffprobe(
        {
            "format": {"duration": "12.5", "size": "3456789", "format_name": "mov,mp4,m4a,3gp,3g2,mj2"},
            "streams": [
                {"codec_type": "video", "codec_name": "hevc", "width": 720, "height": 1280},
                {"codec_type": "audio", "codec_name": "aac"},
            ],
        },
        Path("/tmp/下载.mp4"),
    )

    assert probe.duration == 12.5
    assert probe.width == 720 and probe.height == 1280
    assert probe.codec == "hevc"
    assert probe.size == 3_456_789
    assert probe.has_audio is True


# ---- 命令行：启动脚本能跑；输出里没有 token；校验通过记工作日志 ----


@pytest.fixture
def xiazai(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的下载启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def test_不带参数_摆出能力矩阵与本机工具(home: Path, xiazai: Callable[..., RunResult]) -> None:
    result = xiazai()

    assert result.code == 0, result.output
    assert "抖音" in result.output and "小红书" in result.output and "视频号" in result.output
    assert "需外部工具" in result.output and "暂不支持" in result.output
    assert "ffmpeg" in result.output and "ffprobe" in result.output and "yt-dlp" in result.output
    assert "Traceback" not in result.output
    assert not (home / ".mmb" / "brain").exists(), "只是摆出来看看，不写任何东西"


def test_解析一条带_token_的分享链接_输出里没有_token(xiazai: Callable[..., RunResult]) -> None:
    result = xiazai(
        "--link",
        "https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET-TOKEN-123&xsec_source=pc_share",
    )

    assert result.code == 0, result.output
    assert "xiaohongshu" in result.output or "小红书" in result.output
    assert "64f0abc123456789" in result.output
    assert "免登录" in result.output  # 小红书直接下载，不依赖任何 GPL 工具
    assert "SECRET-TOKEN-123" not in result.output
    assert "xsec_token" not in result.output


def test_短链解析失败时_退出码非零_中文说清怎么办(xiazai: Callable[..., RunResult]) -> None:
    result = xiazai("--link", "https://v.douyin.com/iAbCdEf/")

    assert result.code == 1, result.output
    assert "短链" in result.output and "复制链接" in result.output
    assert "Traceback" not in result.output


def test_校验一份元数据文件_输出里不带临时直链(home: Path, xiazai: Callable[..., RunResult]) -> None:
    path = home / "元数据.json"
    path.write_text(
        json.dumps(
            metadata(
                platform="xiaohongshu",
                content_id="64f0abc123456789",
                source_url="https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET-TOKEN-123",
                title="原片 https://sns-video-bd.xhscdn.com/stream/abc?sign=SECRET-SIGN",
            ),
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = xiazai("--metadata", str(path))

    assert result.code == 0, result.output
    assert "元数据合格" in result.output
    assert "SECRET-TOKEN-123" not in result.output and "SECRET-SIGN" not in result.output
    assert "64f0abc123456789" in result.output


def make_video(tmp_path: Path) -> Path:
    """用 ffmpeg 合成一条 2 秒、竖屏、H.264 的小样；不联网、不依赖任何真实视频。"""
    video = tmp_path / "作品.mp4"
    subprocess.run(
        [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=25",
            "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", "3M", str(video),
        ],
        check=True,
    )
    return video


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_校验下载回来的视频_通过并记一条工作日志(home: Path, xiazai: Callable[..., RunResult], tmp_path: Path) -> None:
    video = make_video(tmp_path)

    result = xiazai(
        "--probe", str(video),
        "--link", "https://www.douyin.com/video/7123456789012345678",
    )

    assert result.code == 0, result.output
    assert "媒体校验通过" in result.output, result.output
    assert "7123456789012345678" in result.output
    log = (home / ".mmb" / "brain" / "log").glob("*.md")
    pages = list(log)
    assert pages, "做完一趟完整的下载校验，应在工作日志留一条"
    assert "下载：" in pages[0].read_text(encoding="utf-8")


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_外部工具留下的作品ID对不上_拒绝并说可能是推荐流或下错了(
    xiazai: Callable[..., RunResult], tmp_path: Path
) -> None:
    video = make_video(tmp_path)
    video.with_suffix(".download.json").write_text(
        json.dumps({"content_id": "999", "author": "小美"}), encoding="utf-8"
    )

    result = xiazai(
        "--probe", str(video),
        "--link", "https://www.douyin.com/video/7123456789012345678",
    )

    assert result.code == 1, result.output
    assert "不一致" in result.output and "推荐流" in result.output
    assert "媒体校验通过" not in result.output
    assert "Traceback" not in result.output


@pytest.mark.skipif(not HAS_FFMPEG, reason="这台机器没有 ffmpeg/ffprobe")
def test_外部工具留下的元数据_补齐作者与互动数据(
    xiazai: Callable[..., RunResult], tmp_path: Path
) -> None:
    video = make_video(tmp_path)
    video.with_suffix(".download.json").write_text(
        json.dumps(
            {
                "content_id": "7123456789012345678",
                "author": "小美",
                "metrics": {"点赞": 1200, "评论": 34},
                "title": "小店主用 AI 理账",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = xiazai(
        "--probe", str(video),
        "--link", "https://www.douyin.com/video/7123456789012345678",
    )

    assert result.code == 0, result.output
    assert "媒体校验通过" in result.output
    assert "小美" in result.output and "1200" in result.output
    assert "小店主用 AI 理账" in result.output


def test_download_子命令_小红书_写出统一元数据_并记工作日志(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """命令行的 download 走 xiazai_platforms；测试里把它换掉，绝不联网（在进程内直接调 run）。"""
    from mmb import xiazai as engine
    from mmb import xiazai_platforms as xp

    def fake_xhs(url: str, out: Path, **kwargs: object) -> dict[str, object]:
        out.mkdir(parents=True, exist_ok=True)
        media = out / "a.mp4"
        media.write_bytes(b"\x00" * 100)
        meta = xp.build_metadata(
            platform="xiaohongshu",
            content_id="abc",
            url=url,
            title="t",
            author="小美",
            metrics={"likes": 1},
            media_path=media,
            method="xhs_initial_state",
        )
        xp.write_download_json(out, meta)
        return meta

    monkeypatch.setattr(xp, "download_xiaohongshu", fake_xhs)
    (home / ".mmb").mkdir(exist_ok=True)
    out_dir = tmp_path / "out"

    code = engine.run(
        REPO_ROOT,
        REPO_ROOT / "skills" / "chaijie" / "mmb-xiazai",
        home,
        ["download", "https://www.xiaohongshu.com/explore/abc", "--out", str(out_dir)],
    )

    output = capsys.readouterr().out
    assert code == 0, output
    assert "下载完成" in output
    assert (out_dir / "download.json").is_file()
    log = list((home / ".mmb" / "brain" / "log").glob("*.md"))
    assert log, "下载完一趟应在工作日志留一条"
    assert "下载：" in log[0].read_text(encoding="utf-8")


def test_download_子命令_抖音_透传_ratio_与_cookies_from_browser(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from mmb import xiazai as engine
    from mmb import xiazai_platforms as xp

    received: dict[str, object] = {}

    def fake_run_download(url: str, out: Path, profile: Path | None, **kwargs: object) -> dict[str, object]:
        received["url"] = url
        received["ratio"] = kwargs.get("ratio")
        received["cookies_from_browser"] = kwargs.get("cookies_from_browser")
        out.mkdir(parents=True, exist_ok=True)
        media = out / "douyin-7123456789012345678.mp4"
        media.write_bytes(b"\x00" * 100)
        meta = xp.build_metadata(
            platform="douyin",
            content_id="7123456789012345678",
            url="https://www.douyin.com/video/7123456789012345678",
            title="测试",
            author="",
            metrics={},
            media_path=media,
            method="douyin_ssr",
        )
        xp.write_download_json(out, meta)
        return meta

    monkeypatch.setattr(xp, "run_download", fake_run_download)
    (home / ".mmb").mkdir(exist_ok=True)
    out_dir = tmp_path / "dy-out"

    code = engine.run(
        REPO_ROOT,
        REPO_ROOT / "skills" / "chaijie" / "mmb-xiazai",
        home,
        [
            "download",
            "https://v.douyin.com/iAbCdEf/",
            "--out",
            str(out_dir),
            "--ratio",
            "default",
            "--cookies-from-browser",
            "chrome",
        ],
    )

    output = capsys.readouterr().out
    assert code == 0, output
    assert received["ratio"] == "default"
    assert received["cookies_from_browser"] == "chrome"


def test_download_子命令_缺_out_中文提示(xiazai: Callable[..., RunResult]) -> None:
    result = xiazai("download", "https://www.xiaohongshu.com/explore/abc")

    assert result.code != 0
    assert "Traceback" not in result.output
