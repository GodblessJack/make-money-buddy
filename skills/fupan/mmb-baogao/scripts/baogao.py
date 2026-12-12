#!/usr/bin/env python3
"""报告的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，然后把主稿渲染成报告页。

别的 skill（复盘、拆解……）写好 Markdown 主稿后，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/baogao.py 的渲染跑起来。渲染只用主稿本身：不联网、不上传。
"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    采访、问问、逐字稿与诊断的启动脚本里各有一段同样的：每个脚本各自独立，不靠同目录的别的文件。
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
    script = Path(__file__).resolve()
    repo = find_repo(script)
    if repo is None:
        print("MMB 报告：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import baogao  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    return baogao.run(repo, Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
