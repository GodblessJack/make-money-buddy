#!/usr/bin/env python3
"""对标账号分析的启动脚本：找回归属仓库并运行账号诊断模型校验、报告和账号保存。"""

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
        print("MMB 对标账号分析：找不到安装目录。请确认 Make Money Buddy 仓库完整。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb import duibiao  # noqa: E402

    return duibiao.run(repo, script.parent.parent, Path.home(), sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
