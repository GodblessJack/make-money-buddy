"""大脑的可选索引层：gbrain 的检测、钉版本安装、source 的登记与同步、降级。

gbrain（garrytan/gbrain，MIT）只做索引与检索；大脑的本体仍是 `~/.mmb/brain/` 里的 Markdown。
skill 只读写 Markdown，绝不调用 gbrain 的内部 API——gbrain 升级只影响这一层（ADR-0004）。

三条纪律：

- **钉版本**：版本号写在 `mmb/gbrain.json`，升级 gbrain 是 MMB 的一次显式发版动作，不跟着上游自动升。
- **直接安装并登记**：没装时按钉住的版本直接安装，装好后登记并同步大脑目录；尊重 gbrain 自身的配置。
- **失败降级**：没网、装不上、超时、同步失败都用中文说清，继续纯文件模式，不卡死、不甩 traceback。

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
    """这台机器上的 gbrain：先看 PATH，再看官方安装脚本默认放的 ~/.local/bin。"""
    found = which("gbrain")
    if found:
        return Path(found)
    candidate = home / ".local" / "bin" / "gbrain"
    return candidate if candidate.is_file() else None


def version_of(binary: Path, *, run: Runner = _run) -> str | None:
    """问一句 gbrain 的版本（整行，例如「gbrain 0.60.833.0」）；问不出来返回 None，不挡正事。"""
    try:
        done = run([str(binary), "--version"], VERSION_TIMEOUT)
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
    """没装 gbrain 时，先跟会员说清楚的几件事：是什么、多大、要联网、失败了会怎样。"""
    return (
        "gbrain 是一个外部开源工具（MIT）：让大脑能按关键词和关联关系检索，还能看到页面之间的引用图。\n"
        "不装也完全能用：MMB 照常读写 Markdown 大脑，只是没有检索和关联图。\n"
        f"  体积：安装脚本从 GitHub 下载发布程序（几十 MB 量级），再在 ~/.gbrain 建一个本地索引库。\n"
        "  联网：安装这一步要联网，只连 GitHub；大脑里的资料不上传，索引只在本机。\n"
        f"  版本：MMB 锁定 {config.version}，升级 gbrain 要等 MMB 发版，不跟着上游自动升。\n"
        "  失败：没网、装不上、超时都不要紧——MMB 自动降级为纯文件模式，所有 skill 照常可用。"
    )


def _tail(text: str, limit: int = 8) -> str:
    """外部命令输出里最值得看的最后几行。"""
    rows = [row for row in text.strip().splitlines() if row.strip()]
    return "\n".join(rows[-limit:])


def _said_by_gbrain(done: subprocess.CompletedProcess[str]) -> str:
    """把外部命令最后几行输出拼成「gbrain 说：……」，没有输出就是空字符串。"""
    detail = _tail((done.stderr or "") + "\n" + (done.stdout or ""))
    return f"\ngbrain 说：\n{detail}\n" if detail else ""


def attempt_install(
    config: Config,
    home: Path,
    *,
    system: str = sys.platform,
    run: Runner = _run,
    fetch: Fetcher = _fetch,
    which: Which = shutil.which,
) -> InstallResult:
    """按钉住的版本尝试安装 gbrain。任何失败都变成一句中文与降级说明，绝不抛出。"""
    if not (system.startswith("linux") or system == "darwin"):
        return InstallResult(
            False,
            "gbrain 目前只支持 macOS 与 Linux；Windows 上先用纯文件模式，大脑照常读写 Markdown。"
            "想用索引层，需要在 macOS 或 Linux 上运行。",
        )
    bash = which("bash")
    if bash is None:
        return InstallResult(
            False,
            "这台机器上没有 bash，跑不了 gbrain 的官方安装脚本；先用纯文件模式，大脑照常读写 Markdown。"
            "装好 bash 之后再运行 python3 install.py gbrain。",
        )
    url = INSTALL_URL.format(version=config.version)
    try:
        script = fetch(url, DOWNLOAD_TIMEOUT)
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError) as error:
        return InstallResult(
            False,
            f"没连上 GitHub，下载不到 gbrain 的安装脚本（{error}）。先用纯文件模式，大脑照常读写 Markdown；"
            "检查网络之后再运行 python3 install.py gbrain。",
        )
    try:
        with tempfile.TemporaryDirectory(prefix="mmb-gbrain-") as folder:
            script_path = Path(folder) / "install.sh"
            script_path.write_bytes(script)
            done = run([bash, str(script_path), "--version", config.version], INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired:
        return InstallResult(
            False,
            f"安装 gbrain 超时：超过 {int(INSTALL_TIMEOUT)} 秒还没完成，先不装了；继续用纯文件模式，大脑照常读写 Markdown。"
            "网络好一点时再运行一次 python3 install.py gbrain。",
        )
    except OSError as error:
        return InstallResult(
            False,
            f"安装脚本没跑起来（{reason(error)}）。先用纯文件模式，大脑照常读写 Markdown；"
            "处理之后重新运行 python3 install.py gbrain。",
        )
    if done.returncode != 0:
        said = f"安装 gbrain 没成功（安装脚本退出码 {done.returncode}）。" + _said_by_gbrain(done)
        return InstallResult(False, said + "先用纯文件模式，大脑照常读写 Markdown；稍后再运行 python3 install.py gbrain。")
    binary = locate(home, which)
    if binary is None:
        return InstallResult(
            False,
            "安装脚本跑完了，但找不到 gbrain 命令（它可能装在 ~/.local/bin，而那里不在 PATH 里）。"
            "先用纯文件模式；把 ~/.local/bin 加进 PATH 后重新运行 python3 install.py gbrain。",
        )
    return InstallResult(True, f"gbrain {config.version} 装好了：{show(binary)}。", binary)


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
    stats_done, _ = _call(run, [str(binary), "stats"], STATUS_TIMEOUT)
    if stats_done is not None and stats_done.returncode == 0:
        stats_pages = _parse_stats_pages(stats_done.stdout or "")

    source_pages: int | None = None
    last_sync: str | None = None
    never_synced = False
    list_done, _ = _call(run, [str(binary), "sources", "list"], STATUS_TIMEOUT)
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
    add_command = [str(binary), "sources", "add", config.source, "--path", str(root), "--name", SOURCE_NAME]
    sync_command = [str(binary), "sync", "--source", config.source]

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
        return ConfigureResult(
            False, f"大脑的目录 {show(root)} 建不出来（{reason(error)}），索引层先不用；纯文件模式照常。"
        )
    state = read_state(home) or {}
    done, notes = _ensure_source(run, binary, config, root, _registered(state, config, root))
    if done is None or done.returncode != 0:
        said = "大脑索引没同步成功。" + (_said_by_gbrain(done) if done is not None else "")
        return ConfigureResult(
            False,
            said + "先用纯文件模式，大脑照常读写 Markdown；确认 gbrain 装好了，再运行 python3 install.py gbrain。",
            tuple(notes),
        )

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
        return starter([str(binary), "sync", "--source", config.source]) is not False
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
        lines.append("gbrain：没装（大脑照常读写 Markdown，只是没有检索与关联图；继续用纯文件模式）")
    else:
        installed = version_of(binary) or "版本没问出来"
        lines.append(f"gbrain：已装（{show(binary)}，{installed}；MMB 钉的版本是 {config.version}）")
        if not same_version(installed, config.version):
            lines.append(f"版本对不上：升级 gbrain 随 MMB 发版；想现在就按钉的版本重装，运行 {entry_command('gbrain --yes')}。")
    root = brain.folder(home)
    state = read_state(home) or {}
    if _registered(state, config, root):
        lines.append(f"大脑索引：已登记（来源 {config.source}，{show(root)}）")
    else:
        lines.append(f"大脑索引：还没登记（运行 {entry_command('gbrain')} 登记并同步）")
    if binary is None:
        lines += _index_lines(IndexState(), unavailable="gbrain 没装")
    else:
        lines += _index_lines(read_index_state(binary, config, run=run))
    return lines


def run(home: Path, *, yes: bool, check_only: bool) -> int:
    """`python3 install.py gbrain` 的流程：检测、按钉住版本安装、登记来源并同步；失败一律降级并退出 0。"""
    try:
        config = load_config()
    except GbrainError as error:
        print(f"gbrain：{error}")
        print("这次先不碰索引层；纯文件模式照常可用，所有 skill 不受影响。")
        return 0

    binary = locate(home)
    if check_only:
        for line in status_lines(home, config, binary):
            print(line)
        return 0

    installed: str | None = None
    if binary is not None:
        installed = version_of(binary)
        print(f"gbrain 已经装在这台机器上了：{show(binary)}（{installed or '版本没问出来'}）。")
        if not same_version(installed, config.version):
            print(
                f"提醒：这台机器上的 gbrain 跟 MMB 钉的 {config.version} 对不上。升级 gbrain 随 MMB 发版；"
                f"想现在就按钉的版本重装，运行 {entry_command('gbrain --yes')}。"
            )
            if yes:
                print(f"按钉的版本 {config.version} 重装 gbrain（要联网，失败会自动降级）……")
                attempt = attempt_install(config, home)
                print(attempt.message)
                if attempt.ok and attempt.binary is not None:
                    binary = attempt.binary
                    installed = version_of(binary)
                else:
                    print("重装没做成，继续用现在这版 gbrain 登记索引。")
    else:
        print(install_advice(config))
        print(
            f"开始安装 gbrain {config.version}（要联网，装不上或超时都会自动降级，最多等 "
            f"{int(INSTALL_TIMEOUT)} 秒）……"
        )
        attempt = attempt_install(config, home)
        print(attempt.message)
        if not attempt.ok or attempt.binary is None:
            print("这次没装上，不要紧：MMB 继续用纯文件模式，所有 skill 照常可用。")
            return 0
        binary = attempt.binary
        installed = version_of(binary)

    result = configure(home, binary, config, installed_version=installed)
    print(result.message)
    for note in result.notes:
        print(note)
    if not result.ok:
        print("大脑继续用纯文件模式，所有 skill 照常可用。")
    else:
        print("以后升级 gbrain：等 MMB 发版（版本由 MMB 钉住，不跟着上游自动升）。")
    return 0
