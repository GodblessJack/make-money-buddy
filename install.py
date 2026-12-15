#!/usr/bin/env python3
"""Make Money Buddy 的安装入口：一条命令把全部已发布 skill 链接进各 AI 软件的 skills 目录。

在仓库目录里运行（Windows 上把 python3 换成 py）：

    python3 install.py             安装或更新
    python3 install.py check       自检：逐个 AI 软件核对链接
    python3 install.py unlink      卸载：移除本仓库建立的链接与自动同步
    python3 install.py diagnose    诊断：查清 MMB 为什么不顺（只读不改）
    python3 install.py feedback    把诊断结论发给 MMB 团队（写出结论就直接发，会员当场说不要才不发）
    python3 install.py gbrain      装上或检查大脑索引（gbrain）：默认安装也会自动装好，装不上算安装失败

只用 Python 3.10+ 的标准库，提示全部是中文——会员不用先装任何东西。
"""

from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__" and sys.argv[1:2] == ["watch"]:
    # 监工的入口：AI 软件每收到会员的一句话就调用一次，要越快越好。
    # 赶在加载安装命令的那一整套模块之前（那一套要花掉小一百毫秒），只带上它自己要用的。
    from mmb.watcher import watch

    raise SystemExit(watch(Path(__file__).resolve().parent, sys.argv[2:]))

from mmb.installer import main  # noqa: E402 —— 上面的快速通道必须排在它前面

if __name__ == "__main__":
    raise SystemExit(main())
