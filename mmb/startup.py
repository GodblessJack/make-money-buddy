"""各 skill 启动脚本共用的第一步：跑一次「install.py watch --event start」，把更新提醒原样取回来。

AGENTS.md 的约定：skill 开始干活前先运行一次监工的 start 事件；有输出就原样打印，没装监工的
AI 软件里更新提醒靠的就是这一步。二十来个启动脚本都走这里，不再各抄一份。

编码是这里最要紧的事：Windows 上子进程的 stdout 默认按本地代码页（cp1252 / cp936）编码，
直接 print 中文会 UnicodeEncodeError，提醒就整句丢了。所以给子进程钉上 UTF-8（PYTHONUTF8 /
PYTHONIOENCODING），父进程也按 UTF-8 收——两边约定一致，中文才不会在路上坏掉。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

# 子进程的编码约定：UTF-8 模式 + 标准输入输出都用 UTF-8。
WATCH_ENV = {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}


def watch_env() -> dict[str, str]:
    """跑 install.py watch 时给子进程的环境：在会员现有环境上钉死 UTF-8。"""
    return {**os.environ, **WATCH_ENV}


def notice(repo: Path) -> str:
    """顺手看一眼有没有新版本：跟「新开对话」那次是同一个检查（一天最多一次，连不上就静默）。

    它出任何事都不该挡住 skill：跑不起来、退出码不是 0，都当没有提醒。
    """
    try:
        done = subprocess.run(
            [sys.executable, str(repo / "install.py"), "watch", "--event", "start"],
            cwd=repo,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=watch_env(),
            check=False,
        )
    except OSError:
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""
