#!/usr/bin/env python3
"""检查 Arc CLI；缺命令就安装，缺登录状态就启动官方配置流程。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

PACKAGE = "@volcengine/ark-cli"
CONSOLE = "https://console.volcengine.com/ark/region:ark+cn-beijing/apiKey"


def say(message: str) -> None:
    print(message, flush=True)


def env() -> dict[str, str]:
    values = dict(os.environ)
    values["ARKCLI_NO_UPDATE_NOTIFIER"] = "1"
    return values


def binary() -> str | None:
    found = shutil.which("arkcli")
    if found:
        return found
    npm = shutil.which("npm")
    if not npm:
        return None
    try:
        prefix = subprocess.run(
            [npm, "prefix", "-g"], check=True, capture_output=True, text=True, timeout=20, env=env()
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    for candidate in (Path(prefix) / "bin" / "arkcli", Path(prefix) / "arkcli.cmd"):
        if candidate.is_file():
            return str(candidate)
    return None


def install() -> str | None:
    npm = shutil.which("npm")
    if not npm:
        say("做封面需要先装 Arc CLI，但电脑上还缺 npm（Node.js）。")
        say("我已经打开 Node.js 下载页。安装 Node.js 后回到这里说「继续做封面」，我会自动装好 Arc CLI 并弹出配置指引。")
        webbrowser.open("https://nodejs.org/zh-cn/download")
        return None
    say(f"电脑上还没装 Arc CLI。我现在直接安装官方包 {PACKAGE}，中间不用你操作。")
    try:
        subprocess.run(
            [npm, "install", "-g", PACKAGE, "--include=optional"],
            check=True,
            timeout=600,
            env=env(),
        )
    except subprocess.TimeoutExpired:
        say("Arc CLI 安装超过 10 分钟，已经停下。网络恢复后说「继续做封面」，我会接着处理。")
        return None
    except (OSError, subprocess.CalledProcessError) as error:
        say(f"Arc CLI 自动安装没有成功：{error}")
        say("先不要换别的生图工具。把这段报错交给支持人员处理，再回来说「继续做封面」。")
        return None
    found = binary()
    if not found and sys.platform == "darwin":
        for candidate in (Path("/opt/homebrew/bin/arkcli"), Path("/usr/local/bin/arkcli"), Path.home() / ".local/bin/arkcli"):
            if candidate.is_file():
                found = str(candidate)
                break
    say("Arc CLI 安装完成。" if found else "安装命令跑完了，但命令行里还没找到 arkcli，请重开一次终端或 Codex 后再试。")
    return found


def status(cli: str) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [cli, "auth", "status", "--format", "json"],
            capture_output=True,
            text=True,
            timeout=40,
            env=env(),
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    text = result.stdout
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end < start:
        return {}
    try:
        value = json.loads(text[start : end + 1])
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def ready(data: dict[str, Any]) -> bool:
    raw_sso = data.get("volc_sso")
    raw_key = data.get("ark_api_key")
    sso = raw_sso if isinstance(raw_sso, dict) else {}
    api_key = raw_key if isinstance(raw_key, dict) else {}
    return bool(data.get("logged_in")) and not bool(sso.get("expired")) and bool(api_key.get("key"))


def authorize(cli: str, data: dict[str, Any]) -> int:
    missing_key = bool(data.get("logged_in")) and not (
        isinstance(data.get("ark_api_key"), dict) and data["ark_api_key"].get("key")
    )
    if missing_key:
        say("Arc CLI 已登录，但还没有可用于生图的 API Key。")
    else:
        say("检测到 Arc CLI 还没配置好。我现在启动官方登录，请在弹出的浏览器里完成授权。")

    if sys.stdin.isatty() and sys.stdout.isatty():
        try:
            done = subprocess.run([cli, "auth", "login", "volc-sso"], timeout=600, env=env())
        except subprocess.TimeoutExpired:
            say("登录页等待超过 10 分钟，已经停下。重新说「继续做封面」会再次打开。")
            return 3
        except OSError as error:
            say(f"没能自动打开登录：{error}。请在终端运行 arkcli auth login volc-sso。")
            return 3
        checked = status(cli)
        if done.returncode == 0 and ready(checked):
            say("Arc CLI 配置好了，可以继续生图。")
            return 0
        say("登录流程已结束，但 API Key 或登录状态还没就绪。")
        say(f"请打开 {CONSOLE}，登录火山方舟并创建或选中一把可用 API Key，再回到这里说「继续做封面」。")
        return 3

    try:
        pending = subprocess.run(
            [cli, "auth", "login", "--no-browser"],
            capture_output=True,
            text=True,
            timeout=60,
            env=env(),
        )
    except (OSError, subprocess.SubprocessError) as error:
        say(f"没能启动登录：{error}。")
        return 3
    payload: dict[str, Any] = {}
    start, end = pending.stdout.find("{"), pending.stdout.rfind("}")
    if start >= 0 and end >= start:
        try:
            parsed = json.loads(pending.stdout[start : end + 1])
            if isinstance(parsed, dict):
                payload = parsed
        except ValueError:
            pass
    url = str(payload.get("authorize_url") or "")
    if url:
        webbrowser.open(url)
        say("我已打开 Arc CLI 的官方授权页。请完成授权，把页面给出的授权码发回来。")
        say("拿到授权码后我会接着完成配置，然后继续做封面。")
        return 3
    say("Arc CLI 需要登录。请在终端运行 `arkcli auth login volc-sso`，浏览器打开后完成授权。")
    say(f"如果还没有 API Key，请到 {CONSOLE} 创建或选中一把可用 Key。")
    return 3


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    cli = binary()
    if not cli:
        cli = install()
        if not cli:
            return 2
    current = status(cli)
    if ready(current):
        say("Arc CLI 已安装并配置好，可以继续生图。")
        return 0
    return authorize(cli, current)


if __name__ == "__main__":
    raise SystemExit(main())
