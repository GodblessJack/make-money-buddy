"""Make Money Buddy 的安装命令与校验命令共用的逻辑。会员只运行仓库根目录的 install.py。"""

from __future__ import annotations

from pathlib import Path

# 这一份 clone 的仓库根目录：链接永远指向这里，会员 git pull 之后内容自动是新的。
REPO = Path(__file__).resolve().parent.parent
