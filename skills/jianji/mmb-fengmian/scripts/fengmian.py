#!/usr/bin/env python3
"""统一封面入口：复用 MMB 的原视频抽帧、蒙版、排版与自查引擎。"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PLATFORM = "fengmian"


def find_repo(script: Path) -> Path | None:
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
        print("MMB 封面：找不到安装目录。请在 Make Money Buddy 仓库里更新后再试。")
        return 1
    if sys.version_info < (3, 10):
        candidates = (
            Path.home() / ".mmb" / "venv" / "bin" / "python",
            Path.home() / ".mmb" / "venv" / "Scripts" / "python.exe",
        )
        for python in candidates:
            if python.is_file() and Path(python).resolve() != Path(sys.executable).resolve():
                os.execv(str(python), [str(python), str(script), *sys.argv[1:]])
    sys.path.insert(0, str(repo))
    from mmb import startup

    said = startup.notice(repo)
    if said:
        print(said)
        print()
    from mmb import fengmian

    return fengmian.run(script.parent.parent, Path.home(), PLATFORM, sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
