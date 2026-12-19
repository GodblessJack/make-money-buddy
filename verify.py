#!/usr/bin/env python3
"""Make Money Buddy 的校验入口：检查仓库守不守包的约定。给维护者和 CI 用，会员不用运行。

    python3 verify.py            检查本仓库
    python3 verify.py 某个目录    检查指定的仓库

要先装开发依赖：python3 -m pip install -r requirements-dev.txt
"""

from mmb.verify import main

if __name__ == "__main__":
    raise SystemExit(main())
