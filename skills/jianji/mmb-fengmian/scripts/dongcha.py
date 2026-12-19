#!/usr/bin/env python3
"""把对话里出现的封面要求、偏好、禁忌或判断记成大脑候选。"""

from __future__ import annotations

import sys
from pathlib import Path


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
        print("MMB 我的洞察：找不到安装命令。请在 Make Money Buddy 仓库里更新后再试。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import dongcha

    return dongcha.main()


if __name__ == "__main__":
    raise SystemExit(main())
