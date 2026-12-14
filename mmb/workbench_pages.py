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

from . import brain, brainview, sucai, xiangmu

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
EXTRA_STYLE = """.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin:0 0 18px}
.card{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card h2{margin:0 0 6px;font-size:16px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.card .num{color:var(--accent);font-weight:700;font-size:14px;white-space:nowrap}
.card p{margin:.3em 0;color:var(--muted);font-size:13.5px}
.card .btn{font-size:12px}
.next{background:var(--paper);border:1px solid var(--accent);border-left:4px solid var(--accent);border-radius:8px;padding:12px 16px;margin:0 0 18px;font-size:15px}
.next strong{color:var(--accent)}
.stage{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:12px 18px;margin:0 0 12px}
.stage.now{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}
.stage.wait{opacity:.82}
.stage-head{display:flex;align-items:center;gap:10px;margin-bottom:6px}
.stage-head h2{margin:0;font-size:16px}
.stage-head .badge{font-size:12px;border:1px solid var(--line);border-radius:999px;padding:0 8px;color:var(--muted)}
.stage.now .badge{color:var(--accent);border-color:var(--accent)}
.stage ul{margin:.2em 0;padding-left:1.3em}
.stage li{margin:.25em 0}
.meta{color:var(--muted);font-size:13px}
.none{color:var(--muted);font-size:13.5px;margin:.3em 0}
.section-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.section-head h2{margin:0;font-size:17px}
.block{margin-bottom:18px}
.head .btn{margin-right:6px}
"""

# 素材库页的样式与脚本（在 brainview.STYLE 与 EXTRA_STYLE 之后叠加）。
SUCAI_STYLE = """.tools label{font-size:13px;color:var(--muted);display:inline-flex;align-items:center;gap:4px}
.assets{display:grid;gap:14px}
.assets.grid{grid-template-columns:repeat(auto-fill,minmax(230px,1fr))}
.assets.list{grid-template-columns:1fr}
.asset{background:var(--paper);border:1px solid var(--line);border-radius:10px;overflow:hidden;display:flex;flex-direction:column;min-width:0}
.assets.list .asset{flex-direction:row}
.thumb{display:flex;align-items:center;justify-content:center;background:var(--soft);overflow:hidden;text-decoration:none;min-height:120px}
.assets.grid .thumb{height:160px}
.assets.list .thumb{width:150px;flex:none;min-height:110px}
.thumb img{width:100%;height:100%;object-fit:contain;display:block}
.thumb .ph{font-size:22px;color:var(--muted);font-weight:700}
.asset .info{padding:10px 12px;min-width:0}
.asset h3{margin:0 0 4px;font-size:15px}
.asset h3 a{color:var(--ink);text-decoration:none}
.asset h3 a:hover{text-decoration:underline}
.asset .meta{margin:0 0 4px;font-size:12.5px;color:var(--muted);display:flex;flex-wrap:wrap;gap:4px 8px;align-items:center}
.asset .badge{font-size:12px;border:1px solid var(--accent);color:var(--accent);border-radius:999px;padding:0 7px}
.asset .file{margin:0 0 4px;font-size:12.5px;color:var(--muted);word-break:break-all}
.asset .tags{margin:0 0 4px}
.tag{display:inline-block;font-size:12px;border:1px solid var(--line);border-radius:999px;padding:0 8px;margin:0 4px 4px 0;background:var(--soft)}
.asset .desc{margin:0;font-size:13.5px}
.asset .hit{margin:4px 0 0;font-size:12px;color:var(--accent)}
.detail-preview{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:8px;margin:0 0 16px;text-align:center}
.detail-preview img{max-width:100%;max-height:420px;display:inline-block}
.detail-block{background:var(--paper);border:1px solid var(--line);border-radius:10px;padding:14px 18px;margin:0 0 14px}
.detail-block h2{margin:0 0 8px;font-size:16px}
.detail-block p{margin:.35em 0;white-space:pre-wrap;word-break:break-word}
.detail-block ul{margin:.2em 0;padding-left:1.4em}
.path{font:13px/1.6 ui-monospace,SFMono-Regular,Consolas,monospace;background:var(--soft);padding:2px 6px;border-radius:4px;word-break:break-all}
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
        f"<style>{brainview.STYLE}{EXTRA_STYLE}{SUCAI_STYLE}</style>",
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
        kind = artifact.kind or ("大脑页" if artifact.source == "大脑" else "交付物")
        note = " · ".join(part for part in (artifact.stage, kind, artifact.date) if part)
        items.append(
            {
                "标题": artifact.title,
                "说明": note,
                "地址": address,
                "阶段": artifact.stage,
                "类型": artifact.kind,
                "来源": artifact.source,
                "日期": artifact.date,
            }
        )
    return items


def menu_blocks(home: Path, grouped: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """左菜单固定的四块：项目 / 关于我 / 我的大脑 / 全部产物（折叠）。"""
    project_items: list[dict[str, Any]] = [
        {"标题": "项目列表", "说明": "全部项目", "地址": "/projects"},
    ]
    for project in _projects(home):
        note = " · ".join(part for part in (project.stage, project.updated) if part)
        project_items.append(
            {
                "标题": project.title,
                "说明": note,
                "地址": project_address(project.serial),
                "编号": project.serial,
                "阶段": project.stage,
                "更新": project.updated,
            }
        )

    about_items: list[dict[str, Any]] = [
        {
            "标题": "关于我",
            "说明": "画像 · 我的生意 · 我的品味 · 账号档案",
            "地址": "/about",
        }
    ]

    brain_items: list[dict[str, Any]] = [
        {"标题": "总览", "说明": "我的大脑总览", "地址": "/brain"},
    ]
    for title, description, address in BRAIN_CATEGORIES:
        count = brain_category_count(home, title)
        brain_items.append(
            {
                "标题": title,
                "说明": f"{count} 条 · {description}",
                "地址": address,
                "条数": count,
            }
        )

    return [
        {"名称": "项目", "项": project_items},
        {"名称": "关于我", "项": about_items},
        {"名称": "我的大脑", "项": brain_items},
        {
            "名称": "全部产物",
            "折叠": True,
            "组": grouped,
            "未归类": unclassified_items(home),
        },
    ]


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
                f'<td class="title"><a href="{_esc(project_address(project.serial))}">{_esc(project.title)}</a>'
                f'<span class="sum">编号 {_esc(project.serial)}</span></td>'
                f"<td>{_esc(project.stage)}</td>"
                f"<td>{_esc(updated or '—')}</td>"
                "</tr>"
            )
        table = (
            '<table><thead><tr><th>标题</th><th>阶段</th><th>更新日期</th></tr></thead><tbody>'
            + "".join(rows)
            + "</tbody></table>"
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

    meta_parts = [f"编号 {project.serial}", f"阶段 {project.stage}"]
    if project.platform:
        meta_parts.append(f"平台 {project.platform}")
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
                kind = artifact.kind or ("大脑页" if artifact.source == "大脑" else "交付物")
                detail = " · ".join(part for part in (kind, artifact.date) if part)
                title_html = _esc(artifact.title)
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
        timeline_items = "".join(f"<li>{_esc(entry)}</li>" for entry in project.timeline)
        timeline_block = f'<section class="timeline"><h2>时间线</h2><ul>{timeline_items}</ul></section>'

    original_link = f'/brain/page/xiangmu/{brainview.encode_path(project.serial)}.md'
    body = (
        '<div class="wrap"><div class="head">'
        f'<h1>{_esc(project.title)}</h1>'
        f'<span class="crumb"><a class="btn" href="/projects">返回项目列表</a>'
        f'<a class="btn" href="{_esc(original_link)}">项目原页</a></span></div>'
        f'<p class="stats">{_esc(" · ".join(meta_parts))}</p>'
        f'<div class="next">{_esc(_next_step_hint(project, grouped))}</div>'
        + "".join(stage_blocks)
        + timeline_block
        + "</div>"
    )
    return _shell(f"{project.title} · 项目", body)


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


def render_about(home: Path) -> str:
    """「关于我」汇总页：画像、我的生意、我的品味、账号档案四块拼一页，每块可点开原页。"""
    blocks: list[str] = []
    for name, relative, address in ABOUT_PAGES:
        page = _read_about_page(home, relative)
        path_label = f"brain/{relative}"
        if page is None:
            content = '<p class="none">还没有这一页。完成采访后，这里会出现。</p>'
            link = ""
        else:
            body_text = str(page.get("正文", "")).strip()
            if len(body_text) > ABOUT_EXCERPT_LIMIT:
                body_text = body_text[:ABOUT_EXCERPT_LIMIT].rstrip() + "\n…（已截短，全文点开原页看）"
            if body_text:
                content = f"<article>{brainview.markdown(body_text)}</article>"
            else:
                content = '<p class="none">（这一页还没有正文，点开原页看看。）</p>'
            link = f'<a class="btn" href="{_esc(address)}">打开原页</a>'
        blocks.append(
            '<section class="card about-block">'
            f'<div class="section-head"><h2>{_esc(name)}</h2>{link}</div>'
            f'<p class="meta"><code>{_esc(path_label)}</code></p>'
            f"{content}</section>"
        )
    body = (
        '<div class="wrap"><div class="head"><h1>关于我</h1><span class="crumb">画像 · 我的生意 · 我的品味 · 账号档案</span></div>'
        + "".join(blocks)
        + "</div>"
    )
    return _shell("关于我 · MMB 工作台", body)


# ---- 我的大脑总览页与素材库页 ----


def render_brain(home: Path) -> str:
    """「我的大脑」总览页：素材库、知道的事、对标库、工作日志，各带条数与入口。"""
    cards: list[str] = []
    for title, description, address in BRAIN_CATEGORIES:
        count = brain_category_count(home, title)
        action = "打开素材库" if title == "素材库" else f"查看{title}"
        cards.append(
            '<section class="card">'
            f'<h2><a href="{_esc(address)}">{_esc(title)}</a><span class="num">{count} 条</span></h2>'
            f"<p>{_esc(description)}</p>"
            f'<p><a class="btn" href="{_esc(address)}">{_esc(action)}</a></p>'
            "</section>"
        )
    body = (
        '<div class="wrap"><div class="head"><h1>我的大脑</h1><span class="crumb">~/.mmb/brain/</span></div>'
        f'<div class="cards">{"".join(cards)}</div></div>'
    )
    return _shell("我的大脑 · MMB 工作台", body)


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
    return f'<option value="{_esc(value)}"{selected}>{_esc(label)}</option>'


def _asset_card(asset: SucaiAsset) -> str:
    detail = "/brain/sucai/" + brainview.encode_path(asset.identifier)
    filename = Path(asset.source).name if asset.source else ""
    if asset.preview:
        thumb = f'<img src="{asset.preview}" alt="{_esc(asset.title)} 缩略图" loading="lazy">'
    else:
        glyph = asset.kind[:1] if asset.kind else "材"
        thumb = f'<span class="ph">{_esc(glyph)}</span>'
    tags_html = (
        "".join(f'<span class="tag">{_esc(tag)}</span>' for tag in asset.tags)
        if asset.tags
        else '<span class="none">（还没有标签）</span>'
    )
    desc_html = _esc(asset.description) if asset.description else '<span class="none">（还没有描述）</span>'
    file_html = f'<p class="file">{_esc(filename)}</p>' if filename else ""
    matched_html = f'<p class="hit">命中：{_esc("、".join(asset.matched))}</p>' if asset.matched else ""
    return (
        f'<article class="asset" data-kind="{_esc(asset.kind)}" data-date="{_esc(asset.date)}" '
        f'data-id="{_esc(asset.identifier)}">'
        f'<a class="thumb" href="{_esc(detail)}" aria-label="{_esc(asset.title)}">{thumb}</a>'
        '<div class="info">'
        f'<h3><a href="{_esc(detail)}">{_esc(asset.title)}</a></h3>'
        f'<p class="meta"><span class="badge">{_esc(asset.kind)}</span><span>{_esc(asset.spec)}</span>'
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
        '<span class="crumb"><a class="btn" href="/brain">返回我的大脑</a> · 大脑记录 / sucai</span></div>'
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
    cleaned = [line for line in lines if line.strip()]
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
        "".join(f'<span class="tag">{_esc(tag)}</span>' for tag in asset.tags)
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
    summary = brain.read_field(page_path, "摘要") or ""
    if summary:
        info_rows.append(("摘要", summary))
    updated = brain.read_field(page_path, "更新") or ""
    if updated:
        info_rows.append(("更新", updated))
    field_parts = [
        f"<div><dt>类型</dt><dd>{_esc(asset.kind)}</dd></div>",
        f"<div><dt>时长/尺寸</dt><dd>{_esc(asset.spec)}</dd></div>",
        f"<div><dt>日期</dt><dd>{_esc(asset.date or '—')}</dd></div>",
        f'<div><dt>原文件路径</dt><dd><code class="path">{_esc(asset.source or "（未知）")}</code></dd></div>',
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
        f'<div class="detail-preview"><img src="{asset.preview}" alt="{_esc(asset.title)} 预览"></div>'
        if asset.preview
        else ""
    )
    original_link = "/brain/page/sucai/" + brainview.encode_path(asset.identifier) + "/main.md"
    body = (
        '<div class="wrap"><div class="head">'
        f"<h1>{_esc(asset.title)}</h1>"
        '<span class="crumb"><a class="btn" href="/brain/sucai">返回素材库</a> '
        f'<a class="btn" href="{_esc(original_link)}">素材原页</a></span></div>'
        f'<p class="stats">{_esc(asset.kind)} · {_esc(asset.spec)} · 日期：{_esc(asset.date or "—")}</p>'
        f"{preview_html}{fields_html}"
        + "".join(blocks)
        + "</div>"
    )
    return _shell(f"{asset.title} · 素材库", body)
