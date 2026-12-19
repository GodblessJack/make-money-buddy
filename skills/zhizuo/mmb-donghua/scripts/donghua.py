#!/usr/bin/env python3
"""动画门面（mmb-donghua）的启动脚本：查更新、读大脑、列出当前已就绪的动画版本。

只读大脑与仓库目录，不持模板、不建选单页、不渲染。会员在 AI 软件里说「帮我做个动画」时，
agent 先跑本脚本拿到账号档案、近期工作日志与可用动画版本，再决定交给哪个独立版本。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

EDITIONS = (
    ("mmb-donghua-hyperframes", "HyperFrames 版", "宣传片、片头、动效文字、数据图表、加字幕、一般动画"),
    ("mmb-donghua-cangshu", "苍述版", "3:4 真人实拍穿插动效贴片与信息图（抖音/小红书竖版）"),
    ("mmb-donghua-openfilm", "OpenFilm 版", "整套分镜、配音与字幕的完整长片流水线"),
)


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def inspect(repo: Path, home: Path, project: str = "") -> dict[str, Any]:
    sys.path.insert(0, str(repo))
    from mmb import brain, xiangmu

    broot = brain.folder(home)
    init = brain.initialized(home)
    account_path = broot / brain.ACCOUNT_PAGE
    user_path = broot / "USER.md"

    account = brain.current_truth(account_path, 600) if account_path.is_file() else ""
    profile = brain.current_truth(user_path, 400) if user_path.is_file() else ""
    recent_logs = brain.recent_log_entries(home, limit=5)

    scripts_dir = broot / "zhuizigao"
    recent_scripts: list[str] = []
    if scripts_dir.is_dir():
        for p in sorted(scripts_dir.glob("*.md"), reverse=True)[:5]:
            recent_scripts.append(p.name)

    editions = []
    for skill_name, label, fit in EDITIONS:
        skill_md = repo / "skills" / "zhizuo" / skill_name / "SKILL.md"
        editions.append(
            {
                "skill": skill_name,
                "label": label,
                "available": skill_md.is_file(),
                "fit": fit,
            }
        )

    projects = [one.as_dict() for one in xiangmu.find(home)]
    claimed: object = None
    if project.strip():
        try:
            found = xiangmu.claim(home, project=project, create=False)
            claimed = found.as_dict() if found is not None else None
        except xiangmu.XiangmuError as error:
            claimed = {"错误": str(error)}

    return {
        "brain_initialized": init,
        "account": account,
        "profile": profile,
        "recent_scripts": recent_scripts,
        "recent_logs": recent_logs,
        "editions": editions,
        "projects": projects,
        "claimed_project": claimed,
    }


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画门面启动：查更新、读大脑与可用版本")
    ap.add_argument("--home", help="家目录（默认当前用户家目录，测试用）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--project", "--项目", dest="project", default="", help="会员点名要接着做的项目（编号或标题）")
    ap.add_argument("--no-watch", action="store_true", help="跳过更新提醒（测试用）")
    args = ap.parse_args(argv)

    script = Path(__file__).resolve()
    repo = find_repo(script)
    if repo is None:
        print("MMB 动画：找不到安装命令。这份 Make Money Buddy 可能不完整，试试在仓库目录运行 git pull。")
        return 1

    sys.path.insert(0, str(repo))
    if not args.no_watch:
        from mmb import startup

        said = startup.notice(repo)
        if said:
            print(said)
            print()

    home = Path(args.home).expanduser() if args.home else Path.home()
    info = inspect(repo, home, str(args.project or ""))

    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    print("=== 动画门面 · 启动摘要 ===")
    print(f"大脑初始化：{'已完成' if info['brain_initialized'] else '未初始化（可照会员原话直接做，也可建议先跑 /mmb-caifang）'}")
    print("\n可用动画版本：")
    for ed in info["editions"]:
        mark = "可用" if ed["available"] else "还没上线"
        print(f"  - [{mark}] {ed['label']}（/{ed['skill']}）：{ed['fit']}")
    if info["account"]:
        print("\n账号档案摘要：")
        print(info["account"])
    if info["recent_scripts"]:
        print("\n最近逐字稿：" + "、".join(info["recent_scripts"]))
    if info["recent_logs"]:
        print("\n近期工作日志：")
        for line in info["recent_logs"]:
            print(f"  - {line}")
    if info["claimed_project"]:
        claimed = info["claimed_project"]
        if isinstance(claimed, dict) and "错误" in claimed:
            print(f"\n指定的项目：{claimed['错误']}")
        elif isinstance(claimed, dict):
            print(f"\n指定要接着做的项目：{claimed.get('编号', '')}《{claimed.get('标题', '')}》（阶段：{claimed.get('阶段', '')}）——转交版本时把项目编号一起带过去")
    elif info["projects"]:
        listed = "；".join(f"{one['编号']}《{one['标题']}》（{one['阶段']}）" for one in info["projects"][-5:])
        print(f"\n大脑里的项目（最近几条）：{listed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
