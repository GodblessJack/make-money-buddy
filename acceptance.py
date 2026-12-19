#!/usr/bin/env python3
"""验收闸门入口：检查验收标准清单与票据有没有守住完成标准。给维护者和 CI 用，会员不用运行。

    python3 acceptance.py            检查本仓库
    python3 acceptance.py 某个目录    检查指定的仓库
"""

from mmb.acceptance import main

if __name__ == "__main__":
    raise SystemExit(main())
