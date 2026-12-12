#!/usr/bin/env python3
"""提示词的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，再开始检索。

会员在 AI 软件里用「提示词」（/mmb-tishici）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/tishici.py 的提示词引擎跑起来。检索与组装本身都是
确定性的，模板与索引都在这个 skill 的 references/ 里，不联网、不上传。
"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。"""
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
        print("MMB 提示词：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import tishici  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    return tishici.run(repo, script.parent.parent, sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
