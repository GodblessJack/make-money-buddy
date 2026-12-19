"""工作台的四块菜单与页面：项目、关于我、我的大脑，以及「全部产物」里的未归类。

所有页面只读大脑与交付物，渲染成自包含 HTML（样式内联、不联网、不持有状态）。
侧边菜单的四块（项目 / 关于我 / 我的大脑 / 全部产物）的数据也在这里拼，
由 ``mmb/workbench.py`` 的 ``/menu.json`` 端给壳页面，壳页面再去现取各个页面。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import base64
import html
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from . import benti, brain, brain_engine, brainview, creation, dongcha, facts, growth, insights, sucai, theme, xiangmu

# 定位报告不存在时要回 404：工作台认这个异常。
PositioningNotFound = benti.PositioningNotFound

# 「关于我」的四块：会员画像、我的生意、我的品味、账号档案。
ABOUT_PAGES: tuple[tuple[str, str, str], ...] = (
    ("画像", "USER.md", "/brain/page/USER.md"),
    ("我的生意", "shengyi/main.md", "/brain/page/shengyi/main.md"),
    ("我的品味", "pinwei/main.md", "/brain/page/pinwei/main.md"),
    ("账号档案", "zhanghao/main.md", "/brain/page/zhanghao/main.md"),
)

# 每个阶段给会员的下一步提示（有产物以后往前推时一句话说清做什么）。
STAGE_GUIDANCE: dict[str, str] = {
    "选题": "定下要讲的选题",
    "拆解": "拆解对标参考",
    "逐字稿": "写逐字稿",
    "制作": "做封面、文案和提词",
    "剪辑": "剪口播",
    "已发布": "发布作品",
    "复盘": "复盘数据",
}

# 「我的大脑」总览页固定的四类：标题、说明、地址与取条数的方式。
BRAIN_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("素材库", "整理过的视频、图片、音频与文本素材", "/brain/sucai"),
    ("知道的事", "从飞书资料里读进大脑的内容", "/brain/list/ziliao"),
    ("对标库", "拆解过的对标账号与对标视频", "/brain/list/duibiao"),
    ("工作日志", "各 skill 做完一趟工序的留痕", "/brain/list/log"),
)

# 关于我汇总页里每块正文最多摆这么多字；全文点「打开原页」看。
ABOUT_EXCERPT_LIMIT = 800

# 额外的页面样式（在 brainview.STYLE 之后叠加）：导航卡片、项目阶段、关于我四块。
EXTRA_STYLE = """
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:16px;margin:0 0 20px}
.cards .empty-state{grid-column:1/-1}
.empty-state{text-align:center;padding:34px 24px;color:var(--muted);border:1.5px dashed var(--line-strong);border-radius:var(--radius);background:rgba(251,248,237,.55)}
.empty-state h2{color:var(--ink);margin:0 0 6px;font-size:24px}
.card{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:18px 20px;box-shadow:var(--shadow-hard)}
.card h2{margin:0 0 6px;font-size:20px;line-height:1.2;display:flex;align-items:center;justify-content:space-between;gap:8px}
.card .num{font-family:var(--mono);color:var(--moss);font-weight:600;font-size:12.5px;white-space:nowrap}
.card p{margin:.35em 0;color:var(--muted);font-size:13.5px}
.card .btn{font-size:12px}
.next{background:rgba(232,176,46,.16);border:1.5px solid rgba(232,176,46,.55);border-left:5px solid var(--gold);border-radius:0 14px 14px 0;padding:13px 16px;margin:0 0 18px;font-size:14.5px}
.next strong{color:var(--ink)}
.stage{position:relative;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:16px 20px;margin:0 0 14px;box-shadow:var(--shadow-hard)}
.stage.now{border-color:var(--moss);box-shadow:0 0 0 2px var(--gold) inset,var(--shadow-hard)}
.stage.wait{opacity:.86}
.stage-head{display:flex;align-items:center;gap:10px;margin-bottom:8px}
.stage-head h2{margin:0;font-size:20px}
.stage-head .badge{font-family:var(--mono);font-size:10.5px;border:1.5px solid var(--line-strong);border-radius:999px;padding:1px 9px;color:var(--muted);background:var(--paper)}
.stage.now .badge{color:var(--moss-deep);border-color:rgba(78,106,28,.45);background:rgba(78,106,28,.12)}
.stage ul{margin:.3em 0;padding-left:1.4em}
.stage li{margin:.35em 0}
.meta{color:var(--muted);font-size:13px}
.none{color:var(--muted);font-size:13.5px;margin:.35em 0}
.section-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.section-head h2{margin:0;font-size:21px}
.block{margin-bottom:20px}
.head .btn{margin-right:6px}
.about-block article{background:transparent;border:0;border-radius:0;box-shadow:none;padding:0;margin:10px 0 0}
.about-block article::before{display:none}
.about-block article h1{font-size:22px;margin:.2em 0}
.about-block article h2{font-size:19px}
.error-page{padding:34px 38px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius-lg);box-shadow:var(--shadow-hard-lg);position:relative}
.error-page::before{content:"";position:absolute;left:38px;right:38px;top:0;height:3px;border-radius:0 0 3px 3px;background:var(--seam)}
.error-page h1{margin:6px 0 10px;font-size:clamp(30px,4vw,42px);line-height:1.1}
.error-page .error-msg{color:var(--muted);font-size:15px;line-height:1.8;margin:0 0 18px}
.dc-list{display:grid;gap:14px;margin:0 0 20px}
.dc-item{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:18px 20px;box-shadow:var(--shadow-hard)}
.dc-item h2{margin:0 0 6px;font-size:20px}
.dc-item h2 a{color:var(--ink);text-decoration:none}
.dc-item h2 a:hover{text-decoration:underline}
.dc-item .dc-quote{margin:6px 0 8px;font-size:14.5px;color:var(--ink)}
.dc-item .dc-meta{display:flex;flex-wrap:wrap;gap:6px 10px;font-size:12.5px;color:var(--muted)}
.dc-chip{display:inline-block;border:1px solid var(--line-strong);border-radius:999px;padding:1px 9px;background:var(--faint);font-size:12.5px}
.dc-chip.long{border-color:rgba(232,176,46,.55);color:#6B4B04;background:rgba(232,176,46,.16)}
.dc-detail .dc-quote{border-left:4px solid var(--gold);padding:12px 18px;background:var(--card);border:1.5px solid var(--line-strong);border-radius:0 14px 14px 0;margin:0 0 14px;font-size:16px;line-height:1.8;box-shadow:var(--shadow-hard)}
.dc-detail .dc-quote blockquote{margin:4px 0 0}
.dc-detail .dc-chips{display:flex;flex-wrap:wrap;gap:6px 8px;margin:0 0 18px}
.dc-detail .timeline{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:16px 20px;box-shadow:var(--shadow-hard)}
"""

SUCAI_STYLE = """
.tools label{font-size:13px;color:var(--muted);display:inline-flex;align-items:center;gap:5px}
.assets{display:grid;gap:16px}
.assets.grid{grid-template-columns:repeat(auto-fill,minmax(240px,1fr))}
.assets.list{grid-template-columns:1fr}
.asset{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);overflow:hidden;display:flex;flex-direction:column;min-width:0;box-shadow:var(--shadow-hard);transition:transform .14s ease,box-shadow .14s ease}
.asset:hover{transform:translate(-1px,-1px);box-shadow:4px 4px 0 rgba(23,34,15,.14)}
.assets.list .asset{flex-direction:row}
.thumb{display:flex;align-items:center;justify-content:center;background:var(--paper);overflow:hidden;text-decoration:none;min-height:120px;border-bottom:1px solid var(--line)}
.assets.grid .thumb{height:160px}
.assets.list .thumb{width:170px;flex:none;min-height:110px;border-bottom:0;border-right:1px solid var(--line)}
.thumb img{width:100%;height:100%;object-fit:contain;display:block}
.thumb .ph{font-family:var(--display);font-size:26px;color:var(--moss);font-weight:400}
.asset .info{padding:13px 15px;min-width:0}
.asset h3{margin:0 0 5px;font-size:16px}
.asset h3 a{color:var(--ink);text-decoration:none}
.asset h3 a:hover{text-decoration:underline}
.asset .meta{margin:0 0 5px;font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.asset .badge{font-family:var(--mono);font-size:10.5px;border:1px solid rgba(78,106,28,.4);color:var(--moss-deep);background:rgba(78,106,28,.12);border-radius:999px;padding:0 8px}
.asset .file{margin:0 0 5px;font-size:12.5px;color:var(--muted);word-break:break-all}
.asset .tags{margin:0 0 5px}
.asset .tag,.tag{display:inline-block;font-size:12px;border:1px solid var(--line-strong);border-radius:999px;padding:0 8px;margin:0 4px 4px 0;background:var(--paper)}
.asset .desc{margin:0;font-size:13.5px}
.asset .hit{margin:5px 0 0;font-size:12px;color:var(--moss-deep)}
.detail-preview{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:12px;margin:0 0 16px;text-align:center;box-shadow:var(--shadow-hard)}
.detail-preview img{max-width:100%;max-height:420px;display:inline-block;border-radius:10px}
.detail-block{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);padding:18px 22px;margin:0 0 16px;box-shadow:var(--shadow-hard)}
.detail-block h2{margin:0 0 10px;font-size:20px}
.detail-block p{margin:.4em 0;white-space:pre-wrap;word-break:break-word}
.detail-block ul{margin:.2em 0;padding-left:1.4em}
.path{font:13px/1.6 var(--mono);background:var(--faint);padding:2px 7px;border-radius:6px;word-break:break-all}
.fields .tags{margin:0}
"""

SUCAI_SCRIPT = """(function () {
  var form = document.getElementById("sucai-form");
  if (form) {
    var go = function () {
      var parts = [];
      var q = document.getElementById("q");
      if (q && q.value.trim()) { parts.push("q=" + encodeURIComponent(q.value.trim())); }
      var names = ["kind", "tag", "date"], index, field;
      for (index = 0; index < names.length; index++) {
        field = document.getElementById(names[index]);
        if (field && field.value) { parts.push(names[index] + "=" + encodeURIComponent(field.value)); }
      }
      window.location.href = "/brain/sucai" + (parts.length ? "?" + parts.join("&") : "");
    };
    form.addEventListener("submit", function (event) { event.preventDefault(); go(); });
    var selects = form.querySelectorAll("select[name]"), i;
    for (i = 0; i < selects.length; i++) { selects[i].addEventListener("change", go); }
  }
  var box = document.getElementById("assets");
  var grid = document.getElementById("view-grid");
  var list = document.getElementById("view-list");
  function setView(name) {
    if (!box) { return; }
    box.className = "assets " + name;
    if (grid) { grid.setAttribute("aria-pressed", name === "grid" ? "true" : "false"); }
    if (list) { list.setAttribute("aria-pressed", name === "list" ? "true" : "false"); }
  }
  if (grid) { grid.addEventListener("click", function () { setView("grid"); }); }
  if (list) { list.addEventListener("click", function () { setView("list"); }); }
})();
"""

# 素材编号的规矩：一段字母数字开头的安全名字（素材库里是 sp-<哈希>，测试与旧数据也认 001 这样的）。
SUCAI_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# 列表缩略图只内联不超过这么大；再大就只显示类型占位，页面不至于被一张图撑爆。
SUCAI_PREVIEW_LIMIT = 2 * 1024 * 1024

SUCAI_IMAGE_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

SUCAI_KINDS: tuple[str, ...] = (sucai.KIND_VIDEO, sucai.KIND_IMAGE, sucai.KIND_AUDIO, sucai.KIND_TEXT)


class SucaiNotFound(Exception):
    """素材库里没有这一条：工作台回 404。"""


@dataclass(frozen=True)
class SucaiAsset:
    """工作台列表与详情用的一条素材（从资产页与资产目录读出的只读快照）。"""

    identifier: str
    title: str
    kind: str
    source: str
    date: str
    spec: str
    modified: str
    shot_time: str
    size: str
    device: str
    location: str
    tags: tuple[str, ...]
    description: str
    preview: str
    matched: tuple[str, ...] = ()


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _shell(title: str, body_html: str, script: str = "") -> str:
    """把标题与内容装进一页自包含的 HTML。"""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_esc(title)}</title>",
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<style>{theme.css(False)}{brainview.STYLE}{EXTRA_STYLE}{SUCAI_STYLE}</style>",
        "</head>",
        "<body>",
        body_html,
    ]
    if script:
        parts.append(f"<script>{script}</script>")
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


# ---- 取数与地址 ----


def _projects(home: Path) -> list[xiangmu.Project]:
    """全部项目：最近更新的在前；同一天按编号从小到大。"""
    ordered = sorted(xiangmu.find(home), key=lambda project: project.serial)
    return sorted(ordered, key=lambda project: project.updated or project.created or "", reverse=True)


def project_address(serial: str) -> str:
    """项目页的地址。"""
    return f"/projects/{brainview.encode_path(serial)}"


def artifact_address(artifact: xiangmu.Artifact) -> str:
    """产物（大脑页或交付物）在工作台里能点开的地址。"""
    path = artifact.path
    if artifact.source == "交付物" or path.startswith("deliverables/"):
        rest = path[len("deliverables/") :] if path.startswith("deliverables/") else path
        return "/d/" + brainview.encode_path(rest)
    if path.startswith("brain/"):
        return "/brain/page/" + brainview.encode_path(path[len("brain/") :])
    return ""


def _sucai_count(home: Path) -> int:
    """素材库里已经资产化的素材条数（每条一个 sucai/<编号>/main.md）。"""
    folder = brain.folder(home) / "sucai"
    if not folder.is_dir():
        return 0
    try:
        return sum(1 for page in folder.glob("*/main.md") if page.is_file())
    except OSError:
        return 0


def _domain_count(home: Path, domain: str) -> int:
    """大脑某个域里的页面条数。"""
    try:
        return len(brainview.list_pages(home, domain))
    except brainview.BrainViewError:
        return 0


def _log_count(home: Path) -> int:
    """工作日志里的条目总数（按月页面里的时间线条目）。"""
    folder = brain.folder(home) / "log"
    if not folder.is_dir():
        return 0
    total = 0
    try:
        pages = sorted(folder.glob("*.md"))
    except OSError:
        return 0
    for path in pages:
        try:
            lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
        except OSError:
            continue
        span = brain.section_span(lines, brain.TIMELINE_HEADING)
        if span is None:
            continue
        start, end = span
        total += sum(1 for line in lines[start + 1 : end] if line.strip().startswith("- "))
    return total


def brain_content_count(home: Path) -> int:
    """大脑里已经攒下的内容条数（全部 Markdown 页）。"""
    root = brain.folder(home)
    if not root.is_dir():
        return 0
    try:
        return sum(1 for path in root.rglob("*.md") if path.is_file())
    except OSError:
        return 0


def brain_category_count(home: Path, title: str) -> int:
    """「我的大脑」总览里某一类的条数。"""
    if title == "素材库":
        return _sucai_count(home)
    if title == "知道的事":
        return _domain_count(home, "ziliao")
    if title == "对标库":
        return _domain_count(home, "duibiao")
    if title == "工作日志":
        return _log_count(home)
    return 0


# ---- 左菜单的四块 ----


def unclassified_items(home: Path) -> list[dict[str, Any]]:
    """「未归类」分组：没有挂项目的产物（大脑产物页与交付物）。"""
    try:
        loose = xiangmu.未归类(home)
    except (xiangmu.XiangmuError, OSError):
        return []
    items: list[dict[str, Any]] = []
    for artifact in loose:
        address = artifact_address(artifact)
        if not address:
            continue
        kind = artifact.kind or ("大脑记录" if artifact.source == "大脑" else "交付物")
        note = brainview.display_text(" · ".join(part for part in (artifact.stage, kind, artifact.date) if part))
        items.append(
            {
                "标题": brainview.display_text(artifact.title),
                "说明": note,
                "地址": address,
                "阶段": artifact.stage,
                "类型": artifact.kind,
                "来源": artifact.source,
                "日期": artifact.date,
            }
        )
    return items


# 左菜单一级的固定顺序（票 64 定稿）：本体 → 大脑 → 创作台 → 项目。
MENU_ORDER: tuple[str, ...] = ("本体", "大脑", "创作台", "项目")


def creation_menu_items(home: Path) -> list[dict[str, Any]]:
    """创作台的二级入口固定摆齐，空页面负责告诉会员怎么开始。"""
    return creation.menu_items(home)


def menu_blocks(home: Path, grouped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """左菜单：按定稿顺序拼出一级块与二级项。

    一级块：本体 → 大脑 → 创作台 → 项目；不出现「全部产物」。
    没有页面可进的块不显示；创作台已经不是空壳，它的五个二级页都能打开。
    """
    blocks: list[dict[str, Any]] = []

    blocks.append(
        {
            "名称": "本体",
            "说明": "我的设定与档案",
            "地址": "/about",
            "图标": "user",
            "项": [
                {
                    "标题": "定位",
                    "说明": "账号定位报告",
                    "地址": "/about/dingwei",
                }
            ],
        }
    )

    brain_items: list[dict[str, Any]] = [
        {
            "标题": "长脑子",
            "说明": growth.latest_update_label(home),
            "地址": "/brain/growth",
        },
        {
            "标题": "素材库",
            "说明": f"{_sucai_count(home)} 条素材",
            "地址": "/brain/sucai",
            "条数": _sucai_count(home),
        },
        {
            "标题": "知道的事",
            "说明": f"{_domain_count(home, 'ziliao')} 条资料",
            "地址": "/brain/list/ziliao",
            "条数": _domain_count(home, "ziliao"),
        },
    ]
    brain_items.append(
        {
            "标题": "我的洞察",
            "说明": f"{_domain_count(home, 'dongcha')} 条洞察",
            "地址": "/brain/list/dongcha",
            "条数": _domain_count(home, "dongcha"),
        }
    )
    blocks.append(
        {
            "名称": "大脑",
            "说明": "我的大脑",
            "地址": "/brain",
            "图标": "brain",
            "项": brain_items,
        }
    )

    creation_items = creation_menu_items(home)
    if creation_items:
        blocks.append(
            {
                "名称": "创作台",
                "说明": "拿来干活、做决定",
                "地址": "",
                "图标": "desk",
                "项": creation_items,
            }
        )

    project_items: list[dict[str, Any]] = []
    for project in _projects(home):
        note = brainview.display_text(" · ".join(part for part in (project.stage, project.updated) if part))
        project_items.append(
            {
                "标题": brainview.display_text(project.title),
                "说明": note,
                "地址": project_address(project.serial),
                "编号": project.serial,
                "阶段": project.stage,
                "更新": project.updated,
            }
        )
    blocks.append(
        {
            "名称": "项目",
            "说明": f"{len(project_items)} 个项目",
            "地址": "/projects",
            "图标": "folder",
            "项": project_items,
        }
    )
    return blocks


# ---- 项目列表与项目页 ----


def render_projects(home: Path) -> str:
    """项目列表页：每项目一行，标题｜阶段｜更新日期，点开进项目页。"""
    projects = _projects(home)
    if projects:
        rows: list[str] = []
        for project in projects:
            updated = project.updated or project.created
            rows.append(
                "<tr>"
                f'<td class="title"><a href="{_esc(project_address(project.serial))}">{_esc(brainview.display_text(project.title))}</a></td>'
                f"<td>{_esc(brainview.display_text(project.stage))}</td>"
                f"<td>{_esc(updated or '—')}</td>"
                "</tr>"
            )
        table = (
            '<div class="table-wrap"><table><thead><tr><th>标题</th><th>阶段</th><th>更新日期</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table></div>"
        )
        body = (
            '<div class="wrap"><div class="head"><h1>项目</h1><span class="crumb">全部项目</span></div>'
            f'<p class="stats">共 {len(projects)} 个项目。</p>{table}</div>'
        )
    else:
        body = (
            '<div class="wrap"><div class="head"><h1>项目</h1><span class="crumb">全部项目</span></div>'
            '<p class="empty">还没有项目。在对话里采纳一条选题、或说「新建一个项目」，这里就会出现。</p></div>'
        )
    return _shell("项目 · MMB 工作台", body)


def _stage_status(index: int, current: int) -> str:
    if index < current:
        return xiangmu.STAGE_STATUS_DONE
    if index == current:
        return xiangmu.STAGE_STATUS_NOW
    return xiangmu.STAGE_STATUS_WAIT


def _next_step_hint(project: xiangmu.Project, grouped: dict[str, list[xiangmu.Artifact]]) -> str:
    """下一个未完成的阶段：从当前阶段起找第一个还没有产物的阶段。"""
    current = xiangmu.STAGES.index(project.stage) if project.stage in xiangmu.STAGES else 0
    for index, stage in enumerate(xiangmu.STAGES):
        if index < current:
            continue
        if not grouped.get(stage):
            guidance = STAGE_GUIDANCE.get(stage, "")
            suffix = f"——{guidance}" if guidance else ""
            return f"下一步：做「{stage}」{suffix}。"
    return "下一步：所有阶段都已有产物，回头检查一遍或推进到下一阶段。"


def render_project(home: Path, serial: str) -> str:
    """项目页：按阶段顺序列出产物链接，并提示下一步该做什么。需要项目存在（否则抛 XiangmuError）。"""
    project = xiangmu.page(home, serial)
    grouped = xiangmu.聚合(home, project)
    current = xiangmu.STAGES.index(project.stage) if project.stage in xiangmu.STAGES else 0

    meta_parts = [f"阶段 {brainview.display_text(project.stage)}"]
    if project.platform:
        meta_parts.append(f"平台 {brainview.display_text(project.platform)}")
    if project.updated:
        meta_parts.append(f"更新 {project.updated}")

    stage_blocks: list[str] = []
    for index, stage in enumerate(xiangmu.STAGES):
        status = _stage_status(index, current)
        css = "stage"
        if status == xiangmu.STAGE_STATUS_NOW:
            css += " now"
        elif status == xiangmu.STAGE_STATUS_WAIT:
            css += " wait"
        items = grouped.get(stage) or []
        if items:
            lines: list[str] = []
            for artifact in items:
                address = artifact_address(artifact)
                kind = artifact.kind or ("大脑记录" if artifact.source == "大脑" else "交付物")
                detail = brainview.display_text(" · ".join(part for part in (kind, artifact.date) if part))
                title_html = _esc(brainview.display_text(artifact.title))
                if address:
                    title_html = f'<a href="{_esc(address)}">{title_html}</a>'
                lines.append(f'<li>{title_html} <span class="meta">{_esc(detail)}</span></li>')
            content = "<ul>" + "".join(lines) + "</ul>"
        else:
            content = '<p class="none">（还没有产物）</p>'
        stage_blocks.append(
            f'<section class="{css}" data-stage="{_esc(stage)}">'
            f'<div class="stage-head"><h2>{_esc(stage)}</h2><span class="badge">{_esc(status)}</span></div>'
            f"{content}</section>"
        )

    timeline_block = ""
    if project.timeline:
        timeline_items = "".join(f"<li>{_esc(brainview.display_text(entry))}</li>" for entry in project.timeline)
        timeline_block = f'<section class="timeline"><h2>时间线</h2><ul>{timeline_items}</ul></section>'

    original_link = f'/brain/page/xiangmu/{brainview.encode_path(project.serial)}.md'
    shown_title = brainview.display_text(project.title)
    body = (
        '<div class="wrap"><div class="head">'
        f'<h1>{_esc(shown_title)}</h1>'
        f'<span class="crumb"><a class="btn" href="/projects">返回项目列表</a>'
        f'<a class="btn" href="{_esc(original_link)}">完整记录</a></span></div>'
        f'<p class="stats">{_esc(" · ".join(meta_parts))}</p>'
        f'<div class="next">{_esc(_next_step_hint(project, grouped))}</div>'
        + "".join(stage_blocks)
        + timeline_block
        + "</div>"
    )
    return _shell(f"{shown_title} · 项目", body)


# ---- 关于我汇总页 ----


def _read_about_page(home: Path, relative: str) -> dict[str, Any] | None:
    if relative == "USER.md":
        try:
            return brainview.read_root_page(home, relative)
        except brainview.BrainViewError:
            return None
    domain, separator, rest = relative.partition("/")
    if not separator or not rest:
        return None
    try:
        return brainview.read_page(home, domain, rest)
    except brainview.BrainViewError:
        return None


DONGCHA_DETAIL_KEYS: tuple[str, ...] = ("类别", "日期", "规则", "项目", "对话", "来源", "写回")


def _brain_record_href(home: Path, record_id: str) -> str:
    """只有真实存在的大脑记录才生成链接；外部来源线索保持纯文字。"""
    clean = str(record_id or "").replace("\\", "/").strip("/").removesuffix(".md")
    if not clean or brain_engine.read_record(home, clean) is None:
        return ""
    return f"/brain/page/{brainview.encode_path(clean)}.md"


def render_ziliao(home: Path) -> str:
    """「知道的事」只读页：事实与来源资料分区，不再把整篇长文混成事实。"""
    fact_rows = facts.list_facts(home)
    source_rows = facts.list_sources(home)
    fact_items: list[str] = []
    for fact_item in sorted(fact_rows, key=lambda one: (one.acquired_at, one.id), reverse=True):
        chips = [f'<span class="dc-chip">{len(fact_item.sources)} 个出处</span>']
        if fact_item.acquired_at:
            chips.append(f'<span class="dc-chip">取得于 {_esc(fact_item.acquired_at)}</span>')
        chips.extend(f'<span class="dc-chip">{_esc(topic)}</span>' for topic in fact_item.topics)
        href = f"/brain/page/{brainview.encode_path('ziliao')}/{brainview.encode_path('facts/' + fact_item.id + '.md')}"
        fact_items.append(
            '<article class="dc-item">'
            f'<h2><a href="{_esc(href)}">{_esc(brainview.display_text(fact_item.statement))}</a></h2>'
            f'<div class="dc-meta">{"".join(chips)}</div>'
            "</article>"
        )
    source_items: list[str] = []
    for source_item in sorted(source_rows, key=lambda one: one.id):
        href = f"/brain/page/{brainview.encode_path('ziliao')}/{brainview.encode_path(source_item.id + '.md')}"
        meta = " · ".join(part for part in (source_item.date, source_item.origin) if part)
        source_items.append(
            '<article class="dc-item">'
            f'<h2><a href="{_esc(href)}">{_esc(brainview.display_text(source_item.title))}</a></h2>'
            f'<div class="dc-meta"><span class="dc-chip">来源资料 · 尚未抽成事实</span>'
            + (f'<span class="dc-chip">{_esc(brainview.display_text(meta))}</span>' if meta else "")
            + "</div></article>"
        )
    facts_block = (
        f'<div class="dc-list">{"".join(fact_items)}</div>'
        if fact_items
        else '<div class="card"><p class="none">还没有整理后的事实。原始资料仍完整保存在下面。</p></div>'
    )
    sources_block = (
        f'<h2 style="margin-top:28px">来源资料</h2><div class="dc-list">{"".join(source_items)}</div>'
        if source_items
        else '<h2 style="margin-top:28px">来源资料</h2><div class="card"><p class="none">还没有来源资料。</p></div>'
    )
    body = (
        '<div class="wrap"><div class="head"><h1>知道的事</h1><span class="crumb">大脑</span></div>'
        f'<p class="stats">已整理 {len(fact_rows)} 条事实 · {len(source_rows)} 份来源资料。</p>'
        '<h2>已整理事实</h2>'
        f"{facts_block}{sources_block}</div>"
    )
    return _shell("知道的事 · MMB 工作台", body)


def render_ziliao_detail(home: Path, relpath: str) -> str:
    """事实详情展示陈述、主题、时间、全部出处和关联；原始资料保留全文。"""
    page = brainview.read_page(home, "ziliao", relpath)
    fields = page["字段"]
    if fields.get("记录形式") != facts.FORM:
        title = brainview.display_text(page["标题"])
        body_html = brainview.markdown(brainview.display_text(page["正文"]))
        meta = [
            brainview.display_text(fields.get(key) or "")
            for key in ("资料日期", "取得时间", "来源")
            if fields.get(key)
        ]
        note = "这份是来源资料，正文原样保存；尚未拆分的事实不会被当成已整理事实。"
        meta_chips = "".join(f'<span class="dc-chip">{_esc(item)}</span>' for item in meta)
        chips_html = f'<div class="dc-chips">{meta_chips}</div>' if meta else ""
        body = (
            '<div class="wrap dc-detail">'
            f'<div class="head"><a class="btn" href="/brain/list/ziliao">返回知道的事</a><h1>{_esc(title)}</h1></div>'
            f'<div class="dc-quote"><p class="meta">来源资料</p><p>{_esc(note)}</p></div>'
            + chips_html
            + f'<article>{body_html}</article></div>'
        )
        return _shell(f"{title} · 来源资料", body)
    if not relpath.startswith("facts/"):
        raise brainview.NotFound("大脑里找不到这张事实卡。")
    item = facts.get_fact(home, Path(relpath).stem)
    chips = [f'<span class="dc-chip">{len(item.sources)} 个出处</span>']
    if item.acquired_at:
        chips.append(f'<span class="dc-chip">取得于 {_esc(item.acquired_at)}</span>')
    chips.extend(f'<span class="dc-chip">{_esc(topic)}</span>' for topic in item.topics)
    source_cards: list[str] = []
    for index, source in enumerate(item.sources, start=1):
        title = brainview.display_text(source.title or "来源未记录")
        href = _brain_record_href(home, source.source_id)
        heading = f'<a href="{_esc(href)}">{_esc(title)}</a>' if href else _esc(title)
        detail_parts = [
            f"位置：{source.location or '未记录'}",
            f"资料日期：{source.date or '未记录'}",
            f"取得时间：{source.acquired_at or item.acquired_at or '未记录'}",
        ]
        if source.url:
            detail_parts.append(f"链接：{source.url}")
        detail_chips = "".join(
            f'<span class="dc-chip">{_esc(brainview.display_text(part))}</span>' for part in detail_parts
        )
        source_cards.append(
            '<article class="dc-item">'
            f"<h2>{index}. {heading}</h2>"
            f'<p class="dc-quote">{_esc(source.snippet or "原文片段未记录")}</p>'
            f'<div class="dc-meta">{detail_chips}</div>'
            "</article>"
        )
    if not source_cards:
        source_cards.append('<div class="card"><p class="none">来源未记录；没有猜测补充发布者、链接或日期。</p></div>')
    related = facts.related_records(home, item)
    related_cards: list[str] = []
    for row in related:
        target = str(row.get("target") or "")
        href = _brain_record_href(home, target)
        label = f'<a href="{_esc(href)}">{_esc(brainview.display_text(target))}</a>' if href else _esc(target)
        evidence = "；".join(str(part) for part in row.get("evidence") or [] if str(part).strip())
        related_cards.append(
            '<article class="dc-item">'
            f'<h2>{label}</h2><div class="dc-meta"><span class="dc-chip">{_esc(str(row.get("relation") or "关联"))}</span>'
            + (f'<span class="dc-chip long">{_esc(brainview.display_text(evidence))}</span>' if evidence else "")
            + "</div></article>"
        )
    related_block = (
        f'<h2>相关记录</h2><div class="dc-list">{"".join(related_cards)}</div>'
        if related_cards
        else '<h2>相关记录</h2><div class="card"><p class="none">还没有明确关联。</p></div>'
    )
    title = brainview.display_text(item.statement)
    body = (
        '<div class="wrap dc-detail">'
        f'<div class="head"><a class="btn" href="/brain/list/ziliao">返回知道的事</a><h1>{_esc(title)}</h1></div>'
        f'<div class="dc-quote"><p class="meta">事实陈述</p><p>{_esc(title)}</p></div>'
        f'<div class="dc-chips">{"".join(chips)}</div>'
        f'<h2>来源</h2><div class="dc-list">{"".join(source_cards)}</div>{related_block}</div>'
    )
    return _shell(f"{title} · 知道的事", body)


def render_dongcha(home: Path) -> str:
    """「我的洞察」列表：一条洞察一张卡，点开看原话与说明；还没有时如实说空。"""
    pages = brainview.list_pages(home, dongcha.DOMAIN)
    items: list[str] = []
    for record in pages:
        relative = str(record.get("文件", ""))
        try:
            detail = brainview.read_page(home, dongcha.DOMAIN, relative)
        except brainview.BrainViewError:
            continue
        fields = detail["字段"]
        if fields.get("记录形式") == insights.FORM:
            title = brainview.display_text(fields.get("陈述") or record.get("标题") or "")
            status = brainview.display_text(fields.get("状态") or "候选")
            count = str(fields.get("出现次数") or "0")
            date = str(fields.get("最近") or "")
            href = f"/brain/page/{brainview.encode_path(dongcha.DOMAIN)}/{brainview.encode_path(relative)}"
            chips = [f'<span class="dc-chip">{_esc(status)}</span>', f'<span class="dc-chip long">出现 {_esc(count)} 次</span>']
            if date:
                chips.append(f'<span class="dc-chip">最近 {_esc(date)}</span>')
            items.append(
                '<article class="dc-item">'
                f'<h2><a href="{_esc(href)}">{_esc(title)}</a></h2>'
                f'<div class="dc-meta">{"".join(chips)}</div>'
                "</article>"
            )
            continue
        title = brainview.display_text(record.get("标题") or fields.get("标题") or relative)
        quote = brainview.display_text(fields.get("原话") or "")
        category = brainview.display_text(fields.get("类别") or "要求")
        date = str(fields.get("日期") or "")
        rule = brainview.display_text(fields.get("规则") or "单次")
        href = f"/brain/page/{brainview.encode_path(dongcha.DOMAIN)}/{brainview.encode_path(relative)}"
        chips = [f'<span class="dc-chip">{_esc(category)}</span>', f'<span class="dc-chip{" long" if rule == "长期规则" else ""}">{_esc(rule)}</span>']
        if date:
            chips.append(f'<span class="dc-chip">{_esc(date)}</span>')
        project = str(fields.get("项目") or "")
        if project:
            chips.append(f'<span class="dc-chip">{_esc(brainview.display_text(f"项目 {project}"))}</span>')
        quote_html = f'<p class="dc-quote">{_esc(quote)}</p>' if quote else ""
        items.append(
            '<article class="dc-item">'
            f'<h2><a href="{_esc(href)}">{_esc(title)}</a></h2>'
            f"{quote_html}"
            f'<div class="dc-meta">{"".join(chips)}</div>'
            "</article>"
        )
    head = '<div class="head"><h1>我的洞察</h1><span class="crumb">大脑</span></div>'
    if items:
        body = (
            f'<div class="wrap">{head}<p class="stats">共 {len(items)} 条洞察。</p>'
            f'<div class="dc-list">{"".join(items)}</div></div>'
        )
    else:
        body = (
            f'<div class="wrap">{head}'
            '<div class="card"><h2>还没有记下你的洞察</h2>'
            '<p class="none">在对话里说出你的要求、判断或习惯，或者说一句「记住……」，这里就会替你记下来。</p>'
            "</div></div>"
        )
    return _shell("我的洞察 · MMB 工作台", body)


def render_dongcha_detail(home: Path, relpath: str) -> str:
    """一条洞察的详情：原话、类别、规则、写回说明与时间线。只读、全部转义。"""
    page = brainview.read_page(home, dongcha.DOMAIN, relpath)
    fields = page["字段"]
    title = brainview.display_text(page["标题"])
    if fields.get("记录形式") == insights.FORM:
        try:
            occurrence_rows = json.loads(fields.get("_出现记录") or "[]")
        except ValueError:
            occurrence_rows = []
        cards: list[str] = []
        for index, item in enumerate(occurrence_rows if isinstance(occurrence_rows, list) else [], start=1):
            if not isinstance(item, dict):
                continue
            cards.append(
                '<article class="dc-item">'
                f'<h2>{index}. {_esc(item.get("date") or "日期未记录")} · {_esc(item.get("source") or "来源未记录")}</h2>'
                f'<p class="dc-quote">{_esc(item.get("quote") or "")}</p>'
                f'<div class="dc-meta"><span class="dc-chip">出现编号：{_esc(item.get("candidate_id") or "")}</span>'
                f'<span class="dc-chip">位置：{_esc(item.get("location") or "未记录")}</span></div></article>'
            )
        statement = brainview.display_text(fields.get("陈述") or title)
        status = brainview.display_text(fields.get("状态") or "候选")
        count = str(fields.get("出现次数") or str(len(cards)))
        first = brainview.display_text(fields.get("首次") or "")
        last = brainview.display_text(fields.get("最近") or "")
        chips = [
            f'<span class="dc-chip">{_esc(status)}</span>',
            f'<span class="dc-chip long">出现 {_esc(count)} 次</span>',
        ]
        if first:
            chips.append(f'<span class="dc-chip">首次 {_esc(first)}</span>')
        if last:
            chips.append(f'<span class="dc-chip">最近 {_esc(last)}</span>')
        related_cards: list[str] = []
        record_id = f"dongcha/{Path(relpath).stem}"
        for related in brain_engine.related(home, record_id, direction="both"):
            other = related["target"] if related["source"] == record_id else related["source"]
            href = _brain_record_href(home, other)
            label = f'<a href="{_esc(href)}">{_esc(brainview.display_text(other))}</a>' if href else _esc(other)
            evidence = "；".join(str(part) for part in related.get("evidence") or [] if str(part).strip())
            related_cards.append(
                '<article class="dc-item">'
                f'<h2>{label}</h2><div class="dc-meta"><span class="dc-chip">{_esc(related.get("relation") or "关联")}</span>'
                + (f'<span class="dc-chip long">{_esc(brainview.display_text(evidence))}</span>' if evidence else "")
                + "</div></article>"
            )
        related_block = (
            f'<h2>相关记录</h2><div class="dc-list">{"".join(related_cards)}</div>'
            if related_cards
            else '<h2>相关记录</h2><div class="card"><p class="none">还没有明确关联。</p></div>'
        )
        body = (
            '<div class="wrap dc-detail">'
            f'<div class="head"><a class="btn" href="/brain/list/dongcha">返回我的洞察</a><h1>{_esc(title)}</h1></div>'
            f'<div class="dc-quote"><p class="meta">整理陈述</p><p>{_esc(statement)}</p></div>'
            f'<div class="dc-chips">{"".join(chips)}</div>'
            f'<h2>出现记录</h2><div class="dc-list">{"".join(cards)}</div>'
            f"{related_block}</div>"
        )
        return _shell(f"{title} · 我的洞察", body)
    quote = brainview.display_text(fields.get("原话") or page["标题"])
    legacy_chips: list[str] = []
    for key in DONGCHA_DETAIL_KEYS:
        value = brainview.display_text(fields.get(key) or "")
        if not value:
            continue
        tone = " long" if key == "规则" and value == "长期规则" else ""
        legacy_chips.append(f'<span class="dc-chip{tone}">{_esc(key)}：{_esc(value)}</span>')
    timeline = [brainview.display_text(entry) for entry in page["时间线"]]
    timeline_html = ""
    if timeline:
        entries = "".join(f"<li>{_esc(entry)}</li>" for entry in timeline)
        timeline_html = f'<section class="timeline"><h2>时间线</h2><ul>{entries}</ul></section>'
    body = (
        '<div class="wrap dc-detail">'
        f'<div class="head"><a class="btn" href="/brain/list/dongcha">返回我的洞察</a><h1>{_esc(title)}</h1></div>'
        f'<div class="dc-quote"><p class="meta">原话</p><blockquote>{_esc(quote)}</blockquote></div>'
        f'<div class="dc-chips">{"".join(legacy_chips)}</div>'
        f"{timeline_html}</div>"
    )
    return _shell(f"{title} · 我的洞察", body)


def render_about(home: Path) -> str:
    """「本体」页：六块设定从真实大脑读取，人形、成长三档、关系金线与卡片详情。"""
    return benti.render_about(home)


def render_dingwei(home: Path, version: str = "") -> str:
    """本体 → 定位：读定位报告交付物并切换最新/历史版本；没有时给正式提示。"""
    return benti.render_dingwei(home, version)


# ---- 我的大脑总览页与素材库页 ----


def render_brain(home: Path) -> str:
    """「我的大脑」总览页：素材库、知道的事、对标库、工作日志，各带条数与入口。"""
    cards: list[str] = []
    total = 0
    for title, description, address in BRAIN_CATEGORIES:
        count = brain_category_count(home, title)
        total += count
        action = "打开素材库" if title == "素材库" else f"查看{title}"
        cards.append(
            '<section class="card">'
            f'<h2><a href="{_esc(address)}">{_esc(title)}</a><span class="num">{count} 条</span></h2>'
            f"<p>{_esc(description)}</p>"
            f'<p><a class="btn" href="{_esc(address)}">{_esc(action)}</a></p>'
            "</section>"
        )
    if total == 0:
        cards.insert(
            0,
            '<div class="empty-state"><h2>大脑里还没有内容</h2>'
            "<p>先完成采访，或在对话里整理素材、拆解对标，这里就会攒下你的记录。</p></div>",
        )
    body = (
        '<div class="wrap"><div class="head"><h1>我的大脑</h1><span class="crumb">素材、资料、对标与日志</span>'
        '<a class="btn primary" href="/brain">打开大脑星图 →</a></div>'
        f'<div class="next"><strong>长脑子：</strong>{_esc(growth.status_line(home).removeprefix("长脑子："))}'
        ' · <a href="/brain/growth">打开检查清单 →</a></div>'
        f'<div class="cards">{"".join(cards)}</div></div>'
    )
    return _shell("我的大脑 · MMB 工作台", body)


def _render_growth_legacy(home: Path) -> str:
    """大脑 → 持续成长：把后台补齐的账本、缺口、授权范围和一键运行摆给会员看。"""
    state = growth.describe(home)
    numbers_value = state.get("统计")
    numbers: dict[str, Any] = numbers_value if isinstance(numbers_value, dict) else {}
    cards = [
        ("项目", numbers.get("项目", 0), "从本地作品和 Codex 项目里持续归拢"),
        ("逐字稿", numbers.get("逐字稿", 0), "已经做过、写过的稿子会留在创作台"),
        ("知识关系", numbers.get("知识关系", 0), "原话、资料和成品之间能顺着关系找"),
        ("本体缺口", numbers.get("本体缺口", 0), "只补有材料依据的内容，其余等下一次对话确认"),
    ]
    cards_html = "".join(
        f'<section class="card"><h2><span>{_esc(title)}</span><span class="num">{int(value)}</span></h2>'
        f"<p>{_esc(note)}</p></section>"
        for title, value, note in cards
    )
    status_names = {"ok": "已完成", "skipped": "跳过", "failed": "待重试"}
    steps_html: list[str] = []
    steps_value = state.get("步骤")
    legacy_steps: dict[str, Any] = steps_value if isinstance(steps_value, dict) else {}
    for key in growth.STEP_ORDER:
        row_value = legacy_steps.get(key)
        row: dict[str, Any] = row_value if isinstance(row_value, dict) else {
            "状态": "等待",
            "说明": "还没到第一次运行。",
            "最近完成": "",
        }
        status = str(row.get("状态") or "等待")
        steps_html.append(
            '<div class="gr-step">'
            f'<div><strong>{_esc(growth.STEP_LABELS.get(key, key))}</strong>'
            f'<p>{_esc(row.get("说明") or "等待下一轮。")}</p></div>'
            f'<span class="gr-status {_esc(status)}">{_esc(status_names.get(status, "等待"))}</span>'
            "</div>"
        )
    jobs = [item for item in state.get("工作单", []) if isinstance(item, dict) and item.get("状态") == "待处理"]
    jobs_html = (
        '<div class="gr-list">'
        + "".join(
            f'<div><strong>{_esc(item.get("标题") or "待整理资料")}</strong>'
            f'<span>{_esc(item.get("来源") or "已授权来源")} · {_esc(item.get("说明") or "")}</span></div>'
            for item in jobs[:8]
        )
        + "</div>"
        if jobs
        else '<p class="none">没有等着下一次会话处理的资料。</p>'
    )
    connected = [item for item in state.get("已连接", []) if isinstance(item, dict)]
    connected_html = (
        '<div class="gr-list">'
        + "".join(
            f'<div><strong>{_esc(item.get("名称") or "已连接来源")}</strong>'
            f'<span>{_esc(item.get("类型") or "资料")} · 只读取这个目录里的新内容</span></div>'
            for item in connected
        )
        + "</div>"
        if connected
        else '<p class="none">还没有额外连接的飞书或微信导出目录。默认只扫描本机项目和 Codex 对话，不碰私聊。</p>'
    )
    limits_html = "".join(
        f'<div class="gr-limit"><strong>{_esc(item.get("名称") or "来源")} · {_esc(item.get("状态") or "未连接")}</strong>'
        f'<p>{_esc(item.get("说明") or "")}</p></div>'
        for item in state.get("未连接", [])
        if isinstance(item, dict)
    )
    scan_html = "".join(f"<li>{_esc(item)}</li>" for item in state.get("会扫描", []))
    history = [item for item in state.get("历史", []) if isinstance(item, dict)][:8]
    history_html = (
        '<div class="gr-list">'
        + "".join(
            f'<div><strong>{_esc(item.get("时间") or "")}</strong>'
            f'<span>{_esc(item.get("摘要") or "没有新变化")}</span></div>'
            for item in history
        )
        + "</div>"
        if history
        else '<p class="none">第一次补齐还没有完成。</p>'
    )
    style = """
<style>
.gr-head{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap}
.gr-head h1{margin:0}.gr-sub{color:var(--muted);margin:5px 0 0}
.gr-actions{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.gr-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin:18px 0}
.gr-step,.gr-limit,.gr-list>div{background:var(--card);border:1.5px solid var(--line-strong);border-radius:14px;padding:14px 16px;box-shadow:var(--shadow-hard)}
.gr-step{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin:8px 0}
.gr-step p,.gr-limit p,.gr-list span{display:block;color:var(--muted);font-size:13px;margin:4px 0 0}
.gr-status{font:600 12px var(--mono);border:1px solid var(--line-strong);border-radius:999px;padding:3px 9px;white-space:nowrap}
.gr-status.ok{color:var(--moss-deep);border-color:rgba(78,106,28,.45);background:rgba(78,106,28,.10)}
.gr-status.failed{color:#8b2d24;border-color:rgba(139,45,36,.4);background:rgba(139,45,36,.08)}
.gr-list{display:grid;gap:9px}.gr-list strong{display:block}
.gr-section{margin:24px 0}.gr-section h2{font-size:21px;margin:0 0 10px}
.gr-help{background:rgba(232,176,46,.12);border-left:4px solid var(--gold);padding:12px 15px;border-radius:0 12px 12px 0;color:var(--muted)}
</style>
"""
    body = (
        style
        + '<div class="wrap"><div class="gr-head"><div><div class="crumb">我的大脑 · 持续成长</div><h1>它会一直补齐</h1>'
        + f'<p class="gr-sub">{_esc(growth.status_line(home).removeprefix("持续成长："))}</p></div>'
        + '<div class="gr-actions"><span id="gr-msg" class="meta"></span>'
        + '<button class="btn primary" id="gr-run" type="button">现在补齐一轮</button></div></div>'
        + '<p class="gr-help">这里只查看已有结果。需要扫描或整理时，在 Agent 对话里调用 /mmb-zhangnaozi；网页不会启动后台任务。</p>'
        + f'<div class="gr-grid">{cards_html}</div>'
        + '<section class="gr-section"><h2>这一轮在补什么</h2>'
        + f'<div class="gr-list">{"".join(steps_html)}</div></section>'
        + f'<section class="gr-section"><h2>下一次会话接手（{len(jobs)}）</h2>{jobs_html}</section>'
        + f'<section class="gr-section"><h2>已经接上的来源</h2>{connected_html}'
        + f'<div class="gr-section"><h2>默认会看的地方</h2><ul>{scan_html}</ul></div></section>'
        + f'<section class="gr-section"><h2>还需要你授权的来源</h2><div class="gr-list">{limits_html}</div>'
        + '<p class="none">授权目录可用 <code>python3 -m mmb.growth connect &lt;目录&gt; --kind 飞书</code>（微信、聊天同理）。断开只停止以后读取，不删除已经进入大脑的记录。</p></section>'
        + f'<section class="gr-section"><h2>最近的补齐记录</h2>{history_html}</section></div>'
        + """<script>
const runButton=document.getElementById("gr-run"),message=document.getElementById("gr-msg");
runButton.addEventListener("click",()=>{message.textContent="请到 Agent 对话里使用 /mmb-zhangnaozi。";});
</script>"""
    )
    return _shell("持续成长 · MMB 工作台", body)


def render_growth(home: Path) -> str:
    """大脑 → 长脑子：一页只保留上次时间、检查清单和立即扫描按钮。"""
    state = growth.describe(home)
    steps_value = state.get("步骤")
    steps: dict[str, Any] = steps_value if isinstance(steps_value, dict) else {}
    status_names = {
        "ok": "已完成",
        "skipped": "暂不用补",
        "failed": "待重试",
        "waiting": "待检查",
    }
    rows: list[str] = []
    completed = 0
    for key in growth.STEP_ORDER:
        raw = steps.get(key)
        row: dict[str, Any] = raw if isinstance(raw, dict) else {}
        status = str(row.get("状态") or "waiting")
        if status == "ok":
            completed += 1
        symbol = {"ok": "✓", "failed": "!", "skipped": "–"}.get(status, "")
        when = str(row.get("最近完成") or "")
        detail = when
        if status == "failed":
            detail = str(row.get("说明") or "下一轮会自动重试")
        rows.append(
            f'<div class="brain-step {_esc(status)}">'
            f'<span class="brain-mark" aria-hidden="true">{_esc(symbol)}</span>'
            f'<div class="brain-step-copy"><strong>{_esc(growth.STEP_LABELS.get(key, key))}</strong>'
            f'<small>{_esc(detail)}</small></div>'
            f'<span class="brain-state">{_esc(status_names.get(status, "待检查"))}</span>'
            "</div>"
        )

    jobs = [
        item
        for item in state.get("工作单", [])
        if isinstance(item, dict) and item.get("状态") == "待处理"
    ]
    jobs_html = ""
    if jobs:
        job_rows = "".join(
            '<div class="brain-step waiting">'
            '<span class="brain-mark" aria-hidden="true"></span>'
            '<div class="brain-step-copy">'
            f'<strong>{_esc(item.get("标题") or "待整理资料")}</strong>'
            f'<small>来自 {_esc(item.get("来源") or "已授权来源")}，下次在 Agent 里接手</small>'
            "</div>"
            '<span class="brain-state">待接手</span>'
            "</div>"
            for item in jobs[:8]
        )
        jobs_html = (
            '<section class="brain-section">'
            f'<div class="brain-section-head"><h2>等 Agent 接手</h2><span>{len(jobs)} 项</span></div>'
            f'<div class="brain-steps">{job_rows}</div>'
            "</section>"
        )

    checks_value = state.get("来源检查")
    source_checks: dict[str, Any] = checks_value if isinstance(checks_value, dict) else {}
    source_rows = ""
    for name in ("电脑", "飞书", "微信"):
        check_value = source_checks.get(name)
        check_row: dict[str, Any] = check_value if isinstance(check_value, dict) else {}
        state_name = str(check_row.get("状态") or "未检查")
        note = str(check_row.get("说明") or "还没有做第一次检查。")
        source_rows += (
            f'<div class="brain-step{" ok" if state_name == "ok" else ""}">'
            f'<span class="brain-mark" aria-hidden="true">{"✓" if state_name == "ok" else ""}</span>'
            f'<div class="brain-step-copy"><strong>{_esc(name)}</strong><small>{_esc(note)}</small></div>'
            f'<span class="brain-state">{_esc("已检查" if state_name == "ok" else state_name)}</span>'
            "</div>"
        )
    sources_html = (
        '<section class="brain-section"><div class="brain-section-head">'
        '<h2>三个来源</h2><span>只读检查，不保存无关原文</span></div>'
        f'<div class="brain-steps">{source_rows}</div></section>'
    )

    candidates = growth.review_candidates(home)
    candidate_rows: list[str] = []
    for item in candidates[:20]:
        ident = str(item.get("编号") or "")
        checks = "".join(
            f'<small>链接：{_esc(link.get("标题") or link.get("title") or "链接")} · {_esc(link.get("状态") or "")}</small>'
            for link in item.get("链接", [])
            if isinstance(link, dict)
        )
        choice = '<span class="cand-wait">待 Agent 确认</span>'
        candidate_rows.append(
            '<div class="cand-row">'
            f'<div class="cand-copy"><strong>{_esc(item.get("标题") or "项目资料")}</strong>'
            f'<span>{_esc(item.get("来源") or "")} · {_esc(item.get("状态") or "")}</span>'
            f'<p>{_esc(item.get("摘要") or item.get("说明") or "")}</p>{checks}</div>'
            f"{choice}</div>"
        )
    candidates_html = (
        '<section class="brain-section"><div class="brain-section-head">'
        f'<h2>等你决定要不要进大脑</h2><span>{len(candidates)} 项</span></div>'
        '<p class="brain-privacy">这里只读显示通过相关性筛选并清除隐私后的项目摘要。银行卡、密码、手机号、证件、私人生活、照片和无关聊天不会出现；只有你在 Agent 对话里确认后才会写入。</p>'
        + (
            f'<div class="brain-steps">{"".join(candidate_rows)}</div>'
            if candidates
            else '<p class="brain-schedule">现在没有等待你确认的项目资料。</p>'
        )
        + "</section>"
    )

    revision = int(state.get("修订") or 0)
    running = bool(state.get("正在运行"))
    current_step = str(state.get("当前步骤") or "")
    last_complete = str(state.get("最近完成") or "")
    last_text = last_complete if last_complete else "还没有记录"
    last_result = str(state.get("最近结果") or "")
    route_note = (
        f"正在处理：{current_step or '正在启动'}"
        if running
        else (f"第 {revision} 轮" if revision else "尚未运行")
    )
    unfinished: list[str] = []
    for key in growth.STEP_ORDER:
        step_value = steps.get(key)
        if not isinstance(step_value, dict) or step_value.get("状态") != "ok":
            unfinished.append(growth.STEP_LABELS.get(key, key))
    pending_titles = [str(item.get("标题") or "待整理资料") for item in jobs[:5]]
    focus_parts: list[str] = []
    if unfinished:
        focus_parts.append("检查清单里还没完成的：" + "、".join(unfinished[:6]))
    if pending_titles:
        focus_parts.append("之前留给 Agent 接手的工作单：" + "、".join(pending_titles))
    focus_text = "；".join(focus_parts) or "检查是否有新增内容，并复核现有记录是否仍然准确"
    brain_prompt = (
        "请使用 mmb-zhangnaozi Skill 给 MMB 长脑子，全程由你在当前对话里执行。先查看工作台里的「长脑子」检查清单和大脑现状，运行统一入口扫描候选；扫描只更新候选，不能自动写成事实或洞察。"
        f"这一轮请重点处理：{focus_text}。"
        "请检查我电脑里已经授权的新内容，包括项目、Agent 对话、逐字稿、对标拆解、本体材料和扫描候选；"
        "你按含义整理事实、归并洞察、拆分、标任务或忽略。资料原文、取得时间、资料日期和出处不能编造，大脑不判断信息价值。"
        "不要读取私聊或未授权目录，不要修改原始文件，也不要在网页上填写或提交。完成后更新「长脑子」检查结果，"
        "告诉我这次新增了什么、哪些没有更新成功，以及下一次应该继续检查什么。"
    )
    style = """
<style>
.brain-page{max-width:840px;margin:0 auto;padding:34px 30px 64px}
.brain-head{display:flex;align-items:baseline;gap:12px;margin-bottom:20px}
.brain-head h1{font-family:var(--display);font-size:36px;line-height:1;margin:0}
.brain-head p{margin:0;color:var(--muted);font-size:13px}
.brain-scan{border:1px solid rgba(35,51,22,.17);border-radius:18px;background:#fffdf7;padding:22px 24px;box-shadow:0 12px 32px rgba(34,45,24,.07)}
.brain-scan-top{display:flex;align-items:center;justify-content:space-between;gap:20px}
.brain-last{min-width:0}
.brain-last span{display:block;color:var(--muted);font-size:11.5px;margin-bottom:4px}
.brain-last strong{display:block;font-family:var(--display);font-size:24px;line-height:1.15;color:#26371f}
.brain-last small{display:block;margin-top:5px;color:#7a8271;font-size:11.5px}
.brain-run{min-width:126px;border:0;border-radius:12px;padding:11px 16px;background:#2d4423;color:#fffaf0;font-weight:750;font-size:14px;cursor:pointer;box-shadow:none}
.brain-run:hover{background:#1f3318;transform:none}
.brain-run:disabled{cursor:wait;opacity:.72}
.brain-rule{height:1px;background:rgba(36,53,23,.10);margin:19px 0 13px}
.brain-schedule{margin:0;color:#6c7662;font-size:12px;line-height:1.65}
.brain-msg{min-height:18px;margin:8px 0 0;color:#58703f;font-size:12px}
.brain-section{margin-top:24px}
.brain-section-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 2px 8px}
.brain-section-head h2{font-size:16px;margin:0;color:#33462a}
.brain-section-head span{color:var(--muted);font-size:11.5px}
.brain-steps{border:1px solid rgba(35,51,22,.15);border-radius:16px;background:#fffdf7;overflow:hidden}
.brain-step{display:grid;grid-template-columns:24px minmax(0,1fr) auto;align-items:center;gap:10px;min-height:58px;padding:11px 16px;border-bottom:1px solid rgba(36,53,23,.09)}
.brain-step:last-child{border-bottom:0}
.brain-mark{display:grid;place-items:center;width:19px;height:19px;border:1.5px solid #c5ccbb;border-radius:50%;color:#fff;font-size:11px;font-weight:800;background:transparent}
.brain-step.ok .brain-mark{background:#55763c;border-color:#55763c}
.brain-step.failed .brain-mark{background:#a54d43;border-color:#a54d43}
.brain-step.skipped .brain-mark{background:#b8a168;border-color:#b8a168}
.brain-step-copy{min-width:0}
.brain-step-copy strong{display:block;font-size:13px;font-weight:650;color:#33412b}
.brain-step-copy small{display:block;margin-top:2px;color:#858c7d;font-size:10.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.brain-state{color:#7c8475;font-size:11px;white-space:nowrap}
.brain-step.ok .brain-state{color:#55733e}
.brain-step.failed .brain-state{color:#9d4037}
.brain-privacy{margin:0 2px 10px;color:#747d6c;font-size:12px;line-height:1.65}
.cand-row{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:14px;align-items:start;padding:15px 16px;border-bottom:1px solid rgba(36,53,23,.09)}
.cand-row:last-child{border-bottom:0}.cand-copy strong{display:block;font-size:14px;color:#33412b}
.cand-copy span,.cand-copy small{display:block;color:#858c7d;font-size:11px;margin-top:3px}
.cand-copy p{margin:6px 0;color:#4c5944;font-size:13px;line-height:1.6}
.cand-wait{font-size:12px;color:#9b6b25;white-space:nowrap}
@media(max-width:620px){
  .brain-page{padding:24px 16px 48px}
  .brain-head{display:block}
  .brain-head p{margin-top:8px}
  .brain-scan{padding:18px 16px}
  .brain-scan-top{align-items:flex-start}
  .brain-last strong{font-size:21px}
  .brain-run{min-width:112px;padding:10px 12px;font-size:13px}
  .brain-step{padding:11px 12px}
  .cand-row{grid-template-columns:1fr}.cand-check,.cand-wait{white-space:normal}
}
</style>
"""
    body = (
        style
        + '<div class="brain-page"><header class="brain-head"><h1>长脑子</h1>'
        "<p>检查哪些内容已经补进大脑，哪些还需要下一轮处理。</p></header>"
        '<section class="brain-scan">'
        '<div class="brain-scan-top"><div class="brain-last">'
        f"<span>上次长脑子</span><strong>{_esc(last_text)}</strong><small>{_esc(route_note)}</small>"
        f'</div><button class="brain-run" id="gr-run" type="button" '
        f'data-copy-prompt="{_esc(brain_prompt)}" data-label="立马长脑子" '
        f'>立马长脑子</button></div>'
        '<div class="brain-rule"></div>'
        '<p class="brain-schedule">这里只查看上一次整理结果。需要整理时，复制指令并交给 Agent 执行。</p>'
        f'<p class="brain-msg" id="gr-msg" role="status" aria-live="polite">{_esc(last_result)}</p>'
        "</section>"
        '<section class="brain-section"><div class="brain-section-head">'
        f'<h2>检查清单</h2><span>{completed} / {len(growth.STEP_ORDER)} 项已完成</span></div>'
        f'<div class="brain-steps">{"".join(rows)}</div></section>'
        f"{sources_html}{candidates_html}"
        f"{jobs_html}"
        "</div>"
    )
    script = """
(function(){
  const button=document.getElementById("gr-run");
  const message=document.getElementById("gr-msg");
  const runUrl="";
  const statusUrl="";
  const initial=Number(button.getAttribute("data-revision")||0);
  function fallbackCopy(text){
    const field=document.createElement("textarea");
    field.value=text;
    field.setAttribute("readonly","");
    field.style.position="fixed";
    field.style.left="-9999px";
    document.body.appendChild(field);
    field.select();
    let ok=false;
    try{ok=document.execCommand("copy");}catch(error){}
    field.remove();
    return ok;
  }
  function copyPrompt(){
    const text=button.getAttribute("data-copy-prompt")||"";
    button.disabled=false;
    if(fallbackCopy(text)){
      button.textContent="已复制 · 去 Agent 发送 ✓";
      message.textContent="指令已经复制。到 Agent 对话里粘贴发送即可。";
      setTimeout(function(){button.textContent="立马长脑子";},3600);
    }else{
      button.textContent="启动失败，再试一次";
      message.textContent="后台暂时没有启动，浏览器也没有允许复制。请稍后再试。";
    }
  }
  function poll(sawRunning,attempts){
    attempts=attempts||0;
    fetch(statusUrl,{cache:"no-store"}).then(function(response){
      if(!response.ok){throw new Error("status");}
      return response.json();
    }).then(function(data){
      if(data["正在运行"]){
        button.disabled=true;
        button.textContent="正在长脑子…";
        message.textContent="正在补齐："+(data["当前步骤"]||"检查已授权的新内容")+"…";
        setTimeout(function(){poll(true,attempts);},1400);
        return;
      }
      if(Number(data["修订"]||0)>initial||sawRunning){
        message.textContent=data["最近结果"]||"这一轮已经完成，正在刷新清单…";
        setTimeout(function(){location.reload();},700);
        return;
      }
      if(attempts<4){
        setTimeout(function(){poll(false,attempts+1);},1000);
        return;
      }
      button.disabled=false;
      button.textContent="立马长脑子";
      message.textContent=data["最近结果"]||"已检查，没有新的内容需要补。";
    }).catch(function(){copyPrompt();});
  }
  button.addEventListener("click",function(){
    if(!runUrl||!statusUrl){copyPrompt();return;}
    button.disabled=true;
    button.textContent="正在长脑子…";
    message.textContent="正在启动这一轮检查…";
    fetch(runUrl,{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"})
      .then(function(response){
        if(!response.ok){throw new Error("run");}
        return response.json();
      })
      .then(function(){setTimeout(function(){poll(false,0);},700);})
      .catch(function(){copyPrompt();});
  });
  if(button.getAttribute("data-running")==="1"){
    poll(true);
  }
})();
"""
    return _shell("长脑子 · MMB 工作台", body, script)


# ---- 我的大脑 → 素材库：列表、筛选、搜索与详情（只读、自包含、本机） ----


def sucai_identifier_ok(identifier: str) -> bool:
    """素材编号合不合规矩：一段以字母数字开头的安全名字，不带路径。"""
    return bool(SUCAI_IDENTIFIER.match(identifier))


def _image_data_url(path: Path) -> str:
    """把小预览图内联成 data: 地址；太大、认不得的格式或读不出来就返回空（列表用占位）。"""
    mime = SUCAI_IMAGE_TYPES.get(path.suffix.lower())
    if mime is None:
        return ""
    try:
        if not path.is_file() or path.stat().st_size > SUCAI_PREVIEW_LIMIT:
            return ""
        payload = path.read_bytes()
    except OSError:
        return ""
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def _preview_path(folder: Path, kind: str) -> Path | None:
    """一条素材的预览图：视频用联系单（没有就用第一帧），图片用缩略图；其余没有预览图。"""
    if kind == sucai.KIND_VIDEO:
        sheet = folder / sucai.SHEET_NAME
        try:
            if sheet.is_file():
                return sheet
        except OSError:
            return None
        frames = folder / sucai.FRAMES_DIR
        try:
            if not frames.is_dir():
                return None
            candidates = sorted(frames.glob("*.jpg"))
        except OSError:
            return None
        for frame in candidates:
            try:
                if frame.is_file():
                    return frame
            except OSError:
                continue
        return None
    if kind == sucai.KIND_IMAGE:
        thumbnail = folder / sucai.THUMBNAIL_NAME
        try:
            if thumbnail.is_file():
                return thumbnail
        except OSError:
            return None
    return None


def _asset_tags(page: Path) -> list[str]:
    """读一条素材的标签：既认 describe 写的引号逗号串，也认新约定的 JSON 数组。"""
    raw = brain.read_field(page, "标签")
    if raw is not None:
        return sucai.normalize_tags(raw)
    return sucai.normalize_tags(brain.read_list(page, "标签"))


def _page_sections(text: str) -> dict[str, list[str]]:
    """资产页正文的「## 小节」→ 行列表（去掉列表符号与占位行）；字段区与标题不算。"""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            current = line[3:].strip()
            sections.setdefault(current, [])
            continue
        if current is None or not line or line == "（还没有）":
            continue
        if line.startswith("- "):
            line = line[2:].strip()
        if line:
            sections.setdefault(current, []).append(line)
    return sections


def _date_part(value: str) -> str:
    match = re.match(r"^(\d{4}-\d{2}-\d{2})", value.strip())
    return match.group(1) if match else ""


def _asset_date(page: Path) -> str:
    """列表与日期筛选用的一天：优先拍摄时间，其次修改日期，再其次更新日期。"""
    for key in ("拍摄时间", "修改日期", "更新"):
        value = brain.read_field(page, key) or ""
        date = _date_part(value)
        if date:
            return date
    return ""


def _asset_spec(kind: str, page: Path) -> str:
    """一条素材的时长/尺寸/字数摘要。"""
    duration = (brain.read_field(page, "时长") or "").strip()
    if not duration:
        seconds = (brain.read_field(page, "时长秒") or "").strip()
        if seconds and seconds != "0.000":
            duration = f"{seconds} 秒"
    dimensions = (brain.read_field(page, "尺寸") or "").strip()
    chars = (brain.read_field(page, "字数") or "").strip()
    parts: list[str] = []
    if kind == sucai.KIND_VIDEO:
        if duration:
            parts.append(f"时长：{duration}")
        if dimensions:
            parts.append(f"尺寸：{dimensions}")
    elif kind == sucai.KIND_AUDIO:
        if duration:
            parts.append(f"时长：{duration}")
    elif kind == sucai.KIND_IMAGE:
        if dimensions:
            parts.append(f"尺寸：{dimensions}")
    elif kind == sucai.KIND_TEXT:
        if chars:
            parts.append(f"字数：{chars} 字")
    else:
        if duration:
            parts.append(f"时长：{duration}")
        if dimensions:
            parts.append(f"尺寸：{dimensions}")
    return " · ".join(parts) or "—"


def _load_asset(page: Path) -> SucaiAsset:
    """从一条素材的资产页与目录读出列表/详情要的只读快照。"""
    folder = page.parent
    identifier = folder.name
    try:
        text = page.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    sections = _page_sections(text)
    title = (brain.read_field(page, "标题") or "").strip()
    source = (brain.read_field(page, "原文件") or brain.read_field(page, "来源") or "").strip()
    if not title:
        title = Path(source).stem if source else identifier
    kind = (brain.read_field(page, "类型") or "").strip()
    if not kind and source:
        kind = sucai.kind_of(Path(source)) or ""
    if not kind:
        kind = "素材"
    description = (brain.read_field(page, "描述") or "").strip()
    if not description:
        description = " ".join(sections.get("描述", []))
    tags = _asset_tags(page)
    if not tags:
        tags = sucai.normalize_tags(sections.get("标签", []))
    preview_file = _preview_path(folder, kind)
    preview = _image_data_url(preview_file) if preview_file is not None else ""
    return SucaiAsset(
        identifier=identifier,
        title=title,
        kind=kind,
        source=source,
        date=_asset_date(page),
        spec=_asset_spec(kind, page),
        modified=brain.read_field(page, "修改日期") or "",
        shot_time=brain.read_field(page, "拍摄时间") or "",
        size=brain.read_field(page, "大小") or "",
        device=brain.read_field(page, "设备") or "",
        location=brain.read_field(page, "位置") or "",
        tags=tuple(tags),
        description=description,
        preview=preview,
    )


def _all_assets(home: Path) -> list[SucaiAsset]:
    """素材库里的全部素材：新的（显示的日期）在前。"""
    root = sucai.root(home)
    try:
        if not root.is_dir():
            return []
        pages = sorted(root.glob(f"*/{sucai.PAGE_NAME}"))
    except OSError:
        return []
    assets: list[SucaiAsset] = []
    for page in pages:
        if not sucai_identifier_ok(page.parent.name):
            continue
        try:
            if not page.is_file():
                continue
        except OSError:
            continue
        assets.append(_load_asset(page))
    assets.sort(key=lambda one: (one.date, one.identifier), reverse=True)
    return assets


def _option(value: str, label: str, current: str) -> str:
    selected = " selected" if value == current else ""
    return f'<option value="{_esc(value)}"{selected}>{_esc(brainview.display_text(label))}</option>'


def _asset_card(asset: SucaiAsset) -> str:
    detail = "/brain/sucai/" + brainview.encode_path(asset.identifier)
    filename = Path(asset.source).name if asset.source else ""
    shown_title = brainview.display_text(asset.title)
    shown_kind = brainview.display_text(asset.kind)
    shown_spec = brainview.display_text(asset.spec)
    shown_description = brainview.display_text(asset.description)
    shown_filename = brainview.display_text(filename)
    if asset.preview:
        thumb = f'<img src="{asset.preview}" alt="{_esc(shown_title)} 缩略图" loading="lazy">'
    else:
        glyph = shown_kind[:1] if shown_kind else "材"
        thumb = f'<span class="ph">{_esc(glyph)}</span>'
    tags_html = (
        "".join(f'<span class="tag">{_esc(brainview.display_text(tag))}</span>' for tag in asset.tags)
        if asset.tags
        else '<span class="none">（还没有标签）</span>'
    )
    desc_html = _esc(shown_description) if shown_description else '<span class="none">（还没有描述）</span>'
    file_html = f'<p class="file">{_esc(shown_filename)}</p>' if shown_filename else ""
    matched_html = f'<p class="hit">命中：{_esc("、".join(asset.matched))}</p>' if asset.matched else ""
    return (
        f'<article class="asset" data-kind="{_esc(asset.kind)}" data-date="{_esc(asset.date)}" '
        f'data-id="{_esc(asset.identifier)}">'
        f'<a class="thumb" href="{_esc(detail)}" aria-label="{_esc(shown_title)}">{thumb}</a>'
        '<div class="info">'
        f'<h3><a href="{_esc(detail)}">{_esc(shown_title)}</a></h3>'
        f'<p class="meta"><span class="badge">{_esc(shown_kind)}</span><span>{_esc(shown_spec)}</span>'
        f'<span>日期：{_esc(asset.date or "—")}</span></p>'
        f"{file_html}"
        f'<p class="tags">{tags_html}</p>'
        f'<p class="desc">{desc_html}</p>'
        f"{matched_html}"
        "</div></article>"
    )


def render_sucai(home: Path, query: str = "", kind: str = "", tag: str = "", date: str = "") -> str:
    """「我的大脑 → 素材库」列表页：缩略图/列表、按类型/标签/日期筛、按文字搜（走素材库 search）。"""
    needle = query.strip()
    kind_filter = kind.strip()
    tag_filter = tag.strip()
    date_filter = date.strip()
    all_assets = _all_assets(home)
    if not all_assets:
        body = (
            '<div class="wrap"><div class="head"><h1>素材库</h1>'
            '<span class="crumb"><a class="btn" href="/brain">返回我的大脑</a></span></div>'
            '<p class="empty">还没有素材，说『整理我的素材』就能建。</p></div>'
        )
        return _shell("素材库 · MMB 工作台", body)
    shown = list(all_assets)
    hits: list[sucai.Hit] = []
    if needle:
        hits = sucai.search(home, needle)
        matched_by_id = {hit.identifier: tuple(hit.matched) for hit in hits}
        shown = [
            replace(asset, matched=matched_by_id[asset.identifier])
            for asset in shown
            if asset.identifier in matched_by_id
        ]
    if kind_filter:
        shown = [asset for asset in shown if asset.kind == kind_filter]
    if tag_filter:
        shown = [asset for asset in shown if tag_filter in asset.tags]
    if date_filter:
        shown = [asset for asset in shown if asset.date == date_filter]

    kind_options = list(SUCAI_KINDS)
    for asset in all_assets:
        if asset.kind and asset.kind not in kind_options:
            kind_options.append(asset.kind)
    if kind_filter and kind_filter not in kind_options:
        kind_options.append(kind_filter)
    tag_options = sorted({one for asset in all_assets for one in asset.tags})
    if tag_filter and tag_filter not in tag_options:
        tag_options.append(tag_filter)
    date_options = sorted({asset.date for asset in all_assets if asset.date}, reverse=True)
    if date_filter and date_filter not in date_options:
        date_options.insert(0, date_filter)
    kinds_html = _option("", "全部类型", kind_filter) + "".join(
        _option(one, one, kind_filter) for one in kind_options
    )
    tags_html = _option("", "全部标签", tag_filter) + "".join(
        _option(one, one, tag_filter) for one in tag_options
    )
    dates_html = _option("", "全部日期", date_filter) + "".join(
        _option(one, one, date_filter) for one in date_options
    )

    filters_active = bool(needle or kind_filter or tag_filter or date_filter)
    stats = (
        f"显示 {len(shown)} / {len(all_assets)} 条素材。"
        if filters_active
        else f"共 {len(all_assets)} 条素材。"
    )
    if needle:
        stats += f" 搜索「{needle}」命中 {len(hits)} 条（在标签、描述、转写与正文里找）。"
    clear_link = '<a class="btn" href="/brain/sucai">清除筛选</a>' if filters_active else ""
    form_html = (
        '<form class="tools" id="sucai-form" method="get" action="/brain/sucai">'
        f'<input id="q" name="q" type="search" value="{_esc(needle)}" '
        'placeholder="搜标签、描述或转写台词，例如：早餐" aria-label="搜索素材">'
        f'<label>类型 <select id="kind" name="kind" data-filter="kind">{kinds_html}</select></label>'
        f'<label>标签 <select id="tag" name="tag" data-filter="tag">{tags_html}</select></label>'
        f'<label>日期 <select id="date" name="date" data-filter="date">{dates_html}</select></label>'
        '<button type="submit">搜索</button>'
        '<button type="button" id="view-grid" aria-pressed="true">缩略图</button>'
        '<button type="button" id="view-list" aria-pressed="false">列表</button>'
        f"{clear_link}</form>"
    )
    if shown:
        cards = "".join(_asset_card(asset) for asset in shown)
        assets_html = f'<div class="assets grid" id="assets">{cards}</div>'
        empty_html = ""
    else:
        assets_html = '<div class="assets grid" id="assets"></div>'
        if needle:
            empty_text = f"没有找到和「{_esc(needle)}」匹配的素材。换一个词，或点「清除筛选」。"
        else:
            empty_text = "没有符合条件的素材。换一个筛选条件，或点「清除筛选」。"
        empty_html = f'<p class="empty" id="no-match">{empty_text}</p>'
    body = (
        '<div class="wrap"><div class="head"><h1>素材库</h1>'
        '<span class="crumb"><a class="btn" href="/brain">返回我的大脑</a> · 大脑记录</span></div>'
        f'<p class="stats">{_esc(stats)}</p>'
        f"{form_html}{assets_html}{empty_html}</div>"
    )
    return _shell("素材库 · MMB 工作台", body, SUCAI_SCRIPT)


def _transcript_text(folder: Path) -> str:
    """读一条音视频资产目录里的转写正文；没有或读不出来返回空。"""
    path = folder / sucai.TRANSCRIPT_NAME
    try:
        if not path.is_file():
            return ""
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return sucai.transcript_text(cast(dict[str, Any], data))


def _text_file_text(folder: Path) -> str:
    path = folder / sucai.TEXT_NAME
    try:
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return ""


def _prose(lines: Sequence[str], empty_text: str) -> str:
    cleaned = [brainview.display_text(line) for line in lines if line.strip()]
    if not cleaned:
        return f'<p class="none">{_esc(empty_text)}</p>'
    return "".join(f"<p>{_esc(line)}</p>" for line in cleaned)


def render_sucai_detail(home: Path, identifier: str) -> str:
    """一条素材的详情页：描述、标签、画面描述、转写/正文与原文件路径。只读、全部转义。"""
    if not sucai_identifier_ok(identifier):
        raise SucaiNotFound(f"素材库里没有编号「{identifier}」的素材。")
    root = sucai.root(home)
    folder = root / identifier
    page_path = folder / sucai.PAGE_NAME
    try:
        resolved_root = root.resolve()
        resolved = page_path.resolve()
        if not page_path.is_file() or not resolved.is_relative_to(resolved_root):
            raise SucaiNotFound(f"素材库里没有编号「{identifier}」的素材。")
    except OSError as error:
        raise SucaiNotFound(f"素材库里没有编号「{identifier}」的素材。") from error
    asset = _load_asset(page_path)
    try:
        text = resolved.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""
    sections = _page_sections(text)

    desc_field = (brain.read_field(page_path, "描述") or "").strip()
    description_lines = desc_field.splitlines() if desc_field else sections.get("描述", [])
    scene_lines = sections.get("画面描述", [])
    transcript_lines = sections.get("转写正文", [])
    if not transcript_lines and asset.kind in (sucai.KIND_VIDEO, sucai.KIND_AUDIO):
        transcript_text = _transcript_text(folder)
        if transcript_text:
            transcript_lines = transcript_text.splitlines()
    text_lines = sections.get("正文", [])
    if not text_lines and asset.kind == sucai.KIND_TEXT:
        text_content = _text_file_text(folder)
        if text_content:
            text_lines = text_content.splitlines()

    tags_html = (
        "".join(f'<span class="tag">{_esc(brainview.display_text(tag))}</span>' for tag in asset.tags)
        if asset.tags
        else '<span class="none">（还没有标签）</span>'
    )
    info_rows: list[tuple[str, str]] = []
    if asset.size:
        info_rows.append(("大小", asset.size))
    if asset.shot_time:
        info_rows.append(("拍摄时间", asset.shot_time))
    if asset.device:
        info_rows.append(("设备", asset.device))
    if asset.location:
        info_rows.append(("位置", asset.location))
    if asset.modified:
        info_rows.append(("修改日期", asset.modified))
    summary = brainview.display_text(brain.read_field(page_path, "摘要") or "")
    if summary:
        info_rows.append(("摘要", summary))
    updated = brain.read_field(page_path, "更新") or ""
    if updated:
        info_rows.append(("更新", updated))
    field_parts = [
        f"<div><dt>类型</dt><dd>{_esc(brainview.display_text(asset.kind))}</dd></div>",
        f"<div><dt>时长/尺寸</dt><dd>{_esc(brainview.display_text(asset.spec))}</dd></div>",
        f"<div><dt>日期</dt><dd>{_esc(asset.date or '—')}</dd></div>",
        f'<div><dt>原素材</dt><dd><code class="path">{_esc(brainview.display_text(asset.source or "（未知）"))}</code></dd></div>',
        f'<div><dt>标签</dt><dd class="tags">{tags_html}</dd></div>',
    ]
    field_parts += [f"<div><dt>{_esc(key)}</dt><dd>{_esc(value)}</dd></div>" for key, value in info_rows]
    fields_html = '<dl class="fields">' + "".join(field_parts) + "</dl>"

    blocks = [
        '<section class="detail-block"><h2>描述</h2>'
        + _prose(description_lines, "（还没有描述）")
        + "</section>"
    ]
    if asset.kind in (sucai.KIND_VIDEO, sucai.KIND_IMAGE) or scene_lines:
        blocks.append(
            '<section class="detail-block"><h2>画面描述</h2>'
            + _prose(scene_lines, "（还没有画面描述）")
            + "</section>"
        )
    if asset.kind in (sucai.KIND_VIDEO, sucai.KIND_AUDIO) or transcript_lines:
        blocks.append(
            '<section class="detail-block"><h2>转写</h2>'
            + _prose(transcript_lines, "（没有转写文字）")
            + "</section>"
        )
    if asset.kind == sucai.KIND_TEXT or text_lines:
        blocks.append(
            '<section class="detail-block"><h2>正文</h2>'
            + _prose(text_lines, "（空文件）")
            + "</section>"
        )
    timeline_lines = sections.get("时间线", [])
    if timeline_lines:
        timeline_items = "".join(f"<li>{_esc(entry)}</li>" for entry in timeline_lines)
        blocks.append(
            f'<section class="detail-block"><h2>时间线</h2><ul>{timeline_items}</ul></section>'
        )
    preview_html = (
        f'<div class="detail-preview"><img src="{asset.preview}" alt="{_esc(brainview.display_text(asset.title))} 预览"></div>'
        if asset.preview
        else ""
    )
    original_link = "/brain/page/sucai/" + brainview.encode_path(asset.identifier) + "/main.md"
    shown_title = brainview.display_text(asset.title)
    body = (
        '<div class="wrap"><div class="head">'
        f"<h1>{_esc(shown_title)}</h1>"
        '<span class="crumb"><a class="btn" href="/brain/sucai">返回素材库</a> '
        f'<a class="btn" href="{_esc(original_link)}">打开记录</a></span></div>'
        f'<p class="stats">{_esc(brainview.display_text(asset.kind))} · {_esc(brainview.display_text(asset.spec))} · 日期：{_esc(asset.date or "—")}</p>'
        f"{preview_html}{fields_html}"
        + "".join(blocks)
        + "</div>"
    )
    return _shell(f"{shown_title} · 素材库", body)


# ---- 出错时的正式页面：400 / 403 / 404 / 500 ----


ERROR_TITLES: dict[int, str] = {
    400: "地址不对",
    403: "这里不能打开",
    404: "没有找到内容",
    500: "暂时打不开",
}


def render_error(status: int, message: str) -> str:
    """服务端出错时的正式页面：说清怎么了，并给一个回工作台的入口。只读、自包含。"""
    title = ERROR_TITLES.get(status, "暂时打不开")
    body = (
        '<div class="wrap"><section class="error-page">'
        '<p class="eyebrow">工作台</p>'
        f"<h1>{_esc(title)}</h1>"
        f'<p class="error-msg">{_esc(message or "请从工作台菜单重新进入。")}</p>'
        '<p><a class="btn" href="/">回到工作台</a></p>'
        "</section></div>"
    )
    return _shell(f"{title} · 工作台", body)
