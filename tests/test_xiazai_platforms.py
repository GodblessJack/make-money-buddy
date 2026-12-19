"""三平台下载（票 41 / 票 45）：小红书免登录解析、抖音野蛮姐双路法（SSR 免登录无水印直下 + 访客浏览器 + yt-dlp）、视频号浏览器查找、B站/直链。

全部严格离线：HTTP 用注入的假 opener，子进程与 Playwright 全部 mock，绝不访问任何外部域名。
确定性逻辑直接打公开函数；命令行走 `mmb.xiazai.run` 的内存入口，不启动子进程联网。
"""

from __future__ import annotations

import inspect
import json
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from mmb import xiazai as xiazai_engine
from mmb import xiazai_platforms as xp
from mmb.xiazai import XiazaiError


class _Ctx:
    def __init__(self, response: Any) -> None:
        self.response = response

    def __enter__(self) -> Any:
        return self.response

    def __exit__(self, *args: Any) -> None:
        return None


def _video_bytes(extra: int = 10) -> bytes:
    return b"\x00" * (xp.MIN_VIDEO_BYTES + extra)


def _media_fields(size: int) -> dict[str, Any]:
    return {"duration": 61.2, "width": 1080, "height": 1920, "codec": "h264", "size": size}


def _json_answer(payload: dict[str, Any]) -> dict[str, Any]:
    return {"status": 200, "text": json.dumps(payload)}


# ---- 小红书：免登录页面解析（__INITIAL_STATE__）----


def _xhs_page(note_id: str = "64f0abc123456789", *, with_undefined: bool = False) -> str:
    state: dict[str, Any] = {
        "note": {
            "noteDetailMap": {
                note_id: {
                    "note": {
                        "noteId": note_id,
                        "title": "小店主用 AI 理账",
                        "desc": "三分钟讲清",
                        "type": "video",
                        "user": {"nickname": "小美"},
                        "interactInfo": {
                            "likedCount": "1200",
                            "collectedCount": "300",
                            "commentCount": "45",
                            "shareCount": "12",
                        },
                        "imageList": [
                            {"urlDefault": "https://sns-webpic-qc.xhscdn.com/cover.jpg?token=SECRET-IMG"}
                        ],
                        "video": {
                            "media": {
                                "stream": {
                                    "h264": [
                                        {
                                            "masterUrl": "https://sns-video-bd.xhscdn.com/stream/abc?sign=SECRET-SIGN",
                                            "width": 1080,
                                            "height": 1920,
                                        }
                                    ]
                                }
                            }
                        },
                    }
                }
            }
        }
    }
    raw = json.dumps(state)
    if with_undefined:
        raw = raw.replace('"desc": "三分钟讲清"', '"desc": "三分钟讲清", "extra": undefined')
    return f"<html><head><title>小红书</title></head><body><script>window.__INITIAL_STATE__={raw}</script></body></html>"


def _xhs_image_note_page(note_id: str = "64f0img123456789") -> str:
    state = {
        "note": {
            "noteDetailMap": {
                note_id: {
                    "note": {
                        "noteId": note_id,
                        "title": "十条口播钩子模板",
                        "desc": "图文收藏",
                        "type": "normal",
                        "user": {"nickname": "阿蓝"},
                        "interactInfo": {"likedCount": "88", "collectedCount": "66"},
                        "imageList": [
                            {"urlDefault": "https://sns-webpic-qc.xhscdn.com/p1.jpg?sign=S1"},
                            {"urlDefault": "https://sns-webpic-qc.xhscdn.com/p2.jpg?sign=S2"},
                        ],
                    }
                }
            }
        }
    }
    return f"<html><body><script>window.__INITIAL_STATE__={json.dumps(state)}</script></body></html>"


def test_小红书_从初始状态提取标题作者封面与无水印视频() -> None:
    payload = xp.xhs_extract_initial_state(_xhs_page(with_undefined=True))

    assert payload["title"] == "小店主用 AI 理账"
    assert payload["author"] == "小美"
    assert payload["content_id"] == "64f0abc123456789"
    assert payload["video_url"].startswith("https://sns-video-bd.xhscdn.com/")
    assert payload["cover_url"].startswith("https://sns-webpic-qc.xhscdn.com/")
    assert payload["metrics"]["likes"] == 1200
    assert payload["metrics"]["collects"] == 300


def test_小红书_originVideoKey_兜底无水印地址() -> None:
    state = {
        "note": {
            "noteDetailMap": {
                "64f0key": {
                    "note": {
                        "noteId": "64f0key",
                        "title": "无水印兜底",
                        "type": "video",
                        "user": {"nickname": "小美"},
                        "video": {"consumer": {"originVideoKey": "spectrum/clean123.mp4"}},
                    }
                }
            }
        }
    }
    html = f"<script>window.__INITIAL_STATE__={json.dumps(state)}</script>"

    payload = xp.xhs_extract_initial_state(html)

    assert payload["video_url"] == "https://sns-video-bd.xhscdn.com/spectrum/clean123.mp4"


def test_小红书_页面里没有初始状态_给中文大白话() -> None:
    with pytest.raises(XiazaiError) as found:
        xp.xhs_extract_initial_state("<html><body>没有状态</body></html>")

    assert "小红书" in str(found.value) or "解析" in str(found.value)


def test_小红书_短链跟着跳一次_拿到最终地址() -> None:
    opener = mock.Mock()
    response = mock.Mock()
    response.geturl.return_value = "https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET"
    response.headers = {}
    opener.open.return_value = _Ctx(response)

    resolved = xp.resolve_redirect("https://xhslink.com/a/abc", opener=opener)

    assert "/explore/64f0abc123456789" in resolved


def test_小红书_下载写出统一元数据_临时直链不落盘(tmp_path: Path) -> None:
    body = _video_bytes()
    page = _xhs_page()

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            address = str(request.full_url)
            response = mock.Mock()
            if "xhscdn.com" in address:
                response.headers = {"Content-Type": "video/mp4"}
                response.read.side_effect = [body, b""]
            else:
                response.headers = {"Content-Type": "text/html; charset=utf-8"}
                response.read.return_value = page.encode("utf-8")
                response.geturl.return_value = address
            return _Ctx(response)

    out = tmp_path / "xhs"
    with mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(body))):
        result = xp.download_xiaohongshu(
            "https://www.xiaohongshu.com/explore/64f0abc123456789?xsec_token=SECRET-TOKEN",
            out,
            opener=FakeOpener(),
        )

    meta_path = out / "download.json"
    assert meta_path.is_file()
    raw = meta_path.read_text(encoding="utf-8")
    meta = json.loads(raw)
    assert meta["platform"] == "xiaohongshu"
    assert meta["content_id"] == "64f0abc123456789"
    assert meta["author"] == "小美"
    assert meta["metrics"]["likes"] == 1200
    assert meta["media"]["codec"] == "h264"
    assert "SECRET-SIGN" not in raw
    assert "SECRET-IMG" not in raw
    assert "SECRET-TOKEN" not in raw
    assert result["media"]["path"].endswith(".mp4")


def test_小红书_图文笔记_下载图集并写统一元数据(tmp_path: Path) -> None:
    page = _xhs_image_note_page()
    jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 1024 + b"\xff\xd9"

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            address = str(request.full_url)
            response = mock.Mock()
            if "xhscdn.com" in address:
                response.headers = {"Content-Type": "image/jpeg"}
                response.read.side_effect = [jpeg, b""]
            else:
                response.headers = {"Content-Type": "text/html"}
                response.read.return_value = page.encode("utf-8")
                response.geturl.return_value = address
            return _Ctx(response)

    out = tmp_path / "xhs-img"
    result = xp.download_xiaohongshu(
        "https://www.xiaohongshu.com/explore/64f0img123456789",
        out,
        opener=FakeOpener(),
    )

    assert result["platform"] == "xiaohongshu"
    assert result["download"]["method"] == "xhs_initial_state_images"
    images = result["media"]["images"]
    assert isinstance(images, list) and len(images) == 2
    assert all(Path(p).is_file() for p in images)
    raw = (out / "download.json").read_text(encoding="utf-8")
    assert "S1" not in raw and "S2" not in raw


# ---- 抖音：野蛮姐双路法（第一 SSR 免登录无水印直下 → 第二访客浏览器直抓 → 第三 yt-dlp 兜底）----


def _ssr_video_bytes(extra: int = 1024) -> bytes:
    return b"\x00" * (xp.DOUYIN_SSR_MIN_BYTES + extra)


def _douyin_ssr_html(
    *,
    title: str = "小店主用 AI 理账 - 抖音",
    play_urls: list[str] | None = None,
    author: str = "小美",
) -> str:
    urls = (
        play_urls
        if play_urls is not None
        else [r"https:\/\/aweme.snssdk.com\/aweme\/v1\/playwm\/?video_id=v0200f123&ratio=720p&line=0"]
    )
    url_json = ", ".join(f'"{u}"' for u in urls)
    return (
        f"<html><head><title>{title}</title></head>"
        f'<body><script>window._ROUTER_DATA={{"author":{{"nickname":"{author}"}},'
        f'"video":{{"play_addr":{{"uri":"v0200f123","url_list":[{url_json}]}}}}}};</script></body></html>'
    )


def test_抖音_提取_aweme_id_支持完整链分享链图文链与纯数字() -> None:
    assert xp.douyin_extract_aweme_id("https://www.douyin.com/video/7123456789012345678") == "7123456789012345678"
    assert xp.douyin_extract_aweme_id("https://www.iesdouyin.com/share/video/7123456789012345678/") == "7123456789012345678"
    assert xp.douyin_extract_aweme_id("https://www.douyin.com/note/7123456789012345678") == "7123456789012345678"
    assert xp.douyin_extract_aweme_id("https://www.douyin.com/user/MS4w?modal_id=7123456789012345678&extra=1") == "7123456789012345678"
    assert xp.douyin_extract_aweme_id("7123456789012345678") == "7123456789012345678"
    assert xp.douyin_extract_aweme_id("https://v.douyin.com/iAbCdEf/") == ""


def test_抖音_短链重定向使用_iPhone_Safari_UA_提取_aweme_id() -> None:
    seen_ua: list[str] = []

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            seen_ua.append(str(request.get_header("User-agent") or ""))
            response = mock.Mock()
            response.geturl.return_value = "https://www.iesdouyin.com/share/video/7123456789012345678/?region=CN"
            response.headers = {}
            return _Ctx(response)

    aweme_id = xp.douyin_resolve_aweme_id("https://v.douyin.com/iAbCdEf/", opener=FakeOpener())

    assert aweme_id == "7123456789012345678"
    assert seen_ua and "iPhone" in seen_ua[0] and "Safari" in seen_ua[0]


def test_抖音_SSR_解析标题清理非法字符截断120字_反转义_play_addr() -> None:
    long_title = "测试/标题\\带:非法*字符?\"<>|&amp;" + "字" * 150
    html = _douyin_ssr_html(
        title=long_title,
        play_urls=[
            r"https://aweme.snssdk.com/aweme/v1/playwm/?video_id=abc&ratio=720p",
            "https:\\u002F\\u002Fv3.douyinvod.com\\/clean\\u002Fvideo.mp4?ratio=720p&sign=SECRET",
        ],
    )

    info = xp.douyin_parse_share_page(html, aweme_id="7123456789012345678")

    assert len(info["title"]) == 120
    for bad in '/\\:*?"<>|':
        assert bad not in info["title"]
    assert "&" in info["title"]
    # 优先选不含 playwm / watermark 的 URL，同时反转义 \/ 与 /
    assert info["play_url"] == "https://v3.douyinvod.com/clean/video.mp4?ratio=720p&sign=SECRET"


def test_抖音_nowm_url_拒绝非法画质参数() -> None:
    with pytest.raises(XiazaiError) as found:
        xp.douyin_nowm_url("https://aweme.snssdk.com/aweme/v1/playwm/?video_id=abc", ratio="4k-invalid")
    assert "画质" in str(found.value)


def test_抖音_nowm_url_改写_playwm_为_play_并改写_ratio() -> None:
    wm = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200f123&ratio=720p&line=0"
    assert xp.douyin_nowm_url(wm) == "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200f123&ratio=1080p&line=0"
    assert xp.douyin_nowm_url(wm, ratio="default") == "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200f123&ratio=default&line=0"
    assert xp.douyin_nowm_url(wm, ratio="720p") == "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200f123&ratio=720p&line=0"

    no_ratio = "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200f123"
    assert xp.douyin_nowm_url(no_ratio, ratio="1080p") == "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200f123&ratio=1080p"

    bare = "https://aweme.snssdk.com/aweme/v1/playwm/"
    assert xp.douyin_nowm_url(bare, ratio="1080p") == "https://aweme.snssdk.com/aweme/v1/play/?ratio=1080p"


def test_抖音_第一优先_SSR_短链跳转并免登录无水印直下(tmp_path: Path) -> None:
    body = _ssr_video_bytes()
    html = _douyin_ssr_html(title="口播钩子拆解")
    requested_urls: list[str] = []

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            address = str(request.full_url)
            requested_urls.append(address)
            response = mock.Mock()
            if "v.douyin.com" in address:
                response.geturl.return_value = "https://www.iesdouyin.com/share/video/7123456789012345678/"
                response.headers = {}
                return _Ctx(response)
            if "iesdouyin.com/share/video/" in address:
                response.geturl.return_value = address
                response.headers = {"Content-Type": "text/html; charset=utf-8"}
                response.read.return_value = html.encode("utf-8")
                return _Ctx(response)
            if "/play/?" in address and "ratio=1080p" in address:
                response.headers = {"Content-Type": "video/mp4"}
                response.read.side_effect = [body, b""]
                return _Ctx(response)
            raise AssertionError(f"意外请求：{address}")

    out = tmp_path / "dy-ssr"
    with (
        mock.patch.object(xp, "_import_playwright", return_value=None),
        mock.patch.object(xp, "find_tool", return_value=None),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(body))),
    ):
        result = xp.download_douyin("https://v.douyin.com/iAbCdEf/", out, opener=FakeOpener())

    assert result["platform"] == "douyin"
    assert result["content_id"] == "7123456789012345678"
    assert result["title"] == "口播钩子拆解"
    assert result["download"]["method"] == "douyin_ssr"
    assert result["download"]["ratio"] == "1080p"
    assert result["download"]["watermark"] is False
    assert Path(result["media"]["path"]).is_file()
    raw = (out / "download.json").read_text(encoding="utf-8")
    assert "v0200f123" not in raw
    assert "aweme.snssdk.com" not in raw


def test_抖音_SSR_无水印文件太小_自动回退原水印地址(tmp_path: Path) -> None:
    tiny_nowm = b"\x00" * (20 * 1024)  # 小于 100 KB 门槛
    good_wm = _video_bytes(4096)  # 有效视频（> 64 KB）
    html = _douyin_ssr_html(title="无水印回退测试")
    tried: list[str] = []

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            address = str(request.full_url)
            tried.append(address)
            response = mock.Mock()
            if "iesdouyin.com/share/video/" in address:
                response.geturl.return_value = address
                response.headers = {"Content-Type": "text/html; charset=utf-8"}
                response.read.return_value = html.encode("utf-8")
                return _Ctx(response)
            if "/play/?" in address:
                response.headers = {"Content-Type": "video/mp4"}
                response.read.side_effect = [tiny_nowm, b""]
                return _Ctx(response)
            if "/playwm/?" in address:
                response.headers = {"Content-Type": "video/mp4"}
                response.read.side_effect = [good_wm, b""]
                return _Ctx(response)
            raise AssertionError(f"意外请求：{address}")

    out = tmp_path / "dy-wm"
    with mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(good_wm))):
        result = xp.download_douyin("https://www.douyin.com/video/7123456789012345678", out, opener=FakeOpener())

    assert any("/play/?" in u for u in tried)
    assert any("/playwm/?" in u for u in tried)
    assert result["download"]["method"] == "douyin_ssr_wm"
    assert result["download"]["watermark"] is True
    assert Path(result["media"]["path"]).stat().st_size == len(good_wm)


def test_抖音_SSR_失败_自动降级到第二路_Playwright_访客浏览器直抓(tmp_path: Path) -> None:
    body = _video_bytes(20)
    answer = mock.Mock()
    answer.ok = True
    answer.status = 200
    answer.body.return_value = body

    fake_page = mock.Mock()
    fake_page.evaluate.return_value = {
        "title": "抖音爆款拆解",
        "description": "一条口播",
        "author": "阿花",
        "published_at": "2026-12-01 12:00",
        "canonical": "https://www.douyin.com/video/7123456789012345678",
        "sources": ["https://v3-web.douyinvod.com/stream/abc?sign=SECRET-DY"],
        "resources": [],
    }
    fake_context = mock.Mock()
    fake_context.pages = [fake_page]
    fake_context.new_page.return_value = fake_page
    fake_context.request.get.return_value = answer

    fake_browser = mock.Mock()
    fake_browser.new_context.return_value = fake_context

    fake_pw = mock.Mock()
    fake_pw.chromium.launch.return_value = fake_browser

    fake_pw_mod = mock.Mock()
    fake_pw_mod.sync_playwright.return_value = _Ctx(fake_pw)

    class EmptySSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            response = mock.Mock()
            response.geturl.return_value = str(request.full_url)
            response.headers = {"Content-Type": "text/html; charset=utf-8"}
            response.read.return_value = b"<html><title>no play addr</title></html>"
            return _Ctx(response)

    out = tmp_path / "dy-pw"
    with (
        mock.patch.object(xp, "find_tool", side_effect=lambda name: None if name == "yt-dlp" else "/usr/bin/" + name),
        mock.patch.object(xp, "_import_playwright", return_value=fake_pw_mod),
        mock.patch.object(xp, "find_browser", return_value="/usr/bin/google-chrome"),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(body))),
    ):
        result = xp.download_douyin(
            "https://www.douyin.com/video/7123456789012345678", out, opener=EmptySSROpener()
        )

    assert result["platform"] == "douyin"
    assert result["author"] == "阿花"
    assert result["download"]["method"] == "browser_direct"
    raw = (out / "download.json").read_text(encoding="utf-8")
    assert "SECRET-DY" not in raw


def test_抖音_访客浏览器_分离音视频流挑最高码率_ffmpeg_合并(tmp_path: Path) -> None:
    video_body = _video_bytes(100)
    audio_body = b"\x01" * (16 * 1024)
    requested: list[str] = []

    def fake_get(address: str, **kwargs: Any) -> Any:
        requested.append(address)
        resp = mock.Mock()
        resp.ok = True
        resp.status = 200
        resp.body.return_value = video_body if "media-video" in address else audio_body
        return resp

    fake_page = mock.Mock()
    fake_page.evaluate.return_value = {
        "title": "分离流测试",
        "description": "",
        "author": "阿花",
        "published_at": "",
        "canonical": "https://www.douyin.com/video/7123456789012345678",
        "sources": [],
        "resources": [
            "https://v3-web.douyinvod.com/a/media-video-1?br=500000",
            "https://v3-web.douyinvod.com/a/media-video-hi?br=2500000",
            "https://v3-web.douyinvod.com/a/media-audio-1?br=64000",
            "https://v3-web.douyinvod.com/a/media-audio-hi?br=192000",
        ],
    }
    fake_context = mock.Mock()
    fake_context.pages = [fake_page]
    fake_context.new_page.return_value = fake_page
    fake_context.request.get.side_effect = fake_get
    fake_browser = mock.Mock()
    fake_browser.new_context.return_value = fake_context
    fake_pw = mock.Mock()
    fake_pw.chromium.launch.return_value = fake_browser
    fake_pw_mod = mock.Mock()
    fake_pw_mod.sync_playwright.return_value = _Ctx(fake_pw)

    ffmpeg_cmds: list[list[str]] = []

    def fake_ffmpeg(cmd: list[str], **kwargs: Any) -> Any:
        ffmpeg_cmds.append(cmd)
        Path(cmd[-1]).write_bytes(video_body)
        done = mock.Mock()
        done.returncode = 0
        done.stdout = ""
        done.stderr = ""
        return done

    class FailSSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            raise OSError("ssr blocked")

    out = tmp_path / "dy-mux"
    with (
        mock.patch.object(xp, "find_tool", side_effect=lambda name: "/usr/bin/ffmpeg" if name == "ffmpeg" else None),
        mock.patch.object(xp, "_import_playwright", return_value=fake_pw_mod),
        mock.patch.object(xp, "find_browser", return_value="/usr/bin/google-chrome"),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_ffmpeg),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(video_body))),
    ):
        result = xp.download_douyin(
            "https://www.douyin.com/video/7123456789012345678", out, opener=FailSSROpener()
        )

    assert result["download"]["method"] == "browser_mux"
    assert any("media-video-hi" in u for u in requested)
    assert any("media-audio-hi" in u for u in requested)
    assert ffmpeg_cmds and "-c" in ffmpeg_cmds[0] and "copy" in ffmpeg_cmds[0]


def test_抖音_SSR_与浏览器均不可用时_降级第三路_ytdlp_并支持可选浏览器Cookie(tmp_path: Path) -> None:
    out = tmp_path / "dy-yt"
    out.mkdir()
    seen_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        seen_cmds.append(cmd)
        (out / "7123456789012345678.mp4").write_bytes(_video_bytes())
        done = mock.Mock()
        done.returncode = 0
        done.stdout = "mmb|title|小店主用 AI 理账\nmmb|uploader|小美\nmmb|like_count|1200\n"
        done.stderr = ""
        return done

    class FailSSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            raise OSError("ssr failed")

    with (
        mock.patch.object(xp, "_import_playwright", return_value=None),
        mock.patch.object(xp, "find_tool", side_effect=lambda name: "/usr/bin/yt-dlp" if name == "yt-dlp" else None),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(xp.MIN_VIDEO_BYTES + 10)),
    ):
        result = xp.download_douyin(
            "https://www.douyin.com/video/7123456789012345678",
            out,
            cookies_from_browser="chrome",
            opener=FailSSROpener(),
        )

    assert result["platform"] == "douyin"
    assert result["content_id"] == "7123456789012345678"
    assert result["download"]["method"] == "yt-dlp"
    assert result["author"] == "小美"
    assert result["metrics"]["likes"] == 1200
    assert seen_cmds and "--cookies-from-browser" in seen_cmds[0] and "chrome" in seen_cmds[0]

    # 未显式指定 cookies_from_browser 时不传该参数
    seen_cmds.clear()
    out2 = tmp_path / "dy-yt-2"
    out2.mkdir()

    def fake_run_2(cmd: list[str], **kwargs: Any) -> Any:
        seen_cmds.append(cmd)
        (out2 / "7123456789012345678.mp4").write_bytes(_video_bytes())
        done = mock.Mock()
        done.returncode = 0
        done.stdout = "mmb|title|小店主用 AI 理账\nmmb|uploader|小美\n"
        done.stderr = ""
        return done

    with (
        mock.patch.object(xp, "_import_playwright", return_value=None),
        mock.patch.object(xp, "find_tool", side_effect=lambda name: "/usr/bin/yt-dlp" if name == "yt-dlp" else None),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run_2),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(xp.MIN_VIDEO_BYTES + 10)),
    ):
        xp.download_douyin("https://www.douyin.com/video/7123456789012345678", out2, opener=FailSSROpener())
    assert seen_cmds and "--cookies-from-browser" not in seen_cmds[0]


def test_抖音_三路全失败_返回需要本地文件状态_且不泄敏感信息(tmp_path: Path) -> None:
    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        done = mock.Mock()
        done.returncode = 1
        done.stdout = ""
        done.stderr = "Sign in to confirm you're not a bot. Cookie: sessionid=SECRET-COOKIE"
        return done

    class FailSSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            raise OSError("ssr failed")

    with (
        mock.patch.object(xp, "_import_playwright", return_value=None),
        mock.patch.object(xp, "find_tool", side_effect=lambda name: "/usr/bin/yt-dlp" if name == "yt-dlp" else None),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run),
    ):
        with pytest.raises(xp.NeedLocalFileError) as found:
            xp.download_douyin(
                "https://www.douyin.com/video/7123456789012345678", tmp_path, opener=FailSSROpener()
            )

    message = str(found.value)
    assert found.value.code == xp.EXIT_NEED_LOCAL_FILE
    assert "本地" in message
    assert "SECRET-COOKIE" not in message


def test_抖音_SSR_失败且无浏览器无_ytdlp_返回需要本地文件提示(tmp_path: Path) -> None:
    class FailSSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            raise OSError("ssr failed")

    with (
        mock.patch.object(xp, "find_tool", return_value=None),
        mock.patch.object(xp, "_import_playwright", return_value=None),
    ):
        with pytest.raises(xp.NeedLocalFileError) as found:
            xp.download_douyin(
                "https://www.douyin.com/video/7123456789012345678", tmp_path, opener=FailSSROpener()
            )

    assert found.value.code == xp.EXIT_NEED_LOCAL_FILE
    assert "本地" in str(found.value)


def test_抖音_Playwright_页面不给媒体且无_ytdlp_请会员给本地文件(tmp_path: Path) -> None:
    fake_page = mock.Mock()
    fake_page.evaluate.return_value = {"title": "", "sources": [], "resources": [], "canonical": ""}
    fake_context = mock.Mock()
    fake_context.pages = [fake_page]
    fake_context.new_page.return_value = fake_page
    fake_browser = mock.Mock()
    fake_browser.new_context.return_value = fake_context
    fake_pw = mock.Mock()
    fake_pw.chromium.launch.return_value = fake_browser
    fake_pw_mod = mock.Mock()
    fake_pw_mod.sync_playwright.return_value = _Ctx(fake_pw)

    class FailSSROpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            raise OSError("ssr failed")

    with (
        mock.patch.object(xp, "find_tool", return_value=None),
        mock.patch.object(xp, "_import_playwright", return_value=fake_pw_mod),
        mock.patch.object(xp, "find_browser", return_value="/usr/bin/google-chrome"),
        mock.patch.object(xp, "PAGE_WAIT_SECONDS", 0),
    ):
        with pytest.raises(xp.NeedLocalFileError) as found:
            xp.download_douyin(
                "https://www.douyin.com/video/7123456789012345678", tmp_path, opener=FailSSROpener()
            )

    assert "本地" in str(found.value)


# ---- 视频号：跨系统浏览器查找 + Playwright 监听 + metrics 兜底为空 ----


def test_找浏览器_跨系统候选路径都认() -> None:
    text = " ".join(xp.browser_candidates())
    assert "/usr/bin/google-chrome" in text
    assert "/Applications/Google Chrome.app" in text
    assert "chrome.exe" in text.lower()
    assert "msedge.exe" in text.lower()


def test_找浏览器_显式路径优先(tmp_path: Path) -> None:
    chrome = tmp_path / "chrome"
    chrome.write_text("#!/bin/sh\n", encoding="utf-8")
    chrome.chmod(0o755)

    assert xp.find_browser(explicit=str(chrome)) == str(chrome)


def test_找浏览器_环境变量_CHROME_BIN_生效(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    chrome = tmp_path / "custom-chrome"
    chrome.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("CHROME_BIN", str(chrome))

    assert xp.find_browser() == str(chrome)


def test_找浏览器_找不到_返回空不报错(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHROME_BIN", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr("mmb.xiazai_platforms.shutil.which", lambda name: None)
    monkeypatch.setattr(xp, "BROWSER_PATHS", ("/nonexistent/chrome",))

    assert xp.find_browser() is None


def _yuanbao_data() -> dict[str, Any]:
    return {"playable_url": "https://wxapp.tc.qq.com/play", "author": "阿花", "desc": "一条视频号", "wx_export_id": "e-1"}


def _shipinhao_playwright(playable_payload: dict[str, Any]) -> Any:
    listeners: dict[str, Any] = {}

    yuanbao_page = mock.Mock()
    yuanbao_page.evaluate.return_value = _json_answer({"data": playable_payload})
    desktop = mock.Mock()
    desktop.pages = [yuanbao_page]

    mobile_page = mock.Mock()
    mobile_page.locator.return_value.count.return_value = 0
    mobile_page.on.side_effect = lambda event, fn: listeners.__setitem__(event, fn)

    def fake_goto(url: str, **kwargs: Any) -> None:
        resp = mock.Mock()
        resp.url = "https://finder.video.qq.com/251/20302/stodownload?encfilekey=SECRET-WX"
        resp.headers = {"content-type": "video/mp4"}
        listeners["response"](resp)

    mobile_page.goto.side_effect = fake_goto
    phone = mock.Mock()
    phone.new_page.return_value = mobile_page
    browser = mock.Mock()
    browser.new_context.return_value = phone

    pw = mock.Mock()
    pw.chromium.launch_persistent_context.return_value = desktop
    pw.chromium.launch.return_value = browser
    pw_mod = mock.Mock()
    pw_mod.sync_playwright.return_value = _Ctx(pw)
    return pw_mod


def test_视频号_优先调用原版元宝换票脚本_规整统一元数据_缺互动量时_metrics_为空(tmp_path: Path) -> None:
    body = _video_bytes()
    out = tmp_path / "sph"
    seen_cmds: list[list[str]] = []

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        seen_cmds.append(cmd)
        output_idx = cmd.index("--output") + 1
        target = Path(cmd[output_idx])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
        payload = {
            "source_url": "https://weixin.qq.com/sph/AbCdEf123456",
            "author": "阿花",
            "description": "一条视频号",
            "wx_export_id": "e-1",
            "output": str(target.resolve()),
            "content_type": "video/mp4",
            "downloaded_bytes": len(body),
            "duration_seconds": 61.2,
            "width": 1080,
            "height": 1920,
            "video_codec": "h264",
        }
        done = mock.Mock()
        done.returncode = 0
        done.stdout = "继续：请在独立 Chrome 窗口扫码登录元宝。\n元宝登录成功。\n" + json.dumps(payload, ensure_ascii=False)
        done.stderr = ""
        return done

    with (
        mock.patch.object(xp, "find_browser", return_value="/usr/bin/google-chrome"),
        mock.patch.object(xp, "find_tool", return_value="/usr/local/bin/ffmpeg"),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(body))),
    ):
        result = xp.download_shipinhao(
            "https://weixin.qq.com/sph/AbCdEf123456",
            out,
            browser_profile=tmp_path / "profile",
            interactive_login=True,
            chrome="/custom/chrome",
            ffmpeg="/custom/ffmpeg",
        )

    assert seen_cmds, "应直接调用 wxchannels_download.py"
    cmd = seen_cmds[0]
    assert cmd[1].endswith("skills/chaijie/mmb-xiazai/scripts/wxchannels_download.py") or cmd[1].endswith(
        "wxchannels_download.py"
    )
    assert "--profile-dir" in cmd and str(tmp_path / "profile") in cmd
    assert "--interactive-login" in cmd
    assert "--chrome" in cmd and "/custom/chrome" in cmd
    assert "--ffmpeg" in cmd and "/custom/ffmpeg" in cmd

    assert result["platform"] == "shipinhao"
    assert result["content_id"] == "AbCdEf123456"
    assert result["metrics"] == {}
    assert result["author"] == "阿花"
    assert result["title"] == "一条视频号"
    assert result["download"]["method"] == "yuanbao_playable_page"
    assert result["download"]["export_id"] == "e-1"
    raw = (out / "download.json").read_text(encoding="utf-8")
    assert "SECRET-WX" not in raw
    assert "encfilekey" not in raw


def test_视频号_元宝未登录返回码3_提示扫码或本地文件(tmp_path: Path) -> None:
    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        done = mock.Mock()
        done.returncode = 3
        done.stdout = ""
        done.stderr = "ERROR: Yuanbao parse request failed with HTTP 401. Run again with --interactive-login."
        return done

    with (
        mock.patch.object(xp, "find_browser", return_value="/usr/bin/google-chrome"),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run),
    ):
        with pytest.raises(xp.NeedLocalFileError) as found:
            xp.download_shipinhao("https://weixin.qq.com/sph/AbCdEf123456", tmp_path)

    message = str(found.value)
    assert "本地" in message
    assert "登录" in message
    assert "--interactive-login" in message


def test_视频号_不读会员浏览器_Cookie() -> None:
    signature = inspect.signature(xp.download_shipinhao)
    assert "browser_profile" in signature.parameters
    assert "interactive_login" in signature.parameters
    assert "chrome" in signature.parameters
    assert "ffmpeg" in signature.parameters


def test_原版_wxchannels_download_跨三系统查找_chrome_与_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "skills" / "chaijie" / "mmb-xiazai" / "scripts" / "wxchannels_download.py"
    spec = importlib.util.spec_from_file_location("mmb_wxchannels_download", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setenv("LOCALAPPDATA", r"C:\Users\demo\AppData\Local")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\demo")

    chrome_list = " ".join(mod.chrome_candidates())
    assert "/Applications/Google Chrome.app" in chrome_list
    assert "/usr/bin/google-chrome" in chrome_list
    assert "chrome.exe" in chrome_list.lower()
    assert "msedge.exe" in chrome_list.lower()

    ffmpeg_list = " ".join(mod.ffmpeg_candidates())
    assert "/opt/homebrew/bin/ffmpeg" in ffmpeg_list
    assert "/usr/bin/ffmpeg" in ffmpeg_list
    assert "ffmpeg.exe" in ffmpeg_list.lower()

    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_text("", encoding="utf-8")
    assert mod.find_chrome(str(fake_chrome)) == str(fake_chrome)

    fake_ffmpeg = tmp_path / "ffmpeg.exe"
    fake_ffmpeg.write_text("", encoding="utf-8")
    assert mod.find_ffmpeg(str(fake_ffmpeg)) == str(fake_ffmpeg)
    assert mod.sanitize_filename("作者: 标题/测试?") == "作者 标题 测试"


def test_原版_wxchannels_download_元宝换票与iPhone上下文抓流核心逻辑() -> None:
    import importlib.util

    script = Path(__file__).resolve().parents[1] / "skills" / "chaijie" / "mmb-xiazai" / "scripts" / "wxchannels_download.py"
    spec = importlib.util.spec_from_file_location("mmb_wxchannels_download_flow", script)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 验证 parse_share_url 走元宝 /api/weixin/get_parse_result
    fake_page = mock.Mock()
    fake_page.evaluate.return_value = _json_answer({"data": _yuanbao_data()})
    parsed = mod.parse_share_url(mock.Mock(), fake_page, "https://weixin.qq.com/sph/AbCdEf123456")
    assert parsed["data"]["playable_url"] == "https://wxapp.tc.qq.com/play"

    # 验证 resolve_media_url 使用 iPhone UA 抓流
    listeners: dict[str, Any] = {}
    mobile_page = mock.Mock()
    mobile_page.locator.return_value.count.return_value = 0
    mobile_page.on.side_effect = lambda event, fn: listeners.__setitem__(event, fn)

    def fake_goto(url: str, **kwargs: Any) -> None:
        resp = mock.Mock()
        resp.status = 200
        resp.url = "https://finder.video.qq.com/251/20302/stodownload?encfilekey=ABC"
        resp.headers = {"content-type": "video/mp4"}
        listeners["response"](resp)

    mobile_page.goto.side_effect = fake_goto
    phone_ctx = mock.Mock()
    phone_ctx.new_page.return_value = mobile_page
    browser = mock.Mock()
    browser.new_context.return_value = phone_ctx
    pw = mock.Mock()
    pw.chromium.launch.return_value = browser

    media_url = mod.resolve_media_url(pw, "https://wxapp.tc.qq.com/play", "/usr/bin/google-chrome")
    assert "stodownload" in media_url
    ctx_kwargs = browser.new_context.call_args.kwargs
    assert "iPhone" in ctx_kwargs["user_agent"]
    assert ctx_kwargs["is_mobile"] is True


# ---- B站 / 公开直链 ----


def test_B站_走_ytdlp(tmp_path: Path) -> None:
    out = tmp_path / "bili"
    out.mkdir()

    def fake_run(cmd: list[str], **kwargs: Any) -> Any:
        (out / "BV1xx411c7mD.mp4").write_bytes(_video_bytes())
        done = mock.Mock()
        done.returncode = 0
        done.stdout = ""
        done.stderr = ""
        return done

    with (
        mock.patch.object(xp, "find_tool", return_value="/usr/bin/yt-dlp"),
        mock.patch("mmb.xiazai_platforms.subprocess.run", side_effect=fake_run),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(xp.MIN_VIDEO_BYTES + 10)),
    ):
        result = xp.download_generic("https://www.bilibili.com/video/BV1xx411c7mD", out)

    assert result["platform"] == "other"
    assert result["content_id"] == "BV1xx411c7mD"


def test_公开直链_无_ytdlp_走标准库直接下载(tmp_path: Path) -> None:
    body = _video_bytes()

    class FakeOpener:
        def open(self, request: Any, timeout: int = 0) -> Any:
            response = mock.Mock()
            response.headers = {"Content-Type": "video/mp4"}
            response.read.side_effect = [body, b""]
            return _Ctx(response)

    out = tmp_path / "direct"
    with (
        mock.patch.object(xp, "find_tool", return_value=None),
        mock.patch.object(xp, "_default_opener", return_value=FakeOpener()),
        mock.patch.object(xp, "_verify_media", return_value=_media_fields(len(body))),
    ):
        result = xp.download_generic("https://cdn.example.com/demo/sample123.mp4?token=SECRET-DL", out)

    assert result["download"]["method"] == "http_direct"
    raw = (out / "download.json").read_text(encoding="utf-8")
    assert "SECRET-DL" not in raw


# ---- 统一元数据契约：download.json 先过 redact，且保护本地路径 ----


def test_统一元数据契约_五项必填_并过脱敏_本地路径不被误抹(tmp_path: Path) -> None:
    media = tmp_path / "13912345678.mp4"
    media.write_bytes(b"\x00" * 100)
    meta = xp.build_metadata(
        platform="douyin",
        content_id="7123456789012345678",
        url="https://www.douyin.com/video/7123456789012345678?token=SECRET-TOKEN",
        title="标题 https://sns-video-bd.xhscdn.com/stream/abc?sign=SECRET-SIGN",
        author="小美",
        metrics={"likes": 1200},
        media_path=media,
        method="yt-dlp",
    )

    for field in ("platform", "content_id", "url", "source_url", "title", "author", "metrics", "media", "downloaded_at"):
        assert field in meta, field
    target = xp.write_download_json(tmp_path, meta)
    text = target.read_text(encoding="utf-8")
    assert "SECRET-TOKEN" not in text
    assert "SECRET-SIGN" not in text
    saved = json.loads(text)
    assert saved["media"]["path"] == str(media.resolve())


def test_元数据脱敏_Cookie_绝不进_download_json(tmp_path: Path) -> None:
    media = tmp_path / "a.mp4"
    media.write_bytes(b"\x00" * 100)
    meta = xp.build_metadata(
        platform="douyin",
        content_id="1",
        url="https://www.douyin.com/video/1",
        title="t",
        author="a",
        metrics={},
        media_path=media,
        method="yt-dlp",
        extra={"description": "Cookie: sessionid=SECRET-SESSION Authorization: Bearer SECRET-BEARER"},
    )

    target = xp.write_download_json(tmp_path, meta)
    text = target.read_text(encoding="utf-8")
    assert "SECRET-SESSION" not in text
    assert "SECRET-BEARER" not in text


def test_命令行遇到验证墙_返回专用退出码_并说清需要本地文件(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def wall(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise xp.NeedLocalFileError("抖音弹了验证码，请把视频保存到本地再来。")

    monkeypatch.setattr(xp, "run_download", wall)
    code = xiazai_engine.run(
        tmp_path,
        tmp_path,
        home,
        ["download", "https://www.douyin.com/video/7123456789012345678", "--out", str(tmp_path / "out")],
    )

    output = capsys.readouterr().out
    assert code == xp.EXIT_NEED_LOCAL_FILE
    assert "需要本地文件" in output
    assert "本地" in output


def test_入口_download_小红书_走纯_python(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    called: dict[str, Any] = {}
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    def fake_xhs(url: str, out: Path, **kwargs: Any) -> dict[str, Any]:
        called["url"] = url
        called["out"] = out
        return xp.build_metadata(
            platform="xiaohongshu",
            content_id="abc",
            url=url,
            title="t",
            author="a",
            metrics={},
            media_path=out / "a.mp4",
            method="xhs_initial_state",
        )

    monkeypatch.setattr(xp, "download_xiaohongshu", fake_xhs)

    result = xp.run_download(
        "https://www.xiaohongshu.com/explore/abc",
        out_dir,
        browser_profile=None,
    )

    assert called["out"] == out_dir
    assert result["platform"] == "xiaohongshu"
