#!/usr/bin/env python3
"""小红书封面的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，然后开始做封面。

会员在 AI 软件里用「小红书封面」（/mmb-fengmian-xiaohongshu）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/fengmian.py 的封面引擎按小红书的规范跑起来。
做封面本身不联网、不上传。

三个封面 skill（抖音、小红书、视频号）的启动脚本各是各的：每个脚本各自独立，不靠同目录的别的文件；
它们跑的是同一个引擎，差别只在 PLATFORM 这一个词（平台的规范与风格是引擎里的数据）。
"""

from __future__ import annotations

import sys
from pathlib import Path

PLATFORM = "xiaohongshu"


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
        print("MMB 小红书封面：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import fengmian  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    # 启动脚本在 skill 目录的 scripts/ 下：上一级就是 skill 目录（规范与风格的参考资料放在那里）。
    return fengmian.run(script.parent.parent, Path.home(), PLATFORM, sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
