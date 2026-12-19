#!/usr/bin/env python3
"""下载的启动脚本：穿过链接找回这份 Make Money Buddy，看一眼有没有新版本，然后开始做下载。

会员在 AI 软件里用「下载」（/mmb-xiazai）时，agent 运行的是本文件。本文件只做三件事：
找回仓库、顺手查一次更新、把仓库里 mmb/xiazai.py 的下载引擎跑起来。
抖音默认走免登录 SSR 分享页无水印直下（失败自动退回访客浏览器直抓与 yt-dlp）；
小红书免登录纯 Python 直跑；视频号走专用浏览器窗口；download.json 保持干净整洁。
"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    """从 script 的真实位置往上找：哪一层同时有安装命令和 mmb 目录，哪一层就是这份 Make Money Buddy。

    采访、问问、诊断、逐字稿、封面、发布文案与提词器的启动脚本里各有一段同样的：每个脚本各自独立，不靠同目录的别的文件。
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
        print("MMB 下载：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在它的目录里运行 git pull。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import startup  # noqa: E402 —— 要先找回这份 MMB，它才在路径上
    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import xiazai  # noqa: E402 —— 要先找回这份 MMB，它才在路径上

    return xiazai.run(repo, script.parent.parent, Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
