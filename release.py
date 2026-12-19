#!/usr/bin/env python3
"""Make Money Buddy 的发版入口：把后台仓库里的发布包同步到公开仓库。给维护者用，会员不用运行。

在后台仓库的根目录里运行：

    python3 release.py --dry-run    先看看会带出去哪些文件
    python3 release.py              发版：列出来、问一句、假装会员装一遍，走通了才推上去

公开仓库的地址写在 mmb/release.json 的 repo 里。逻辑都在 mmb/release.py 里。
"""

from mmb.release import main

if __name__ == "__main__":
    raise SystemExit(main())
