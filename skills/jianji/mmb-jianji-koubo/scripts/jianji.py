#!/usr/bin/env python3
"""剪口播的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，然后开始剪。

会员在 AI 软件里用「剪口播」（/mmb-jianji-koubo）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/jianji.py 的剪口播跑起来。剪辑本身不联网、不上传
（转写模型第一次下载除外——那要先问会员）。
"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    采访、问问、诊断与逐字稿的启动脚本里各有一段同样的：每个脚本各自独立，不靠同目录的别的文件。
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
        print("MMB 剪口播：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import jianji  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    # 启动脚本在 skill 目录的 scripts/ 下：上一级就是 skill 目录（references 放在那里）。
    return jianji.run(repo, script.parent.parent, Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
