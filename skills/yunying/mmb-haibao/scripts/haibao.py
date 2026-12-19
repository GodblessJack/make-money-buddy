#!/usr/bin/env python3
"""海报的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，然后开始做海报。

会员在 AI 软件里用「海报」（/mmb-haibao）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/haibao.py 的海报引擎跑起来。做海报本身只在本机排版与出图。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    每个 skill 的启动脚本里各有一段同样的：每个脚本各自独立，不靠同目录的别的文件。
    """
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def notice(repo: Path) -> str:
    """顺手看一眼有没有新版本：跟「新开对话」那次是同一个检查（一天最多一次，连不上就静默）。

    没装监工的 AI 软件里，更新提醒靠的就是这一步。它出任何事都不该挡住做海报。
    """
    try:
        done = subprocess.run(
            [sys.executable, str(repo / "install.py"), "watch", "--event", "start"],
            cwd=repo,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    script = Path(__file__).resolve()
    repo = find_repo(script)
    if repo is None:
        print("MMB 海报：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    said = notice(repo)
    if said:
        print(said)
        print()
    sys.path.insert(0, str(repo))
    from mmb import haibao  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    # 启动脚本在 skill 目录的 scripts/ 下：上一级就是 skill 目录（规范与文案的参考资料放在那里）。
    return haibao.run(script.parent.parent, Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
