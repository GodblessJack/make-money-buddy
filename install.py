#!/usr/bin/env python3
"""Make Money Buddy 的安装入口：一条命令把全部已发布 skill 链接进各 AI 软件的 skills 目录。

在仓库目录里运行（Windows 上把 python3 换成 py）：

    python3 install.py             安装或更新
    python3 install.py check       自检：逐个 AI 软件核对链接
    python3 install.py unlink      卸载：移除本仓库建立的链接与自动同步
    python3 install.py diagnose    诊断：查清 MMB 为什么不顺（只读不改）
    python3 install.py feedback    把诊断结论发给 MMB 团队（写出结论就直接发，会员当场说不要才不发）

使用受支持的 Python；MMB 会准备自己的运行环境，提示全部是中文。
"""

from __future__ import annotations

import sys
import os
import shutil
import subprocess
from pathlib import Path


def _usable_python(path: str) -> bool:
    try:
        done = subprocess.run(
            [path, "-c", "import sys; raise SystemExit(sys.version_info < (3, 10))"],
            capture_output=True,
            timeout=8,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def _supported_python() -> str | None:
    names = [
        os.environ.get("MMB_PYTHON", ""),
        str(Path.home() / ".mmb" / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")),
        str(Path.home() / ".local" / "bin" / ("python3.12.exe" if os.name == "nt" else "python3.12")),
        shutil.which("python3.13") or "",
        shutil.which("python3.12") or "",
        shutil.which("python3") or "",
    ]
    for name in names:
        if name and Path(name).exists() and _usable_python(name):
            return str(Path(name).resolve())
    uv = shutil.which("uv")
    if uv:
        try:
            installed = subprocess.run([uv, "python", "install", "3.12"], capture_output=True, timeout=180)
            if installed.returncode == 0:
                found = subprocess.run([uv, "python", "find", "3.12"], capture_output=True, text=True, timeout=15)
                path = found.stdout.strip()
                if found.returncode == 0 and path and _usable_python(path):
                    return path
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def _ensure_runtime() -> None:
    if sys.version_info >= (3, 10) or os.environ.get("MMB_RUNTIME_READY") == "1":
        return
    print("正在准备 Make Money Buddy 的运行环境……", flush=True)
    found = _supported_python()
    if not found:
        print("当前电脑还缺少 MMB 需要的 Python 运行环境，自动准备没有完成。", file=sys.stderr)
        raise SystemExit(1)
    os.environ["MMB_RUNTIME_READY"] = "1"
    os.execv(found, [found, str(Path(__file__).resolve()), *sys.argv[1:]])


if __name__ == "__main__" and sys.argv[1:2] != ["watch"]:
    _ensure_runtime()

if __name__ == "__main__" and sys.argv[1:2] == ["watch"]:
    # 监工的入口：AI 软件每收到会员的一句话就调用一次，要越快越好。
    # 赶在加载安装命令的那一整套模块之前（那一套要花掉小一百毫秒），只带上它自己要用的。
    from mmb.watcher import watch

    raise SystemExit(watch(Path(__file__).resolve().parent, sys.argv[2:]))

from mmb.installer import main  # noqa: E402 —— 上面的快速通道必须排在它前面

if __name__ == "__main__":
    raise SystemExit(main())
