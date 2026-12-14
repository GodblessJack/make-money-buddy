#!/usr/bin/env python3
"""Download one WeChat Channels video from a public share URL.

The script uses Yuanbao only to resolve a playable page, then resolves the
temporary media URL in an iPhone browser context. It never launches, reads, or
controls WeChat.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import urlparse  # noqa: F401

SHARE_RE = re.compile(r"^https://weixin\.qq\.com/sph/[A-Za-z0-9_-]+/?$")
DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/148.0.0.0 Safari/537.36"
)
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/17.5 Mobile/15E148 Safari/604.1"
)


def fail(message: str, code: int = 2) -> NoReturn:
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(code)


def local_tool_candidates(relative: str) -> list[str]:
    roots = [Path.cwd(), *Path(__file__).resolve().parents[:5]]
    seen: set[Path] = set()
    candidates: list[str] = []
    for root in roots:
        candidate = (root / relative).resolve()
        if candidate not in seen and candidate.is_file():
            seen.add(candidate)
            candidates.append(str(candidate))
    return candidates


def chrome_candidates(explicit: str | None = None) -> list[str]:
    """Return cross-platform Chrome/Edge/Chromium candidates across macOS, Linux, and Windows."""
    raw: list[str | None] = [
        explicit,
        os.environ.get("CHROME_BIN"),
        # macOS
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        # Linux
        "/usr/bin/google-chrome",
        "/usr/bin/google-chrome-stable",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/microsoft-edge",
        # Windows system-wide Chrome / Edge
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        raw.extend(
            [
                os.path.join(local_app, "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(local_app, "Microsoft", "Edge", "Application", "msedge.exe"),
            ]
        )
    raw.extend(
        [
            shutil.which("google-chrome"),
            shutil.which("google-chrome-stable"),
            shutil.which("chromium"),
            shutil.which("chromium-browser"),
            shutil.which("chrome"),
            shutil.which("msedge"),
            shutil.which("microsoft-edge"),
        ]
    )
    return [candidate for candidate in raw if candidate]


def find_chrome(explicit: str | None) -> str | None:
    for candidate in chrome_candidates(explicit):
        if Path(candidate).is_file():
            return str(Path(candidate))
    return None


def read_cookies(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"Cookie file does not exist: {path}")
    except json.JSONDecodeError as exc:
        fail(f"Cookie file is not valid JSON: {path}: {exc}")

    items = payload.get("cookies") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        fail("Cookie file must be a JSON list or an object containing a cookies list")

    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        value = str(item.get("value") or "")
        domain = str(item.get("domain") or ".tencent.com").strip()
        if not name:
            continue
        cookie: dict[str, Any] = {
            "name": name,
            "value": value,
            "domain": domain,
            "path": str(item.get("path") or "/"),
            "secure": bool(item.get("secure", True)),
            "httpOnly": bool(item.get("httpOnly", False)),
        }
        expires = item.get("expires", item.get("expirationDate"))
        if isinstance(expires, (int, float)) and expires > 0:
            cookie["expires"] = float(expires)
        normalized.append(cookie)
    return normalized


def prepare_yuanbao_context(playwright: Any, args: argparse.Namespace) -> Any:
    chrome = find_chrome(args.chrome)
    launch_args = [
        "--window-position=120,80",
        "--window-size=1280,900",
    ]
    context = playwright.chromium.launch_persistent_context(
        str(args.profile_dir.resolve()),
        executable_path=chrome,
        headless=not args.interactive_login,
        user_agent=DESKTOP_UA,
        viewport={"width": 1280, "height": 900},
        args=launch_args,
    )
    cookies = read_cookies(args.cookie_file)
    if cookies:
        context.add_cookies(cookies)
    return context


def click_login_and_wait(context: Any, page: Any, timeout_seconds: int) -> None:
    page.goto("https://yuanbao.tencent.com/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(5000)
    login = page.get_by_role("button", name="登录", exact=True)
    if login.count():
        try:
            login.first.click(timeout=8000)
        except Exception:
            pass
    print("继续：请在独立 Chrome 窗口扫码登录元宝。", flush=True)
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        names = {cookie["name"] for cookie in context.cookies()}
        if "hy_user" in names and "hy_token" in names:
            print("元宝登录成功。", flush=True)
            return
        page.wait_for_timeout(1500)
    fail("Timed out waiting for Yuanbao login", 3)


def parse_share_url(context: Any, page: Any, share_url: str) -> dict[str, Any]:
    page.goto("https://yuanbao.tencent.com/", wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(1200)
    raw = page.evaluate(
        """
        async (shareUrl) => {
          const response = await fetch('/api/weixin/get_parse_result', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({
              type: 'video_channel_url',
              url: shareUrl,
              scene: 1
            })
          });
          return {status: response.status, text: await response.text()};
        }
        """,
        share_url,
    )
    if raw["status"] != 200:
        fail(
            f"Yuanbao parse request failed with HTTP {raw['status']}. "
            "Run again with --interactive-login.",
            3,
        )
    try:
        payload = json.loads(raw["text"])
    except json.JSONDecodeError:
        fail("Yuanbao returned a non-JSON response", 3)
    if not isinstance(payload, dict):
        fail("Yuanbao returned a non-object JSON response", 3)
    data = payload.get("data") or {}
    if not isinstance(data, dict) or not data.get("playable_url"):
        fail(f"Yuanbao parse response has no playable_url: {payload.get('msg', '')}", 3)
    return dict(payload)


def resolve_media_url(playwright: Any, playable_url: str, chrome: str | None) -> str:
    browser = playwright.chromium.launch(executable_path=chrome, headless=True)
    context = browser.new_context(
        user_agent=MOBILE_UA,
        viewport={"width": 430, "height": 932},
        device_scale_factor=3,
        is_mobile=True,
        has_touch=True,
        locale="zh-CN",
    )
    page = context.new_page()
    media_responses: list[tuple[int, str, str]] = []

    def on_response(response: Any) -> None:
        content_type = (response.headers or {}).get("content-type", "").lower()
        if (
            "stodownload" in response.url
            or "finder.video.qq.com" in response.url
            or "video/mp4" in content_type
        ):
            media_responses.append((response.status, response.url, content_type))

    page.on("response", on_response)
    page.goto(playable_url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(9500)

    media_url = ""
    videos = page.locator("video")
    for index in range(videos.count()):
        try:
            media_url = str(
                videos.nth(index).evaluate(
                    "(video) => video.currentSrc || video.src || ''"
                )
                or ""
            )
        except Exception:
            media_url = ""
        if media_url:
            break

    if not media_url:
        try:
            page.mouse.click(215, 466)
            page.wait_for_timeout(3000)
            for index in range(videos.count()):
                media_url = str(
                    videos.nth(index).evaluate(
                        "(video) => video.currentSrc || video.src || ''"
                    )
                    or ""
                )
                if media_url:
                    break
        except Exception:
            pass

    if not media_url:
        for status, url, content_type in reversed(media_responses):
            if status == 200 and ("stodownload" in url or "video/mp4" in content_type):
                media_url = url
                break

    context.close()
    browser.close()
    if not media_url:
        fail("Could not resolve a video URL from the playable page; iPhone UA was used", 4)
    return media_url


def sanitize_filename(value: str) -> str:
    value = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip(" .")
    return value[:120] or "wxchannels-video"


def download(media_url: str, destination: Path) -> tuple[int, str]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".part")
    request = urllib.request.Request(
        media_url,
        headers={
            "User-Agent": MOBILE_UA,
            "Referer": "https://channels.weixin.qq.com/",
            "Accept": "*/*",
        },
    )
    try:
        try:
            import certifi

            ssl_context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ssl_context = ssl.create_default_context()
        with urllib.request.urlopen(request, timeout=90, context=ssl_context) as response:
            content_type = response.headers.get("Content-Type", "")
            if "video" not in content_type.lower() and "octet-stream" not in content_type.lower():
                fail(f"Unexpected media content type: {content_type}", 4)
            total = 0
            with temporary.open("wb") as output:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    output.write(chunk)
                    total += len(chunk)
        if total < 64 * 1024:
            fail(f"Downloaded media is too small to be a video: {total} bytes", 4)
        os.replace(temporary, destination)
        return total, str(content_type)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def ffmpeg_candidates(explicit: str | None = None) -> list[str]:
    """Return cross-platform ffmpeg candidates across macOS Homebrew, Linux, and Windows."""
    raw: list[str | None] = [
        explicit,
        os.environ.get("FFMPEG_BIN"),
        *local_tool_candidates(".tools/bin/ffmpeg"),
        *local_tool_candidates(".tools/bin/ffmpeg.exe"),
        *local_tool_candidates("tools/bin/ffmpeg"),
        *local_tool_candidates("tools/bin/ffmpeg.exe"),
        shutil.which("ffmpeg"),
        "/opt/homebrew/bin/ffmpeg",
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
    ]
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        raw.append(os.path.join(local_app, "Microsoft", "WinGet", "Links", "ffmpeg.exe"))
    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        raw.append(os.path.join(user_profile, "scoop", "shims", "ffmpeg.exe"))
    return [candidate for candidate in raw if candidate]


def find_ffmpeg(explicit: str | None) -> str | None:
    for candidate in ffmpeg_candidates(explicit):
        if Path(candidate).is_file():
            return str(Path(candidate))
    return None


def media_metadata(path: Path, ffmpeg: str | None) -> dict[str, Any]:
    result: dict[str, Any] = {"bytes": path.stat().st_size}
    if not ffmpeg:
        return result
    ffmpeg_path = Path(ffmpeg)
    probe_name = "ffprobe.exe" if ffmpeg_path.suffix.lower() == ".exe" else "ffprobe"
    probe = ffmpeg_path.with_name(probe_name)
    if probe.is_file():
        process = subprocess.run(
            [
                str(probe),
                "-v",
                "error",
                "-show_entries",
                "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if process.returncode == 0:
            try:
                payload = json.loads(process.stdout)
                result["probe"] = payload
                duration = (payload.get("format") or {}).get("duration")
                if duration:
                    result["duration_seconds"] = round(float(duration), 3)
                for stream in payload.get("streams") or []:
                    if stream.get("codec_type") == "video":
                        result["width"] = stream.get("width")
                        result["height"] = stream.get("height")
                        result["fps"] = stream.get("r_frame_rate")
                        result["video_codec"] = stream.get("codec_name")
                    elif stream.get("codec_type") == "audio":
                        result["audio_codec"] = stream.get("codec_name")
                return result
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

    process = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    text = process.stderr
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if duration_match:
        hours, minutes, seconds = duration_match.groups()
        result["duration_seconds"] = round(
            int(hours) * 3600 + int(minutes) * 60 + float(seconds), 3
        )
    video_match = re.search(r"Video:\s*([^\s,]+).*?(\d{2,5})x(\d{2,5})", text)
    if video_match:
        result["video_codec"], result["width"], result["height"] = video_match.groups()
        result["width"] = int(result["width"])
        result["height"] = int(result["height"])
        fps_match = re.search(r"(\d+(?:\.\d+)?) fps", text)
        if fps_match:
            result["fps"] = float(fps_match.group(1))
    if "Audio:" in text:
        audio_match = re.search(r"Audio:\s*([^\s,]+)", text)
        if audio_match:
            result["audio_codec"] = audio_match.group(1)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="weixin.qq.com/sph share URL")
    parser.add_argument("--output-dir", type=Path, default=Path("output/media"))
    parser.add_argument("--output", type=Path, help="Explicit output video path")
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=Path(".wxchannels-profile"),
        help="Playwright persistent browser profile",
    )
    parser.add_argument("--cookie-file", type=Path, help="Optional cookie JSON")
    parser.add_argument("--chrome", help="Chrome/Chromium executable")
    parser.add_argument("--ffmpeg", help="ffmpeg executable")
    parser.add_argument(
        "--interactive-login",
        action="store_true",
        help="Open Yuanbao login when authentication is missing",
    )
    parser.add_argument("--login-timeout", type=int, default=300)
    args = parser.parse_args()

    if not SHARE_RE.match(args.url.strip()):
        fail("Only https://weixin.qq.com/sph/<id> URLs are supported")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        fail("Playwright is required: python -m pip install playwright")

    chrome = find_chrome(args.chrome)
    with sync_playwright() as playwright:
        context = prepare_yuanbao_context(playwright, args)
        page = context.pages[0] if context.pages else context.new_page()

        if args.interactive_login:
            names = {cookie["name"] for cookie in context.cookies()}
            if "hy_user" not in names or "hy_token" not in names:
                click_login_and_wait(context, page, args.login_timeout)

        try:
            parsed = parse_share_url(context, page, args.url.strip())
        finally:
            context.close()

        data = parsed.get("data") or {}
        media_url = resolve_media_url(playwright, data["playable_url"], chrome)

    author = str(data.get("author") or "").strip()
    description = str(data.get("desc") or "").strip()
    name = sanitize_filename(" - ".join(part for part in (author, description) if part))
    output = args.output or (args.output_dir / f"{name}.mp4")
    total, content_type = download(media_url, output)
    metadata = media_metadata(output, find_ffmpeg(args.ffmpeg))
    metadata.update(
        {
            "source_url": args.url.strip(),
            "author": author,
            "description": description,
            "wx_export_id": data.get("wx_export_id"),
            "output": str(output.resolve()),
            "content_type": content_type,
            "downloaded_bytes": total,
        }
    )
    metadata_path = output.with_suffix(".download.json")
    metadata_path.write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(metadata, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
