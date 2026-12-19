#!/usr/bin/env python3
"""诊断的启动脚本：穿过链接找回这份 Make Money Buddy 的安装命令，把本机记录收集给诊断的 agent 看。

会员在 AI 软件里用「诊断」时，agent 运行的是本文件。诊断本身只读、不改会员的任何东西；
脚本开头顺手看一眼有没有新版本。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    回传的启动脚本（feedback.py）里有一段同样的：两个脚本各自独立，不靠同目录的别的文件。
    """
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    repo = find_repo(Path(__file__))
    if repo is None:
        print("MMB 诊断：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    return subprocess.run([sys.executable, str(repo / "install.py"), "diagnose", *sys.argv[1:]], cwd=repo).returncode


if __name__ == "__main__":
    raise SystemExit(main())
