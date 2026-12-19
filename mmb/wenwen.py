"""问问：会员问「我接下来该干什么」时，把大脑里的处境摆出来，agent 照路由表指路；
会员问自己数据的事（定位、口吻、卖什么、赞藏比、卡在哪、拆过什么）时，直接照大脑里已有的内容回答并标出处。

启动脚本把会员本体各页当前内容（画像、我的生意、我的品味、账号档案）、定位报告摘要、复盘台账摘要
（每条视频的最新指标与阶段）、选题、对标、逐字稿、我的洞察、素材库条数与摘要、近期日志摆全，
每段有字数预算，超长截短并指向原页；大脑还没建（或还没初始化完）时如实说「还没初始化」，
请会员先运行 /mmb-caifang。只读大脑，不改任何文件。

指路本身不是这个脚本做的——它只把处境、大脑内容与「现在真的能用的 skill」摆出来；agent 照
SKILL.md 与路由表（skill 目录里的 routes.md）去指。还没做出来的 skill 如实说还没上线，
绝不指过去——不做「说谎的路由器」（规格书 Testing Decisions）。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import brain, positioning
from .links import show
from .manifest import published

# 字数预算：每段正文与每类清单最多摆这么多；超出的截短并指向原页（票 76）。
USER_LIMIT = 1500
SHENGYI_LIMIT = 1500
PINWEI_LIMIT = 1200
ACCOUNT_LIMIT = 1000
LEDGER_LIMIT = 30
TOPIC_LIMIT = 30
BENCHMARK_LIMIT = 30
SCRIPT_LIMIT = 30
INSIGHT_LIMIT = 20
SUCAI_LIMIT = 15
QUOTE_LIMIT = 120

# 近期日志摆这么几条，新的在前。
LOG_LIMIT = 10

USAGE = (
    "用法：python3 wenwen.py    把会员现在的处境摆出来（会员本体各页、定位报告摘要、复盘台账摘要、\n"
    "                          选题、对标、逐字稿、我的洞察、素材库、近期日志），\n"
    "                          好直接回答大脑里已有的事，也指出下一步该用哪个 skill。\n"
    "\n"
    "选项：\n"
    "  -h, --help            看这份用法说明\n"
)


def parse_args(argv: list[str]) -> argparse.Namespace:
    """问问脚本的参数；写错参数时的提示也是中文的。"""
    from .usage import Parser

    parser = Parser(prog="python3 wenwen.py", usage_text=USAGE, entry="python3 wenwen.py")
    return parser.parse_args(argv)


def not_initialized() -> str:
    """大脑还没建（或还没初始化完）：如实说，请会员先运行采访。不指路，也不替他建大脑。"""
    return (
        "MMB 问问：大脑还没初始化——还没有这位会员的画像和账号档案，没法按他的处境指路。\n"
        "照实跟会员说：MMB 还不了解他；先运行 /mmb-caifang 做初始化（一次只问一个问题，一共四问），"
        "做完再来问接下来该干什么。\n"
        "现在不要指路，也不要替他建大脑。"
    )


def _short(text: str, limit: int) -> str:
    """压成一行并截到 limit 个字以内；太长加省略号。"""
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: max(limit - 1, 1)].rstrip() + "…"


def _field(page: Path, key: str) -> str:
    """读一页 frontmatter 里的一个文字项；没有或读不出来返回空字符串。"""
    return (brain.read_field(page, key) or "").strip()


def _body(path: Path, limit: int, missing: str) -> str:
    """一页当前的正文（去掉 frontmatter 与时间线），截到 limit 个字；没有这一页就如实给空状态。"""
    if not path.is_file():
        return missing
    try:
        lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return missing
    closing = brain.frontmatter_span(lines)
    if closing is not None:
        lines = lines[closing + 1 :]
    body = "\n".join(lines).split(brain.TIMELINE_HEADING, 1)[0].strip()
    if not body:
        return missing
    if len(body) > limit:
        body = body[:limit].rstrip() + f"\n…（已截短，全文读 {show(path)}）"
    return body


def _cap(lines: list[str], limit: int, where: str) -> list[str]:
    """清单超过条数上限：只摆前面这些，并指到全文的位置。"""
    if len(lines) <= limit:
        return lines
    return [*lines[:limit], f"  …还有 {len(lines) - limit} 条，全文读 {where}"]


def _ledger_lines(root: Path) -> list[str]:
    """复盘台账摘要：每条内容记录的最新指标与阶段，按更新时间新的在前。"""
    spot = root / "shipin"
    if not spot.is_dir():
        return []
    rows: list[tuple[str, str, str]] = []
    for page in sorted(spot.glob("*.md")):
        updated = _field(page, "更新") or _field(page, "日期")
        title = _field(page, "标题") or page.stem
        pieces = [f"阶段「{_field(page, '阶段') or '没标阶段'}」"]
        for label in ("平台", "发布日期"):
            value = _field(page, label)
            if value:
                pieces.append(f"{label} {value}")
        metrics: list[str] = []
        for label in ("播放量", "点赞量", "收藏量", "转发量", "评论量"):
            value = _field(page, label)
            if value:
                metrics.append(f"{label} {value}")
        ratio = _field(page, "点赞收藏比")
        if ratio:
            metrics.append(f"点赞收藏比 {ratio}")
        if metrics:
            pieces.append("；".join(metrics))
        else:
            pieces.append("还没有复盘数据")
        peer = _field(page, "同类对比")
        if peer:
            pieces.append(f"同类对比 {_short(peer, 160)}")
        tags = brain.read_list(page, "标签")
        if tags:
            pieces.append(f"标签 {'、'.join(tags)}")
        fetched = _field(page, "取数日期")
        if fetched:
            pieces.append(f"取数日期 {fetched}")
        rows.append((updated, page.name, f"  shipin/{page.name}《{title}》：{'；'.join(pieces)}"))
    rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return _cap([row[2] for row in rows], LEDGER_LIMIT, show(spot))


def _topic_lines(root: Path) -> list[str]:
    """选题候选：状态、参考对标与关联报告（问问靠它们找证据）。"""
    spot = root / "xuanti"
    if not spot.is_dir():
        return []
    lines: list[str] = []
    for page in sorted(spot.glob("*.md")):
        title = _field(page, "标题")
        status = _field(page, "状态")
        where = f"xuanti/{page.name}" + (f"《{title}》" if title else "")
        line = f"  {where}：状态「{status or '没标'}」"
        if references := _field(page, "参考对标"):
            line += f"；参考对标 {references}"
        if reports := _field(page, "关联报告"):
            line += f"；关联报告 {reports}"
        lines.append(line)
    return _cap(lines, TOPIC_LIMIT, show(spot))


def _benchmark_lines(root: Path) -> list[str]:
    """拆过的对标视频与对标账号：标题、作者、平台、数据与报告位置。"""
    spot = root / "duibiao"
    if not spot.is_dir():
        return []
    rows: list[tuple[str, str, str]] = []
    for page in sorted(spot.glob("*.md")):
        kind = _field(page, "页面")
        title = _field(page, "标题")
        author = _field(page, "作者")
        platform = _field(page, "平台名") or _field(page, "平台")
        updated = _field(page, "更新")
        pieces: list[str] = []
        if kind == "对标视频" or page.name.startswith("视频-"):
            if title:
                pieces.append(f"《{title}》")
            if author:
                pieces.append(f"作者 @{author}")
            if platform:
                pieces.append(f"平台 {platform}")
            for label, key in (("赛道", "赛道"), ("播放量", "播放量"), ("点赞", "点赞"), ("收藏", "收藏"), ("发布日期", "发布日期")):
                value = _field(page, key)
                if value:
                    pieces.append(f"{label} {value}")
            tags = brain.read_list(page, "标签")
            if tags:
                pieces.append(f"标签 {'、'.join(tags)}")
            report = _field(page, "报告")
            if report:
                pieces.append(f"报告 {report}")
            label_name = "对标视频"
        elif kind == "对标账号" or page.name.startswith("账号-"):
            if author:
                pieces.append(f"作者 @{author}")
            if platform:
                pieces.append(f"平台 {platform}")
            for label in ("拆解视频数", "最近拆解", "定位", "内容主线"):
                value = _field(page, label)
                if value:
                    pieces.append(f"{label} {_short(value, 100)}")
            label_name = "对标账号"
        else:
            if title:
                pieces.append(f"《{title}》")
            label_name = "对标"
        suffix = "；" + "；".join(pieces) if pieces else ""
        rows.append((updated, page.name, f"  duibiao/{page.name}：{label_name}{suffix}"))
    rows.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return _cap([row[2] for row in rows], BENCHMARK_LIMIT, show(spot))


def _script_lines(root: Path) -> list[str]:
    """逐字稿：每稿每一版的阶段与由来（逐字稿目录的笔误旧名也读）。"""
    lines: list[str] = []
    for folder_name in ("zhuizigao", brain.TYPO_DOMAIN):
        spot = root / folder_name
        if not spot.is_dir():
            continue
        for page in sorted(spot.glob("*.md")):
            title = _field(page, "标题")
            stage = _field(page, "阶段") or "没标阶段"
            line = f"  {folder_name}/{page.name}：阶段「{stage}」" + (f"《{title}》" if title else "")
            extras: list[str] = []
            serial = _field(page, "稿号")
            version = _field(page, "版本")
            if serial:
                extras.append(f"稿号 {serial}")
            if version:
                extras.append(f"第 {version} 版")
            if extras:
                line += "；" + "；".join(extras)
            lines.append(line)
    return _cap(lines, SCRIPT_LIMIT, show(root / "zhuizigao"))


def _insight_lines(root: Path) -> list[str]:
    """我的洞察：会员在对话里说过的要求、判断与习惯。"""
    spot = root / "dongcha"
    if not spot.is_dir():
        return []
    lines: list[str] = []
    for page in sorted(spot.glob("*.md")):
        quote = _field(page, "原话") or _field(page, "标题") or page.stem
        details = [f"类别：{_field(page, '类别') or '要求'}", f"规则：{_field(page, '规则') or '单次'}"]
        date = _field(page, "日期")
        if date:
            details.append(f"日期：{date}")
        writeback = _field(page, "写回")
        if writeback:
            details.append(f"写回：{writeback}")
        lines.append(f"  dongcha/{page.name}：原话「{_short(quote, QUOTE_LIMIT)}」（{'；'.join(details)}）")
    return _cap(lines, INSIGHT_LIMIT, show(spot))


def _material_summary(root: Path) -> tuple[int, list[str]]:
    """素材库条数与摘要：每条素材一行（编号、标题、类型、摘要/描述或时长、标签）。"""
    spot = root / "sucai"
    if not spot.is_dir():
        return 0, []
    pages = sorted(spot.glob("*/main.md"))
    lines: list[str] = []
    for page in pages:
        identifier = page.parent.name
        title = _field(page, "标题") or identifier
        kind = _field(page, "类型") or "素材"
        extras: list[str] = []
        summary = _field(page, "摘要") or _field(page, "描述")
        if summary:
            extras.append(_short(summary, 80))
        duration = _field(page, "时长")
        if not duration and (seconds := _field(page, "时长秒")):
            duration = f"{seconds} 秒"
        if duration:
            extras.append(duration if "秒" in duration else f"{duration} 秒")
        tags = _field(page, "标签")
        if tags:
            extras.append(f"标签 {tags}")
        suffix = "；" + "；".join(extras) if extras else ""
        lines.append(f"  {identifier}《{title}》（{kind}{suffix}）")
    return len(pages), _cap(lines, SUCAI_LIMIT, show(spot))


def _positioning_lines(home: Path) -> list[str]:
    """最新定位报告摘要；还没有就如实说还没有。"""
    try:
        versions = positioning.report_versions(home)
    except OSError:
        versions = []
    if not versions:
        return ["定位报告：还没有定位报告（会员问定位时，照我的生意与账号档案里记着的答，并说明还没有定位报告）。"]
    latest = versions[-1]
    summary = _short(latest.summary, 200) if latest.summary else "（没有摘要）"
    lines = [
        f"定位报告（最新第 {latest.version} 版，{latest.date}；全文 {show(latest.folder / 'index.html')}）：",
        f"  {latest.title}：{summary}",
    ]
    if len(versions) > 1:
        lines.append(f"  共 {len(versions)} 版，最新为当前，旧版都留着。")
    return lines


def situation(home: Path, repo: Path) -> str:
    """把会员现在的处境摆给 agent：本体各页、定位报告、复盘台账、各类记录与现在真的能用的 skill。"""
    root = brain.folder(home)
    _, names = published(repo)
    usable = "、".join(names) or "（清单读不出来，一个都指不了——照实跟会员说，并让他运行诊断）"
    ledger = _ledger_lines(root)
    topics = _topic_lines(root)
    benchmarks = _benchmark_lines(root)
    scripts = _script_lines(root)
    insights = _insight_lines(root)
    material_count, materials = _material_summary(root)
    entries = brain.recent_log_entries(home, LOG_LIMIT)
    parts = [
        "MMB 问问：这位会员做过初始化。下面是他现在的处境——会员问大脑里已有的事，直接照实回答并标出来自哪一页；"
        "问接下来该干什么，照它按路由表指路。",
        "",
        "【会员本体】（只读；会员问定位、口吻、卖什么，直接照下面答，句末注明来自哪一页）",
        f"画像（{show(root / 'USER.md')}）：",
        "",
        _body(root / "USER.md", USER_LIMIT, "（还没有记下这个）"),
        "",
        f"我的生意（{show(root / brain.SHENGYI_PAGE)}）：",
        "",
        _body(root / brain.SHENGYI_PAGE, SHENGYI_LIMIT, "（还没有记下我的生意：让采访或定位规划帮你补上）"),
        "",
        f"我的品味（{show(root / brain.PINWEI_PAGE)}）：",
        "",
        _body(root / brain.PINWEI_PAGE, PINWEI_LIMIT, "（还没有记下我的品味：让采访或定位规划帮你补上）"),
        "",
        f"账号档案（{show(root / brain.ACCOUNT_PAGE)}）：",
        "",
        _body(root / brain.ACCOUNT_PAGE, ACCOUNT_LIMIT, "（还没有记下这个）"),
        "",
        *_positioning_lines(home),
        "",
        "复盘台账摘要（brain/shipin/，新的在前；每条视频的最新指标与阶段）——"
        "问「赞藏比最高的是哪条」「上一条卡在哪」，直接照这里答并注明来自哪一条：",
        *(ledger or ["  （大脑里还没有内容记录：选题、逐字稿、视频都还没有页面）"]),
        "",
        "选题（brain/xuanti/）：",
        *(topics or ["  （还没有选题）"]),
        "",
        "对标（brain/duibiao/，拆过哪些视频与账号）——问「我拆过哪几条」照这里答：",
        *(benchmarks or ["  （还没有拆解过对标）"]),
        "",
        "逐字稿（brain/zhuizigao/）：",
        *(scripts or ["  （还没有逐字稿）"]),
        "",
        "我的洞察（brain/dongcha/）：",
        *(insights or ["  （还没有记下你的洞察）"]),
        "",
        f"素材库（{show(root / 'sucai')}，共 {material_count} 条）：",
        *(materials or ["  （还没有素材）"]),
        "",
        f"近期日志（{show(root / 'log')}/，新的在前）：",
    ]
    parts += [f"  - {entry}" for entry in entries] or ["  （还没有工作日志）"]
    parts += [
        "",
        "现在真的能用的 skill——只准指这些，别的一律「还没上线」、绝不能指过去：",
        f"  {usable}",
        "",
        "接下来（照 SKILL.md 做）：",
        "- 指路之前，先读本 skill 目录里的 routes.md（路由表）：每个 skill 管什么、什么时候用。",
        "- 会员问自己数据的事（定位、口吻、卖什么、赞藏比最高的是哪条、上一条卡在哪、拆过哪几条、我的洞察、"
        "素材、逐字稿、选题）：不用指给别人，直接照实回答并标出来自哪一页（例如「来自你的我的生意」「来自账号档案」）；"
        "问赞藏比最高就照复盘台账摘要里的点赞收藏比比，注明来自哪一条视频记录。",
        "- 大脑里没有的记录（上面没摆出来、或写着还没有的）：如实说「大脑里还没有记下这个」，不编数、不猜；"
        "顺手告诉会员哪类记录以后会有。",
        "- 会员的想法还没定（不知道拍什么、要不要做）：不硬指路，交回采访——让他运行 /mmb-caifang。",
        "- 会员的需求还不清楚、或一句话里想同时做好几件事：先照本 skill 目录里 references/funnel.md 的"
        "「五问澄清漏斗」问清再指——五问是整件事的提问预算，不是问卷；上面摆出的大脑状态与素材里已有的答案"
        "绝不重问；一次只问一个，每题带推荐答案；最多五问；绝不向会员暴露内部引擎名（苍述、OpenFilm、HyperFrames）。",
    ]
    return "\n".join(parts)


def run(repo: Path, home: Path, argv: list[str]) -> int:
    """问问的入口：返回退出码。出了什么事都说清楚该怎么办，不甩 traceback。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    try:
        parse_args(argv)
        said = situation(home, repo) if brain.initialized(home) else not_initialized()
    except (brain.BrainError, OSError) as error:
        print(f"问题：读大脑时出了问题（{error}）。看看家目录是不是有读取权限，处理之后重新运行一次。")
        return 1
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001 —— 兜住没料到的情况：说清是哪一种错，不把一大段 traceback 甩给会员
        print(f"问题：问问出了没料到的错（{type(error).__name__}: {error}）。")
        return 1
    print(said)
    return 0
