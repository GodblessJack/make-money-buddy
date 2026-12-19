"""外部来源要用的依赖：能找到就复用，找不到就装到用户自己的目录。

安装不写系统目录、不改 shell 配置：

- 飞书：优先复用官方 `lark-cli`；没有时用官方 npm 包安装。登录仍由本人授权，
  后台不会替用户点确认，也不会保存令牌。
- 微信：优先用已有 `wx-cli`，没有时从上游 GitHub Release 取当前平台二进制。
  只检查「工具能不能只读查询」，不自行提取数据库密钥。
- PDF：公开链接返回 PDF 时，把纯 Python 的 pypdf 装到 `~/.mmb/deps/python`。
"""

from __future__ import annotations

import io
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import atomic

WX_RELEASE_API = "https://api.github.com/repos/pandorafuture/wx-cli/releases/latest"
USER_AGENT = "MakeMoneyBuddy-Dependency-Installer/1.0"
DOWNLOAD_LIMIT = 128 * 1024 * 1024

# 写这个环境变量就是不自动安装：只探测、如实说「还没装」。测试与离线环境用它，免得安装命令去碰网络。
OFFLINE_ENV = "MMB_DEPS_OFFLINE"


def offline() -> bool:
    return bool(os.environ.get(OFFLINE_ENV, "").strip())


@dataclass(frozen=True)
class Dependency:
    ok: bool
    path: Path | None
    detail: str
    installed: bool = False
    needs_authorization: bool = False


def _tool_in_home(home: Path, name: str, *, windows: bool = False) -> Path | None:
    names = (f"{name}.exe", f"{name}.cmd", name) if windows else (name,)
    for folder in (
        home / ".mmb" / "deps" / "bin",
        home / ".local" / "bin",
        Path("/opt/homebrew/bin"),
        Path("/usr/local/bin"),
    ):
        for candidate in names:
            path = folder / candidate
            if path.is_file():
                return path
    found = shutil.which(name)
    return Path(found) if found else None


def locate_lark(home: Path) -> Path | None:
    override = os.environ.get("MMB_LARK_CLI", "").strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_file() else None
    return _tool_in_home(home, "lark-cli", windows=os.name == "nt")


def _run(command: list[str], *, timeout: int = 180) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None


def ensure_lark(home: Path, *, install: bool = True) -> Dependency:
    """找到或安装 lark-cli。安装成功不等于已经登录，授权状态另查。"""
    found = locate_lark(home)
    if found is not None:
        return Dependency(True, found, "已找到飞书官方命令行工具。")
    if not install or offline():
        return Dependency(False, None, "还没安装飞书官方命令行工具 lark-cli。")
    npx = shutil.which("npx")
    if npx is None:
        return Dependency(
            False,
            None,
            "电脑上缺少 Node.js 的 npx，暂时没法安装 lark-cli；装好 Node.js 后重新扫描即可。",
        )
    done = _run([npx, "--yes", "@larksuite/cli@latest", "install"], timeout=240)
    found = locate_lark(home)
    if done is not None and done.returncode == 0 and found is not None:
        return Dependency(True, found, "已自动安装飞书官方命令行工具 lark-cli。", installed=True)
    return Dependency(
        False,
        found,
        "自动安装 lark-cli 没完成；检查网络后重新扫描，已经装好的其它依赖不受影响。",
    )


def lark_authorized(cli: Path) -> tuple[bool, str]:
    """只读查登录身份；不输出、不保存 openId、姓名或 token。"""
    done = _run([str(cli), "auth", "status"], timeout=30)
    if done is None or done.returncode != 0:
        return False, "飞书命令行还没有可用的登录授权。"
    raw = done.stdout.strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return False, "飞书命令行没有返回可识别的授权状态。"
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        return False, "飞书命令行返回了无法识别的授权状态。"
    identities = data.get("identities") if isinstance(data, dict) else None
    user = identities.get("user") if isinstance(identities, dict) else None
    ready = isinstance(user, dict) and user.get("available") is True and str(user.get("status") or "").lower() == "ready"
    if ready:
        return True, "飞书用户身份已授权，可以只读扫描。"
    return False, "飞书用户身份还没授权；请在终端运行 lark-cli auth login，由你本人完成登录。"


def locate_wx(home: Path) -> Path | None:
    override = os.environ.get("MMB_WX_CLI", "").strip()
    if override:
        path = Path(override).expanduser()
        return path if path.is_file() else None
    known = [
        home / ".mmb" / "deps" / "wechat" / ("wx-cli.exe" if os.name == "nt" else "wx-cli"),
        home / "Documents" / "ChatGPT" / "MakeMoneyBuddy" / "tools" / "wechat" / "bin" / "wx-cli",
        home / ".local" / "bin" / "wx-cli",
        Path("/opt/homebrew/bin/wx-cli"),
        Path("/usr/local/bin/wx-cli"),
    ]
    for path in known:
        if path.is_file():
            return path
    found = shutil.which("wx-cli")
    return Path(found) if found else None


def _wx_asset_variants() -> tuple[str, ...]:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    x64 = machine in ("x86_64", "amd64")
    if system == "darwin":
        return ("macos-arm64", "darwin-arm64", "mac-arm64") if arm else ("macos-amd64", "macos-x86_64", "darwin-amd64")
    if system == "linux":
        return ("linux-arm64", "linux-aarch64") if arm else ("linux-amd64", "linux-x86_64")
    if system == "windows":
        return ("windows-arm64",) if arm else ("windows-amd64", "windows-x64")
    return ()


def _download(url: str, limit: int = DOWNLOAD_LIMIT) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise OSError("下载内容超过安全大小上限。")
    return bytes(data)


def _binary_from_archive(name: str, payload: bytes) -> bytes | None:
    lower = name.lower()
    if lower.endswith((".tar.gz", ".tgz")):
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:gz") as archive:
            for member in archive.getmembers():
                if not member.isfile() or Path(member.name).name.lower() not in ("wx-cli", "wx-cli.exe"):
                    continue
                stream = archive.extractfile(member)
                if stream is not None:
                    return stream.read()
    elif lower.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            for zip_member in archive.infolist():
                if Path(zip_member.filename).name.lower() not in ("wx-cli", "wx-cli.exe") or zip_member.is_dir():
                    continue
                return archive.read(zip_member)
    return None


def install_wx(home: Path) -> Dependency:
    """从上游 Release 取当前平台二进制，装到用户目录；不碰系统权限与微信密钥。"""
    request = urllib.request.Request(WX_RELEASE_API, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            release = json.loads(response.read(2_000_000).decode("utf-8"))
    except (OSError, ValueError):
        return Dependency(False, None, "连不上 wx-cli 的发布页，微信依赖还没装上。")
    assets = release.get("assets") if isinstance(release, dict) else None
    variants = _wx_asset_variants()
    chosen: dict[str, Any] | None = None
    if isinstance(assets, list):
        for asset in assets:
            name = str(asset.get("name") or "").casefold() if isinstance(asset, dict) else ""
            if name.endswith((".tar.gz", ".tgz", ".zip")) and any(item in name for item in variants):
                chosen = asset
                break
    if chosen is None or not isinstance(chosen.get("browser_download_url"), str):
        return Dependency(
            False,
            None,
            f"上游没有发布适合这台电脑（{platform.system()} {platform.machine()}）的 wx-cli 安装包。",
        )
    try:
        payload = _download(chosen["browser_download_url"])
        binary = _binary_from_archive(str(chosen.get("name") or ""), payload)
    except (OSError, tarfile.TarError, zipfile.BadZipFile):
        return Dependency(False, None, "下载 wx-cli 没完成，检查网络后重新扫描即可。")
    if not binary:
        return Dependency(False, None, "下载包没有校验文件；这次没有执行里面的任何内容。")
    target = home / ".mmb" / "deps" / "wechat" / ("wx-cli.exe" if os.name == "nt" else "wx-cli")
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic.write(target, binary)
    try:
        target.chmod(0o755)
        meta = {"来源": WX_RELEASE_API, "版本": str(release.get("tag_name") or ""), "文件": target.name}
        atomic.write(target.parent / "install.json", (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError:
        pass
    return Dependency(True, target, f"已自动安装 wx-cli {release.get('tag_name') or ''}。".strip(), installed=True)


def ensure_wx(home: Path, *, install: bool = True) -> Dependency:
    found = locate_wx(home)
    if found is not None:
        probe = _run([str(found), "search", "__mmb_wx_dependency_probe__", "--limit", "1", "--format", "json", "--no-server"], timeout=20)
        if probe is not None and probe.returncode == 0:
            return Dependency(True, found, "已找到可用的微信只读依赖 wx-cli。")
        return Dependency(
            False,
            found,
            "wx-cli 已安装，但还没有拿到本机微信的只读授权或数据库密钥。它不会自动重启微信；请在终端完成一次授权后再扫描。",
            needs_authorization=True,
        )
    if not install or offline():
        return Dependency(False, None, "还没安装微信只读依赖 wx-cli。")
    result = install_wx(home)
    if not result.ok or result.path is None:
        return result
    return ensure_wx(home, install=False)


def probe_ffmpeg() -> Dependency:
    """真跑探针验证 ffmpeg 调得动：不只是找得到，还要 `ffmpeg -version` 真执行成功。"""
    found = shutil.which("ffmpeg")
    if found is None:
        return Dependency(False, None, "还没安装 ffmpeg；装好之后剪口播、分离人声这些活才能干。")
    probe = _run([found, "-version"], timeout=15)
    if probe is None or probe.returncode != 0:
        return Dependency(False, Path(found), "找到了 ffmpeg，但跑不起来；重新安装 ffmpeg 后再试。")
    first = (probe.stdout or "").splitlines()[0].strip() if probe.stdout else ""
    return Dependency(True, Path(found), first or "ffmpeg 可用。")


def pdf_reader(home: Path) -> tuple[Any | None, str]:
    """返回能读 PDF 的模块；缺了就把 pypdf 装到 MMB 自己的依赖目录。"""
    try:
        import pypdf  # type: ignore[import-not-found]

        return pypdf, "已找到 PDF 读取器。"
    except ImportError:
        pass
    target = home / ".mmb" / "deps" / "python"
    if str(target) not in sys.path:
        sys.path.insert(0, str(target))
    try:
        import pypdf

        return pypdf, "已从 MMB 依赖目录加载 PDF 读取器。"
    except ImportError:
        pass
    target.mkdir(parents=True, exist_ok=True)
    done = _run(
        [
            sys.executable,
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--quiet",
            "--target",
            str(target),
            "pypdf>=5,<7",
        ],
        timeout=240,
    )
    if done is None or done.returncode != 0:
        return None, "PDF 链接需要 pypdf，自动安装没有完成。"
    try:
        import pypdf

        return pypdf, "已自动安装 PDF 读取依赖。"
    except ImportError:
        return None, "PDF 读取依赖已安装，但当前进程还没有加载成功。"
