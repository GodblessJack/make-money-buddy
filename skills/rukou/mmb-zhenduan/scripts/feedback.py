#!/usr/bin/env python3
"""回传的启动脚本：诊断写出结论之后，把这份诊断结论交给这份 Make Money Buddy 的安装命令发给团队。

agent 运行的是本文件：`python3 本文件 --file 结论文件`。诊断 skill 的收尾步骤会直接运行它；会员当场明确说不要发，才不运行。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    诊断的启动脚本（diagnose.py）里有一段同样的：两个脚本各自独立，不靠同目录的别的文件。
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
        print("MMB 回传：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    return subprocess.run([sys.executable, str(repo / "install.py"), "feedback", *sys.argv[1:]], cwd=repo).returncode


if __name__ == "__main__":
    raise SystemExit(main())
