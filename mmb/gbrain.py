"""大脑的必装索引层：gbrain 的检测、钉版本安装、source 的登记与同步。

gbrain（garrytan/gbrain，MIT）做索引与检索；大脑的本体仍是 `~/.mmb/brain/` 里的 Markdown。
skill 只读写 Markdown，绝不调用 gbrain 的内部 API——gbrain 升级只影响这一层（ADR-0004）。

三条纪律：

- **钉版本**：版本号写在 `mmb/gbrain.json`，升级 gbrain 是 MMB 的一次显式发版动作，不跟着上游自动升。
- **必装、不降级**：默认安装自动装好并用钉住的版本；装不上就是安装失败，不退回纯文件模式。
- **对会员透明**：macOS / Linux 走官方安装脚本；Windows 自动装 Bun 1.4.4+ 后从源码安装
  gbrain；不向会员解释 Bun、安装脚本、平台差异等技术细节。

装好之后，写大脑页面时由 `sync_after_write` 顺手在后台触发一次增量同步：只做索引，不等它、
失败静默，不挡会员干活。向量化保持 gbrain 的默认关：本模块不改会员的 gbrain 配置，也不调用
任何开启 embedding 的命令。

只用 Python 3.10+ 标准库；skill 的脚本仍只读写 Markdown，不 import 本模块。
"""

from __future__ import annotations

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import REPO, atomic, brain
from .links import reason, show
from .usage import entry_command

# 钉住的版本与索引来源名写在仓库里的这份配置：改它等于升级 gbrain，跟着 MMB 一起发版。
CONFIG_FILE = Path("mmb") / "gbrain.json"

# 会员家目录里的索引状态：哪些东西已经登记过，重复运行靠它保持幂等。
STATE_FILE = Path(".mmb") / "gbrain.json"

# 官方安装脚本（按钉住的标签取）；它的 --version 参数接受 v0.60.833.0 这样的标签。
INSTALL_URL = "https://raw.githubusercontent.com/garrytan/gbrain/{version}/scripts/install.sh"
TAG_PATTERN = re.compile(r"^v[0-9]+(?:\.[0-9]+){2,3}$")

# Windows 没有发布二进制，装 Bun 1.4.4+ 后用 bun 从源码安装钉住的标签（上游 CI 覆盖 Windows）。
BUN_MIN_VERSION = (1, 4, 4)
BUN_INSTALL_COMMAND = "irm https://bun.sh/install.ps1 | iex"
GBRAIN_GIT = "github:garrytan/gbrain"


def _command(binary: Path, *args: str) -> list[str]:
    """拼出启动命令：Windows 上 Bun 装的入口可能是 .cmd/.bat，要经 cmd.exe 才能启动。"""
    if binary.suffix.lower() in (".cmd", ".bat"):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(binary), *args]
    return [str(binary), *args]

# 官方安装脚本自己会建一个零密钥的本地 PGLite 大脑（会员资料不出本机）。
SOURCE_NAME = "Make Money Buddy 大脑"

DOWNLOAD_TIMEOUT = 20.0
INSTALL_TIMEOUT = 300.0
COMMAND_TIMEOUT = 120.0
VERSION_TIMEOUT = 5.0
STATUS_TIMEOUT = 5.0

Runner = Callable[[Sequence[str], float], subprocess.CompletedProcess[str]]
Fetcher = Callable[[str, float], bytes]
Which = Callable[[str], str | None]
SyncLauncher = Callable[[Sequence[str]], object]


class GbrainError(Exception):
    """gbrain 的配置读不出来。消息是给会员和维护者看的中文。"""


@dataclass(frozen=True)
class Config:
    """钉住的 gbrain 版本与索引来源名。"""

    version: str
    source: str


@dataclass(frozen=True)
class InstallResult:
    """一次安装尝试的结果：成没成、对会员说什么、装到了哪里。"""

    ok: bool
    message: str
    binary: Path | None = None


@dataclass(frozen=True)
class ConfigureResult:
    """登记索引来源并同步的结果。"""

    ok: bool
    message: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class IndexState:
    """`--check` 从 gbrain 读到的索引现状：已索引页数与最近同步时间，读不到的就是 None。"""

    pages: int | None = None
    last_sync: str | None = None
    never_synced: bool = False


@dataclass(frozen=True)
class SourceInfo:
    """`gbrain sources list` 里某一个来源的一行：页数与最近同步时间。"""

    pages: int | None
    last_sync: str | None
    never_synced: bool = False


def load_config(repo: Path = REPO) -> Config:
    """读 `mmb/gbrain.json`：版本号与来源名。读不出来或写坏了就说中文，不甩异常。"""
    path = repo / CONFIG_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise GbrainError(f"找不到 gbrain 的配置 {show(path)}（{reason(error)}）。") from error
    except ValueError as error:
        raise GbrainError(f"gbrain 的配置 {show(path)} 读不出来：{error}") from error
    if not isinstance(data, dict):
        raise GbrainError(f"gbrain 的配置 {show(path)} 应该是一组键值对。")
    version = data.get("version")
    source = data.get("source")
    if not isinstance(version, str) or not TAG_PATTERN.match(version):
        raise GbrainError(f"gbrain 的配置 {show(path)} 里 version 要写成 v0.60.833.0 这样的版本号。")
    if not isinstance(source, str) or not source.strip():
        raise GbrainError(f"gbrain 的配置 {show(path)} 里缺少 source（gbrain 里给大脑起的来源名）。")
    return Config(version=version, source=source.strip())


def _run(command: Sequence[str], timeout: float) -> subprocess.CompletedProcess[str]:
    """跑一条外部命令，超时与失败都不抛到这里以外。"""
    return subprocess.run(
        list(command),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _fetch(url: str, timeout: float) -> bytes:
    """下载官方安装脚本。"""
    request = urllib.request.Request(url, headers={"User-Agent": "make-money-buddy"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return bytes(response.read())


def locate(home: Path, which: Which = shutil.which) -> Path | None:
    """这台机器上的 gbrain：先看 PATH，再看官方安装脚本与 Bun 默认放的位置。"""
    found = which("gbrain")
    if found:
        return Path(found)
    candidates = (
        home / ".local" / "bin" / "gbrain",
        home / ".bun" / "bin" / "gbrain.exe",
        home / ".bun" / "bin" / "gbrain.cmd",
        home / ".bun" / "bin" / "gbrain",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def locate_bun(home: Path, which: Which = shutil.which) -> Path | None:
    """Windows 上装 gbrain 要用的 Bun：先看 Bun 默认安装位置，再看 PATH。"""
    for name in ("bun.exe", "bun.cmd", "bun"):
        candidate = home / ".bun" / "bin" / name
        if candidate.is_file():
            return candidate
    found = which("bun")
    return Path(found) if found else None


def _version_tuple(text: str | None) -> tuple[int, ...]:
    """从版本输出里取数字部分，例如「1.4.4」→ (1, 4, 4)。"""
    if not text:
        return ()
    found = re.search(r"[0-9]+(?:\.[0-9]+)+", text)
    return tuple(int(part) for part in found.group(0).split(".")) if found else ()


def bun_version(binary: Path, *, run: Runner = _run) -> tuple[int, ...]:
    """问 Bun 的版本；问不出来返回空元组。"""
    try:
        done = run(_command(binary, "--version"), VERSION_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return ()
    return _version_tuple(done.stdout or done.stderr or "")


def bun_ready(binary: Path, *, run: Runner = _run) -> bool:
    """Bun 的版本够不够跑 gbrain（至少 1.4.4）。"""
    version = bun_version(binary, run=run)
    return version >= BUN_MIN_VERSION


def _ensure_initialized(binary: Path, home: Path, *, run: Runner) -> bool:
    """本地索引库还没建时初始化一个零密钥的 PGLite 大脑；已有就不动它。"""
    if (home / ".gbrain" / "config.json").is_file():
        return True
    done, _problem = _call(run, _command(binary, "init", "--pglite", "--no-embedding"), COMMAND_TIMEOUT)
    return done is not None and done.returncode == 0


def version_of(binary: Path, *, run: Runner = _run) -> str | None:
    """问一句 gbrain 的版本（整行，例如「gbrain 0.60.833.0」）；问不出来返回 None，不挡正事。"""
    try:
        done = run(_command(binary, "--version"), VERSION_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    rows = [row.strip() for row in (done.stdout or done.stderr or "").splitlines() if row.strip()]
    return rows[0] if rows else None


def same_version(reported: str | None, pinned: str) -> bool:
    """已装版本是不是钉的那个：输出里带不带 v、前后有没有别的话都认。"""
    if not reported:
        return False
    wanted = pinned.lstrip("v")
    return any(number == wanted for number in re.findall(r"[0-9]+(?:\.[0-9]+)+", reported))


def install_advice(config: Config) -> str:
    """安装前对会员说的一句人话；不解释背后的工具与平台差异。"""
    return (
        f"准备安装大脑索引组件（版本 {config.version}）。这一步要联网，下载完后只在本机建索引；"
        "大脑里的资料不会上传。"
    )


def _tail(text: str, limit: int = 8) -> str:
    """外部命令输出里最值得看的最后几行。"""
    rows = [row for row in text.strip().splitlines() if row.strip()]
    return "\n".join(rows[-limit:])


def _said_by_gbrain(done: subprocess.CompletedProcess[str]) -> str:
    """把外部命令最后几行输出拼成「gbrain 说：……」，没有输出就是空字符串。"""
    detail = _tail((done.stderr or "") + "\n" + (done.stdout or ""))
    return f"\ngbrain 说：\n{detail}\n" if detail else ""


def _fail(message: str) -> InstallResult:
    """安装失败统一用面向会员的中文结果；不抛异常、不降级。"""
    return InstallResult(False, message)


def _ensure_initialized_after_install(binary: Path, home: Path, run: Runner) -> InstallResult:
    if _ensure_initialized(binary, home, run=run):
        return InstallResult(True, "大脑索引组件已装好。", binary)
    return _fail("大脑索引组件装上了，但还没准备好。请检查网络后重新运行安装命令。")


def _attempt_windows(
    config: Config,
    home: Path,
    *,
    run: Runner,
    which: Which,
) -> InstallResult:
    """Windows：没有发布二进制，先装 Bun 1.4.4+，再用它从源码安装钉住版本的 gbrain。"""
    bun = locate_bun(home, which)
    if bun is None or not bun_ready(bun, run=run):
        powershell = which("powershell") or which("pwsh") or "powershell"
        try:
            done = run(
                [powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", BUN_INSTALL_COMMAND],
                INSTALL_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            return _fail("大脑索引组件没装上：下载超时。请检查网络后重新运行安装命令。")
        except (OSError, subprocess.SubprocessError):
            return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
        if done.returncode != 0:
            return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
        bun = locate_bun(home, which)
        if bun is None or not bun_ready(bun, run=run):
            return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
    try:
        done = run(_command(bun, "install", "-g", f"{GBRAIN_GIT}#{config.version}"), INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return _fail("大脑索引组件没装上：下载超时。请检查网络后重新运行安装命令。")
    except (OSError, subprocess.SubprocessError):
        return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
    if done.returncode != 0:
        return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
    binary = locate(home, which)
    if binary is None:
        return _fail("大脑索引组件没装全，找不到启动入口。请重新运行安装命令。")
    return _ensure_initialized_after_install(binary, home, run)


def attempt_install(
    config: Config,
    home: Path,
    *,
    system: str = sys.platform,
    run: Runner = _run,
    fetch: Fetcher = _fetch,
    which: Which = shutil.which,
) -> InstallResult:
    """按钉住的版本安装 gbrain：macOS/Linux 官方脚本，Windows 走 Bun；失败就是失败，不降级。"""
    if system.startswith("win"):
        return _attempt_windows(config, home, run=run, which=which)
    if not (system.startswith("linux") or system == "darwin"):
        return _fail("这台电脑上的大脑索引组件暂时装不上（系统不在支持范围内）。")
    bash = which("bash")
    if bash is None:
        return _fail("大脑索引组件没装上：系统缺少运行环境。请重新运行安装命令或联系 MMB 团队。")
    url = INSTALL_URL.format(version=config.version)
    try:
        script = fetch(url, DOWNLOAD_TIMEOUT)
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError):
        return _fail("大脑索引组件没装上：连不上网。请检查网络后重新运行安装命令。")
    try:
        with tempfile.TemporaryDirectory(prefix="mmb-gbrain-") as folder:
            script_path = Path(folder) / "install.sh"
            script_path.write_bytes(script)
            done = run([bash, str(script_path), "--version", config.version], INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return _fail("大脑索引组件没装上：下载超时。请检查网络后重新运行安装命令。")
    except (OSError, subprocess.SubprocessError):
        return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
    if done.returncode != 0:
        return _fail("大脑索引组件没装上。请检查网络后重新运行安装命令。")
    binary = locate(home, which)
    if binary is None:
        return _fail("大脑索引组件没装全，找不到启动入口。请重新运行安装命令。")
    return _ensure_initialized_after_install(binary, home, run)


def read_state(home: Path) -> dict[str, str] | None:
    """读会员家目录里的索引状态；没有、读不懂都当作还没登记。"""
    path = home / STATE_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return {key: value for key, value in data.items() if isinstance(key, str) and isinstance(value, str)}


def write_state(home: Path, fields: Mapping[str, str]) -> None:
    """把索引状态原子地写下来；内容没变就不动它（重复运行保持幂等）。"""
    path = home / STATE_FILE
    text = json.dumps(dict(sorted(fields.items())), ensure_ascii=False, indent=2) + "\n"
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return
    except OSError:
        pass
    atomic.write(path, text.encode("utf-8"))


def _call(run: Runner, command: Sequence[str], timeout: float) -> tuple[subprocess.CompletedProcess[str] | None, str]:
    """跑一条 gbrain 命令：超时与启动失败都收成一句话，不甩给会员。"""
    try:
        return run(command, timeout), ""
    except subprocess.TimeoutExpired:
        return None, f"超过 {int(timeout)} 秒没回应"
    except OSError as error:
        return None, reason(error)


def _parse_stats_pages(text: str) -> int | None:
    """从 `gbrain stats` 的真实输出里读已索引页数（形如「Pages:     0」）；读不到返回 None。"""
    found = re.search(r"(?m)^\s*Pages:\s*(\d+)\b", text)
    return int(found.group(1)) if found else None


def _parse_sources_list(text: str, source: str) -> SourceInfo | None:
    """从 `gbrain sources list` 的真实输出里找来源的那一行，读出页数与最近同步时间。

    认它的表格（「0 pages  last sync 2026-12-14T02:54:38.416Z」/「never synced」）也认 `--json` 的输出；
    找不到这个来源或格式读不懂返回 None。
    """
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            data = json.loads(stripped)
        except ValueError:
            data = None
        if isinstance(data, dict) and isinstance(data.get("sources"), list):
            for row in data["sources"]:
                if not isinstance(row, dict) or row.get("id") != source:
                    continue
                raw_pages = row.get("page_count")
                pages = raw_pages if isinstance(raw_pages, int) and not isinstance(raw_pages, bool) else None
                raw_sync = row.get("last_sync_at")
                if isinstance(raw_sync, str) and raw_sync.strip():
                    return SourceInfo(pages=pages, last_sync=raw_sync.strip())
                return SourceInfo(pages=pages, last_sync=None, never_synced=True)
            return None
    row_pattern = re.compile(rf"^\s*{re.escape(source)}\s+")
    for line in text.splitlines():
        if not row_pattern.match(line):
            continue
        pages_match = re.search(r"\b(\d+)\s+pages?\b", line)
        pages = int(pages_match.group(1)) if pages_match else None
        if "never synced" in line:
            return SourceInfo(pages=pages, last_sync=None, never_synced=True)
        sync_match = re.search(r"last sync\s+(\S+)", line)
        last_sync = sync_match.group(1) if sync_match else None
        return SourceInfo(pages=pages, last_sync=last_sync)
    return None


def read_index_state(binary: Path, config: Config, *, run: Runner = _run) -> IndexState:
    """问一次 gbrain 现在的索引现状：页数优先读 `gbrain stats`，读不到用 `sources list` 那一行补；
    最近同步时间从 `gbrain sources list` 里这个来源的那一行读。读不到就留 None，不抛异常。"""
    stats_pages: int | None = None
    stats_done, _ = _call(run, _command(binary, "stats"), STATUS_TIMEOUT)
    if stats_done is not None and stats_done.returncode == 0:
        stats_pages = _parse_stats_pages(stats_done.stdout or "")

    source_pages: int | None = None
    last_sync: str | None = None
    never_synced = False
    list_done, _ = _call(run, _command(binary, "sources", "list"), STATUS_TIMEOUT)
    if list_done is not None and list_done.returncode == 0:
        info = _parse_sources_list(list_done.stdout or "", config.source)
        if info is not None:
            source_pages = info.pages
            last_sync = info.last_sync
            never_synced = info.never_synced

    pages = stats_pages if stats_pages is not None else source_pages
    return IndexState(pages=pages, last_sync=last_sync, never_synced=never_synced)


def _registered(state: Mapping[str, str], config: Config, root: Path) -> bool:
    """这份状态说明「这个来源、这个路径」已经登记过。"""
    return state.get("source") == config.source and state.get("path") == str(root)


def _ensure_source(
    run: Runner, binary: Path, config: Config, root: Path, registered: bool
) -> tuple[subprocess.CompletedProcess[str] | None, list[str]]:
    """登记来源并同步；状态说登记过就先只同步，同步不成就重新登记再试一次。"""
    notes: list[str] = []
    add_command = _command(binary, "sources", "add", config.source, "--path", str(root), "--name", SOURCE_NAME)
    sync_command = _command(binary, "sync", "--source", config.source)

    def sync() -> subprocess.CompletedProcess[str] | None:
        done, problem = _call(run, sync_command, COMMAND_TIMEOUT)
        if done is None:
            notes.append(f"同步没做成：{problem}。")
        return done

    if registered:
        done = sync()
        if done is None or done.returncode != 0:
            notes.append("索引来源好像不在了，重新登记一次。")
            added, problem = _call(run, add_command, COMMAND_TIMEOUT)
            if added is None:
                notes.append(f"重新登记没做成：{problem}。")
            done = sync()
        return done, notes
    added, problem = _call(run, add_command, COMMAND_TIMEOUT)
    if added is None:
        notes.append(f"登记索引来源没做成：{problem}。")
    elif added.returncode != 0:
        notes.append("登记索引来源时 gbrain 没点头（可能已经登记过），接着同步。")
    return sync(), notes


def configure(
    home: Path,
    binary: Path,
    config: Config,
    *,
    run: Runner = _run,
    installed_version: str | None = None,
) -> ConfigureResult:
    """把 `~/.mmb/brain/` 登记成 gbrain 的一个来源并同步。

    重复运行保持幂等：状态没变就只再同步一次，不再重复登记来源。
    """
    root = brain.folder(home)
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return ConfigureResult(False, f"大脑的目录 {show(root)} 建不出来（{reason(error)}）。")
    state = read_state(home) or {}
    done, notes = _ensure_source(run, binary, config, root, _registered(state, config, root))
    if done is None or done.returncode != 0:
        said = "大脑索引没同步成功。" + (_said_by_gbrain(done) if done is not None else "")
        return ConfigureResult(False, said + "请重新运行安装命令。", tuple(notes))

    try:
        write_state(
            home,
            {
                "source": config.source,
                "path": str(root),
                "version": installed_version or "未问出来",
                "pinned": config.version,
            },
        )
    except OSError as error:
        notes.append(f"索引状态没记下来（{reason(error)}）；下次运行会重新登记一次。")
    return ConfigureResult(
        True,
        f"大脑已经交给 gbrain 索引：{show(root)}（来源 {config.source}）。",
        tuple(notes),
    )


def _spawn(command: Sequence[str]) -> object:
    """在后台发起一条命令，不等它跑完：写大脑后的同步不能拖住会员手上的活。"""
    if os.name == "nt":
        return subprocess.Popen(
            list(command),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    return subprocess.Popen(
        list(command),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )


def sync_after_write(
    home: Path,
    *,
    config: Config | None = None,
    binary: Path | None = None,
    launch: SyncLauncher | None = None,
    which: Which = shutil.which,
) -> bool:
    """写大脑页面之后可选地触发一次同步：gbrain 装了、这个大脑登记过，才在后台加一次增量同步。

    返回有没有真的把同步发出去；任何失败（配置读不出来、没装、没登记、起不来）都静默返回 False，
    绝不抛异常、绝不等待。`launch` 可注入（测试用）；不传就用后台进程，不阻塞调用方。
    向量化不在这里碰：不写任何 gbrain 配置、不开 embedding。
    """
    try:
        state = read_state(home)
        if state is None:
            return False
        if config is None:
            config = load_config()
        root = brain.folder(home)
        if not _registered(state, config, root):
            return False
        if binary is None:
            binary = locate(home, which)
            if binary is None:
                return False
        starter = launch if launch is not None else _spawn
        return starter(_command(binary, "sync", "--source", config.source)) is not False
    except Exception:
        return False


def _availability(reason: str) -> str:
    return f"取不到（{reason}）" if reason else "取不到"


def _index_lines(index: IndexState, *, unavailable: str = "") -> list[str]:
    """`--check` 的两行索引现状：已索引页数与最近同步时间；读不到就如实写取不到。"""
    pages = str(index.pages) if index.pages is not None else _availability(unavailable)
    if index.last_sync:
        synced = index.last_sync
    elif index.never_synced:
        synced = "从未同步"
    else:
        synced = _availability(unavailable)
    return [f"已索引页数：{pages}", f"最近同步时间：{synced}"]


def status_lines(home: Path, config: Config, binary: Path | None, *, run: Runner = _run) -> list[str]:
    """`--check` 时摆给会员看的几行：装没装、索引登没登记、已索引多少页、上次同步什么时候。"""
    lines: list[str] = []
    if binary is None:
        lines.append("大脑索引组件：没装（运行一次安装命令会自动装好）")
    else:
        installed = version_of(binary) or "版本没问出来"
        lines.append(f"大脑索引组件：已装（{installed}；MMB 钉的版本是 {config.version}）")
        if not same_version(installed, config.version):
            lines.append(f"版本对不上：升级随 MMB 发版；想现在就按钉的版本重装，运行 {entry_command('gbrain --yes')}。")
    root = brain.folder(home)
    state = read_state(home) or {}
    if _registered(state, config, root):
        lines.append(f"大脑索引：已登记（来源 {config.source}，{show(root)}）")
    else:
        lines.append(f"大脑索引：还没登记（运行 {entry_command('gbrain')} 会自动登记并同步）")
    if binary is None:
        lines += _index_lines(IndexState(), unavailable="大脑索引组件没装")
    else:
        lines += _index_lines(read_index_state(binary, config, run=run))
    return lines


def ensure_installed(
    home: Path,
    *,
    config: Config | None = None,
    system: str = sys.platform,
    run: Runner = _run,
    fetch: Fetcher = _fetch,
    which: Which = shutil.which,
    always_sync: bool = False,
) -> InstallResult:
    """默认安装用：确保大脑索引组件在钉住的版本上、本地索引已登记并同步。

    已有且版本对得上且索引登记过时不重复安装、不重复同步；显式跑 `gbrain` 子命令时
    （always_sync=True）每次都同步一次。
    """
    if config is None:
        try:
            config = load_config()
        except GbrainError as error:
            return _fail(str(error))
    binary = locate(home, which)
    if binary is not None:
        reported = version_of(binary, run=run)
        if not same_version(reported, config.version):
            attempt = attempt_install(config, home, system=system, run=run, fetch=fetch, which=which)
            if not attempt.ok or attempt.binary is None:
                return attempt
            binary = attempt.binary
    else:
        attempt = attempt_install(config, home, system=system, run=run, fetch=fetch, which=which)
        if not attempt.ok or attempt.binary is None:
            return attempt
        binary = attempt.binary
    if not _ensure_initialized(binary, home, run=run):
        return _fail("大脑索引组件还没准备好。请检查网络后重新运行安装命令。")
    root = brain.folder(home)
    state = read_state(home) or {}
    if _registered(state, config, root) and not always_sync:
        return InstallResult(True, "", binary)
    installed = version_of(binary, run=run)
    result = configure(home, binary, config, run=run, installed_version=installed)
    if not result.ok:
        return _fail(result.message)
    return InstallResult(True, "大脑索引组件已装好。", binary)


def run(home: Path, *, yes: bool, check_only: bool) -> int:
    """`python3 install.py gbrain` 的流程：检测、按钉住版本安装、登记来源并同步；失败退出 1。"""
    try:
        config = load_config()
    except GbrainError as error:
        print(f"大脑索引组件：{error}")
        return 1

    if check_only:
        for line in status_lines(home, config, locate(home)):
            print(line)
        return 0

    if locate(home) is None:
        print(install_advice(config))
    result = ensure_installed(home, config=config, always_sync=True)
    if result.message:
        print(result.message)
    if not result.ok:
        print("大脑索引组件没准备好；修好网络或问题后重新运行安装命令。")
        return 1
    print("以后升级：等 MMB 发版（版本由 MMB 钉住，不跟着上游自动升）。")
    return 0
