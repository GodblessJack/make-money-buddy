#!/usr/bin/env python3
"""我的洞察的启动脚本：穿过链接找回这份 Make Money Buddy，把对话里的要求、判断或长期规则记进大脑。

会员在任何一个 skill 里说出要求、判断、习惯、偏好、禁忌，或者说「记住……」时，agent 运行本文件：
它只做三件事——找回仓库、把仓库里 mmb/dongcha.py 跑起来、如实打印结果。内容只写进本机大脑。
"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    每个 skill 的脚本各自独立，不靠同目录的别的文件。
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
        print("MMB 我的洞察：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import dongcha  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    return dongcha.main()


if __name__ == "__main__":
    raise SystemExit(main())
