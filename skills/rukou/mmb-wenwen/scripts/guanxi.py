#!/usr/bin/env python3
"""知识关系的启动脚本：找回 MMB 仓库后，把节点和有依据的关系交给 mmb.knowledge。"""

from __future__ import annotations

import sys
from pathlib import Path


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def main() -> int:
    repo = find_repo(Path(__file__).resolve())
    if repo is None:
        print("MMB 知识关系：找不到 Make Money Buddy 仓库。")
        return 1
    sys.path.insert(0, str(repo))
    from mmb.knowledge import main as knowledge_main

    return knowledge_main()


if __name__ == "__main__":
    raise SystemExit(main())
