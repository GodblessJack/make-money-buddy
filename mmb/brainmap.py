"""大脑星图：从会员家目录下真实的大脑页面与素材库构建图数据，渲染自包含的星图页。

服务端只做取数与拼页：节点来自 ``~/.mmb/brain/`` 的 Markdown 页面（项目、素材、资料、对标、洞察、
选题、逐字稿、内容记录），连线来自统一关联字段、项目字段与各域里的相互引用；素材节点带真实缩略图、
时长/尺寸与口播文字摘要。页面内联样式，图库从工作台同源白名单加载，不请求外网；浏览器不支持 WebGL
时自动降级为 Canvas 2D 力导向图。只读、不持有状态。

只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import base64
import html
import json
import re
from pathlib import Path
from typing import Any

from . import brain, brainview, knowledge, sucai, theme, xiangmu

# 星图里的分类：颜色与原型设计系统一致。
DOMAINS: dict[str, dict[str, str]] = {
    "xiangmu": {"name": "项目", "color": "#F4EFDF", "dim": "rgba(244,239,223,.24)"},
    "gainian": {"name": "知识节点", "color": "#FFD76A", "dim": "rgba(255,215,106,.24)"},
    "sucai": {"name": "素材库", "color": "#8CB53F", "dim": "rgba(120,145,68,.20)"},
    "ziliao": {"name": "知道的事", "color": "#F2C445", "dim": "rgba(170,140,60,.20)"},
    "duibiao": {"name": "对标库", "color": "#F07A4B", "dim": "rgba(170,90,55,.20)"},
    "dongcha": {"name": "我的洞察", "color": "#4FC1B5", "dim": "rgba(70,140,133,.22)"},
    "xuanti": {"name": "选题", "color": "#D9C56B", "dim": "rgba(150,140,80,.18)"},
    "zhuizigao": {"name": "逐字稿", "color": "#B8C98E", "dim": "rgba(130,145,105,.18)"},
    "shipin": {"name": "内容记录", "color": "#E39A66", "dim": "rgba(160,115,80,.18)"},
    "core": {"name": "中心", "color": "#FFF3CE", "dim": "rgba(242,196,69,.24)"},
}

# 星图上的分类顺序：项目在前，其余按页面上的图例顺序。
DOMAIN_ORDER: tuple[str, ...] = ("xiangmu", "gainian", "sucai", "ziliao", "duibiao", "dongcha", "xuanti", "zhuizigao", "shipin")

# 筛选：与子菜单同名的四个分类 + 全部。
SUB_FILTERS: tuple[str, ...] = ("gainian", "sucai", "ziliao", "duibiao", "dongcha")
FILTER_NAMES: dict[str, str] = {
    "all": "全部",
    "gainian": "知识节点",
    "sucai": "素材库",
    "ziliao": "知道的事",
    "duibiao": "对标库",
    "dongcha": "我的洞察",
}
FILTER_COLORS: dict[str, str] = {
    "all": "#F4EFDF",
    "gainian": "#FFD76A",
    "sucai": "#8CB53F",
    "ziliao": "#F2C445",
    "duibiao": "#F07A4B",
    "dongcha": "#4FC1B5",
}

# 大脑里上图的分类（本体两页、账号档案、日志与反馈不进星图）。
PAGE_DOMAINS: tuple[str, ...] = ("gainian", "ziliao", "duibiao", "dongcha", "xuanti", "zhuizigao", "shipin")

# 素材编号：与工作台素材库页同一套规矩。
SAFE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

# 内联的素材缩略图不超过这么大；更大的只摆文字卡，避免一页被几百张图撑爆。
PREVIEW_LIMIT = 300 * 1024

IMAGE_TYPES: dict[str, str] = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

# 面板里不直接摆出来的内部栏目。
SKIP_EXTRA_KEYS: frozenset[str] = frozenset(("页面", "编号", "占位", "主页"))


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _clip(text: object, limit: int = 90) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[:limit].rstrip() + "…"


def _normalize_ref(value: str) -> str:
    """把关联里写的路径统一成相对 ~/.mmb/brain/ 的样子。"""
    text = value.strip().strip('"').strip("'")
    for prefix in ("~/.mmb/", ".mmb/", "./"):
        if text.startswith(prefix):
            text = text[len(prefix) :]
    if text.startswith("brain/"):
        text = text[len("brain/") :]
    return text.lstrip("/").replace("\\", "/")


def _split_refs(value: object) -> list[str]:
    if not isinstance(value, str) or not value.strip():
        return []
    return [part.strip() for part in re.split(r"[；;\n]+", value) if part.strip()]


def _tags_of(path: Path, record: dict[str, Any]) -> list[str]:
    tags: list[str] = []
    try:
        tags = [str(item).strip() for item in brain.read_list(path, "标签") if str(item).strip()]
    except (OSError, brain.BrainError):
        tags = []
    if not tags:
        raw = str(record.get("标签") or "")
        tags = [part.strip() for part in re.split(r"[、,，]+", raw) if part.strip()]
    clean: list[str] = []
    for tag in tags:
        text = " ".join(tag.split())
        if text and text not in clean:
            clean.append(text)
    return clean[:12]


def _read_brain_page(home: Path, domain: str, relpath: str) -> dict[str, Any] | None:
    try:
        return brainview.read_page(home, domain, relpath)
    except brainview.BrainViewError:
        return None


def _summary_of(body: str) -> str:
    for block in re.split(r"\n\s*\n", body or ""):
        text = " ".join(block.split())
        if not text or text.startswith("#"):
            continue
        return text
    return ""


def _clean_extra(items: dict[str, object]) -> dict[str, str]:
    clean: dict[str, str] = {}
    for key, value in items.items():
        if key in SKIP_EXTRA_KEYS:
            continue
        text = " ".join(str(value or "").split())
        if text:
            clean[str(key)] = text
    return clean


def _page_node(
    home: Path,
    domain: str,
    record: dict[str, Any],
    *,
    duplicate_titles: dict[str, int],
    project_serials: set[str],
    pending: list[tuple[str, str, str, float]],
    node_id_factory: Any,
    path_to_node: dict[str, str],
) -> dict[str, Any] | None:
    """把大脑里的一页读成一个图节点；占位页或读不出来的页返回 None。"""
    relpath = str(record.get("文件") or "")
    if not relpath:
        return None
    detail = _read_brain_page(home, domain, relpath)
    if detail is None:
        return None
    fields = detail["字段"]
    if str(fields.get("占位") or "") == "是":
        return None
    path = brain.folder(home) / Path(*domain.split("/")) / Path(*relpath.split("/"))
    body = str(detail.get("正文") or "")
    title = str(record.get("标题") or fields.get("标题") or relpath)
    if duplicate_titles.get(title, 0) > 1 and fields.get("版本"):
        title = f"{title}（第 {fields['版本']} 版）"
    desc = ""
    quote = ""
    kind = ""
    extra: dict[str, object] = {}
    date = str(fields.get("日期") or fields.get("拆解日期") or fields.get("更新") or record.get("日期") or "")
    if domain == "gainian":
        desc = _summary_of(body)
        kind = str(fields.get("类型") or "知识")
        extra = {"类型": kind, "别名": "、".join(brain.read_list(path, "别名"))}
    elif domain == "ziliao":
        desc = _summary_of(body)
        kind = str(fields.get("页面") or "资料")
        extra = {"更新": date}
    elif domain == "duibiao":
        desc = _summary_of(body)
        kind = str(fields.get("页面") or "对标")
        extra = {
            "平台": fields.get("平台名") or fields.get("平台") or "",
            "作者": fields.get("作者") or "",
            "钩子": fields.get("钩子类型") or "",
            "结构": _clip(fields.get("结构骨架") or "", 28),
        }
    elif domain == "dongcha":
        quote = str(fields.get("原话") or "")
        desc = quote or _summary_of(body)
        kind = "洞察"
        extra = {"类别": fields.get("类别") or "", "规则": fields.get("规则") or "", "写回": fields.get("写回") or ""}
    elif domain == "xuanti":
        desc = str(fields.get("角度") or _summary_of(body))
        kind = "选题"
        extra = {"状态": fields.get("状态") or "", "赛道": fields.get("赛道") or "", "更新": date}
    elif domain == "zhuizigao":
        desc = _summary_of(body)
        kind = "逐字稿"
        extra = {
            "阶段": fields.get("阶段") or "",
            "版本": f"第 {fields['版本']} 版" if fields.get("版本") else "",
            "预计时长": fields.get("预计时长") or "",
            "字数": fields.get("字数") or "",
        }
    else:
        desc = _summary_of(body)
        kind = "内容记录"
        extra = {"阶段": fields.get("阶段") or "", "平台": fields.get("平台") or "", "更新": date}

    node_id = node_id_factory(domain)
    href = f"/brain/page/{brainview.encode_path(domain)}/{brainview.encode_path(relpath)}"
    project = str(fields.get("项目") or "")
    if project not in project_serials:
        project = ""
    node: dict[str, Any] = {
        "id": node_id,
        "domain": domain,
        "name": title,
        "desc": _clip(desc, 140),
        "tags": _tags_of(path, record),
        "date": date,
        "href": href,
        "kind": kind,
        "project": project,
        "val": 7.2 if domain == "gainian" else 2.8,
        "label": domain == "gainian",
        "thumb": None,
        "isCore": False,
        "extra": _clean_extra(extra),
        "quote": quote,
        "path": f"{domain}/{relpath}",
    }
    path_to_node[f"{domain}/{relpath}"] = node_id
    if project:
        pending.append((node_id, "serial", project, 0.8))
    try:
        related = brain.read_list(path, "关联")
    except (OSError, brain.BrainError):
        related = []
    for ref in related:
        if isinstance(ref, str) and ref.strip():
            pending.append((node_id, "path", ref, 0.85))
    if domain == "duibiao":
        account = str(fields.get("对标账号") or "").strip()
        if account:
            if "/" not in account:
                account = f"duibiao/{account}"
            pending.append((node_id, "path", account, 0.75))
    elif domain == "xuanti":
        for ref in _split_refs(fields.get("参考对标")):
            pending.append((node_id, "path", ref, 0.9))
    elif domain == "zhuizigao":
        topic_ref = str(fields.get("关联选题") or "").strip()
        if topic_ref:
            pending.append((node_id, "path", topic_ref, 0.9))
    elif domain == "shipin":
        for key in ("关联选题", "关联逐字稿"):
            value = str(fields.get(key) or "").strip()
            if value:
                pending.append((node_id, "path", value, 0.8))
    return node


def _preview_file(folder: Path, kind: str) -> Path | None:
    """素材真实预览图：视频用联系单或第一帧，图片用缩略图。"""
    try:
        if kind == sucai.KIND_VIDEO:
            sheet = folder / sucai.SHEET_NAME
            if sheet.is_file():
                return sheet
            frames = folder / sucai.FRAMES_DIR
            if frames.is_dir():
                for frame in sorted(frames.glob("*.jpg")):
                    if frame.is_file():
                        return frame
        elif kind == sucai.KIND_IMAGE:
            thumbnail = folder / sucai.THUMBNAIL_NAME
            if thumbnail.is_file():
                return thumbnail
    except OSError:
        return None
    return None


def _image_data_uri(path: Path | None) -> str:
    if path is None:
        return ""
    mime = IMAGE_TYPES.get(path.suffix.lower())
    if mime is None:
        return ""
    try:
        if not path.is_file() or path.stat().st_size > PREVIEW_LIMIT:
            return ""
        payload = path.read_bytes()
    except OSError:
        return ""
    return f"data:{mime};base64,{base64.b64encode(payload).decode('ascii')}"


def _transcript_snippet(folder: Path) -> str:
    path = folder / sucai.TRANSCRIPT_NAME
    try:
        if not path.is_file():
            return ""
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(loaded, dict):
        return ""
    return sucai.transcript_text(loaded)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace").strip() if path.is_file() else ""
    except OSError:
        return ""


def _sucai_nodes(
    home: Path,
    *,
    pending: list[tuple[str, str, str, float]],
    node_id_factory: Any,
    path_to_node: dict[str, str],
    project_serials: set[str],
) -> list[dict[str, Any]]:
    """素材库里的资产：真实缩略图、时长/尺寸、口播文字或内容节选。"""
    root = sucai.root(home)
    if not root.is_dir():
        return []
    try:
        pages = sorted(root.glob(f"*/{sucai.PAGE_NAME}"))
    except OSError:
        return []
    nodes: list[dict[str, Any]] = []
    for page in pages:
        folder = page.parent
        identifier = folder.name
        if not SAFE_IDENTIFIER.match(identifier):
            continue
        try:
            if not page.is_file():
                continue
        except OSError:
            continue
        title = (brain.read_field(page, "标题") or identifier).strip()
        kind = (brain.read_field(page, "类型") or sucai.KIND_VIDEO).strip()
        description = (brain.read_field(page, "描述") or "").strip()
        date = (
            brain.read_field(page, "拍摄时间")
            or brain.read_field(page, "修改日期")
            or brain.read_field(page, "更新")
            or ""
        ).strip()[:10]
        tags = _tags_of(page, {})
        folder_preview = _preview_file(folder, kind)
        src = _image_data_uri(folder_preview)
        if kind in (sucai.KIND_VIDEO, sucai.KIND_AUDIO):
            snippet = _transcript_snippet(folder) or description or title
        elif kind in (sucai.KIND_TEXT, sucai.KIND_DOCUMENT):
            snippet = _read_text(folder / sucai.TEXT_NAME) or description or title
        else:
            snippet = description or title
        if kind in (sucai.KIND_VIDEO, sucai.KIND_AUDIO):
            dur = (brain.read_field(page, "时长") or "").strip()
            if not dur:
                seconds = (brain.read_field(page, "时长秒") or "").strip()
                if seconds and seconds != "0.000":
                    dur = f"{seconds} 秒"
        elif kind == sucai.KIND_IMAGE:
            dur = (brain.read_field(page, "尺寸") or "").strip()
        else:
            chars = (brain.read_field(page, "字数") or "").strip()
            dur = f"{chars} 字" if chars else ""
        node_id = node_id_factory("sucai")
        node: dict[str, Any] = {
            "id": node_id,
            "domain": "sucai",
            "name": title,
            "desc": _clip(description or snippet, 140),
            "tags": tags,
            "date": date,
            "href": f"/brain/sucai/{brainview.encode_path(identifier)}",
            "kind": kind,
            "project": "",
            "val": 1.7,
            "label": False,
            "thumb": {
                "src": src,
                "dur": dur,
                "snippet": _clip(snippet, 90),
                "kind": kind,
            },
            "isCore": False,
            "extra": _clean_extra({"日期": date}),
            "quote": "",
            "path": f"sucai/{identifier}/main.md",
        }
        project = (brain.read_field(page, "项目") or "").strip()
        if project in project_serials:
            node["project"] = project
            pending.append((node_id, "serial", project, 0.55))
        path_to_node[f"sucai/{identifier}/main.md"] = node_id
        try:
            related = brain.read_list(page, "关联")
        except (OSError, brain.BrainError):
            related = []
        for ref in related:
            if isinstance(ref, str) and ref.strip():
                pending.append((node_id, "path", ref, 0.7))
        nodes.append(node)
    return nodes


def build_graph(home: Path) -> dict[str, Any]:
    """从真实大脑页面与素材库构建星图数据（节点、连线、分类与筛选计数）。"""
    pending: list[tuple[str, str, str, float]] = []
    path_to_node: dict[str, str] = {}
    serial_to_node: dict[str, str] = {}
    nodes: list[dict[str, Any]] = []
    counter = 0

    def new_id(domain: str) -> str:
        nonlocal counter
        counter += 1
        return f"{domain}-{counter:03d}"

    projects = xiangmu.find(home)
    project_serials = {project.serial for project in projects}
    for project in projects:
        node_id = new_id("xiangmu")
        desc = f"一条从选题做到复盘的视频作品，现在走到「{project.stage}」"
        if project.platform:
            desc += f"，发布在{project.platform}"
        desc += "。"
        node: dict[str, Any] = {
            "id": node_id,
            "domain": "xiangmu",
            "name": project.title,
            "desc": desc,
            "tags": list(project.tags)[:12],
            "date": project.updated or project.created,
            "href": f"/projects/{brainview.encode_path(project.serial)}",
            "kind": "项目",
            "project": project.serial,
            "val": 11.0,
            "label": True,
            "thumb": None,
            "isCore": False,
            "extra": _clean_extra({"阶段": project.stage, "平台": project.platform, "更新": project.updated}),
            "quote": "",
            "path": f"xiangmu/{project.serial}.md",
        }
        nodes.append(node)
        path_to_node[f"xiangmu/{project.serial}.md"] = node_id
        serial_to_node[project.serial] = node_id
        for ref in project.links:
            pending.append((node_id, "path", ref, 0.8))

    for domain in PAGE_DOMAINS:
        try:
            records = brainview.list_pages(home, domain)
        except brainview.BrainViewError:
            records = []
        title_counts: dict[str, int] = {}
        details: list[tuple[dict[str, Any], dict[str, Any]]] = []
        for record in records:
            relpath = str(record.get("文件") or "")
            detail = _read_brain_page(home, domain, relpath) if relpath else None
            if detail is None:
                continue
            if str(detail["字段"].get("占位") or "") == "是":
                continue
            title = str(record.get("标题") or detail["字段"].get("标题") or relpath)
            title_counts[title] = title_counts.get(title, 0) + 1
            details.append((record, detail))
        for record, _detail in details:
            page_node = _page_node(
                home,
                domain,
                record,
                duplicate_titles=title_counts,
                project_serials=project_serials,
                pending=pending,
                node_id_factory=new_id,
                path_to_node=path_to_node,
            )
            if page_node is not None:
                nodes.append(page_node)

    nodes.extend(
        _sucai_nodes(
            home,
            pending=pending,
            node_id_factory=new_id,
            path_to_node=path_to_node,
            project_serials=project_serials,
        )
    )

    # 中心核：我的大脑。
    total = len(nodes)
    counts = {domain: sum(1 for node in nodes if node["domain"] == domain) for domain in DOMAIN_ORDER}
    classes = sum(1 for domain in DOMAIN_ORDER if counts[domain] > 0)
    project_count = counts.get("xiangmu", 0)
    core_extra = {"内容": f"{total} 条", "分类": f"{classes} 类", "项目": f"{project_count} 个"}
    core_desc = (
        f"所有内容都从这里长出来：{project_count} 个项目在外围，"
        "素材、对标、选题、逐字稿、内容记录和洞察挂在各自的项目旁边。"
        if project_count
        else "所有内容都从这里长出来：素材、对标、选题、逐字稿、内容记录和洞察都挂在这里。"
    )
    core: dict[str, Any] = {
        "id": "core",
        "domain": "core",
        "name": "我的大脑",
        "desc": core_desc,
        "tags": ["中心", "星图"],
        "date": "",
        "href": "",
        "kind": "中心",
        "project": "",
        "val": 12.0,
        "label": True,
        "thumb": None,
        "isCore": True,
        "extra": core_extra,
        "quote": "",
        "path": "core",
    }
    nodes.insert(0, core)

    # 中心连向每个项目（星图主干）。
    for serial in serial_to_node:
        pending.append(("core", "serial", serial, 1.0))

    resolved: dict[tuple[str, str], float] = {}
    relation_details: dict[tuple[str, str], dict[str, Any]] = {}

    def remember(
        a: str,
        b: str,
        weight: float,
        *,
        relation: str = "",
        evidence: tuple[str, ...] = (),
    ) -> None:
        if a == b or a not in node_ids or b not in node_ids:
            return
        key = (a, b) if a < b else (b, a)
        if weight > resolved.get(key, 0.0):
            resolved[key] = weight
        if relation:
            detail = relation_details.setdefault(
                key,
                {"source": a, "target": b, "relations": [], "evidence": []},
            )
            if relation not in detail["relations"]:
                detail["relations"].append(relation)
            for item in evidence:
                if item not in detail["evidence"]:
                    detail["evidence"].append(item)

    node_ids = {str(node["id"]) for node in nodes}
    for source, kind, value, weight in pending:
        target = ""
        if kind == "serial":
            target = serial_to_node.get(value, "")
        else:
            target = path_to_node.get(_normalize_ref(value), "")
        if target:
            remember(source, target, weight)

    # 知识节点是星图的主干；普通内容不会因为“还没连上”就被硬画一条线到中心。
    for node in nodes:
        if node["domain"] == "gainian":
            remember("core", str(node["id"]), 1.0)

    graph = knowledge.load_graph(home)
    for item in graph.relations:
        a = path_to_node.get(item.source + ".md")
        b = path_to_node.get(item.target + ".md")
        if not a or not b:
            continue
        remember(
            a,
            b,
            knowledge.RELATION_TYPES[item.relation].weight,
            relation=item.relation,
            evidence=item.evidence,
        )

    links = []
    for (a, b), weight in sorted(resolved.items()):
        detail = relation_details.get((a, b), {})
        link: dict[str, Any] = {
            "source": detail.get("source", a),
            "target": detail.get("target", b),
            "w": round(weight, 3),
        }
        if detail:
            link["relation"] = "、".join(detail["relations"])
            link["evidence"] = detail["evidence"]
        links.append(link)

    linked = {endpoint for pair in resolved for endpoint in pair}
    unlinked = sum(1 for node in nodes if not node.get("isCore") and node["id"] not in linked)
    real_relations = sum(1 for link in links if link.get("relation"))
    filters = [
        {
            "key": "all",
            "name": FILTER_NAMES["all"],
            "count": total,
            "color": FILTER_COLORS["all"],
        }
    ]
    for key in SUB_FILTERS:
        filters.append(
            {
                "key": key,
                "name": FILTER_NAMES[key],
                "count": counts.get(key, 0),
                "color": FILTER_COLORS[key],
            }
        )
    legend = [
        {
            "key": domain,
            "name": DOMAINS[domain]["name"],
            "color": DOMAINS[domain]["color"],
            "count": counts[domain],
        }
        for domain in DOMAIN_ORDER
    ]
    return {
        "domains": DOMAINS,
        "domainOrder": list(DOMAIN_ORDER),
        "subFilters": list(SUB_FILTERS),
        "titleNames": FILTER_NAMES,
        "nodes": nodes,
        "links": links,
        "filters": filters,
        "legend": legend,
        "stats": {
            "total": total,
            "classes": classes,
            "projects": project_count,
            "relations": real_relations,
            "unlinked": unlinked,
        },
    }


def _filter_chips(data: dict[str, Any]) -> str:
    chips: list[str] = []
    for item in data["filters"]:
        key = str(item["key"])
        active = key == "all"
        dot = "" if key == "all" else '<i class="dot"></i>'
        chips.append(
            f'<button class="chip{" on" if active else ""}" role="tab" data-type="{_esc(key)}" '
            f'aria-selected="{"true" if active else "false"}" style="--tone:{_esc(item["color"])}">'
            f'{dot}{_esc(item["name"])} <span class="n">{item["count"]}</span></button>'
        )
    return "".join(chips)


def _legend_html(data: dict[str, Any]) -> str:
    buttons: list[str] = []
    for item in data["legend"]:
        key = str(item["key"])
        title = "看全部项目" if key == "xiangmu" else f"只看{item['name']}"
        active = key == "xiangmu"
        buttons.append(
            f'<button type="button" data-domain="{_esc(key)}" style="--c:{_esc(item["color"])}" '
            f'class="{"on" if active else ""}" title="{_esc(title)}"><i></i>{_esc(item["name"])} '
            f'<b>{item["count"]}</b></button>'
        )
    return "".join(buttons)


def _empty_page() -> str:
    body = (
        '<div class="page-wrap">'
        '<header class="page-head"><div><span class="eyebrow">我的大脑 · 星图</span>'
        "<h1>我的大脑</h1>"
        '<p class="lede">素材、对标、选题、逐字稿和洞察怎么连，一眼看清。</p></div></header>'
        '<div class="empty-state"><h2>大脑里还没有内容</h2>'
        "<p>先去采访，或者在大脑里记下素材、对标、选题和逐字稿，星图就会亮起来。</p>"
        '<p style="margin-top:14px;display:flex;gap:10px;justify-content:center;flex-wrap:wrap">'
        '<a class="btn primary" href="/brain/overview">打开大脑总览 →</a>'
        '<a class="btn" href="/brain/sucai">看看素材库 →</a></p></div>'
        "</div>"
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        "<title>我的大脑 · MMB 工作台</title>\n"
        f'<link rel="icon" href="{theme.logo_data_uri()}">\n'
        f"<style>{theme.css(False)}</style>\n"
        "</head>\n<body>\n"
        f"{body}\n"
        "</body>\n</html>\n"
    )


def render_brain_map(home: Path) -> str:
    """渲染大脑星图页；空大脑时给正式空状态。"""
    data = build_graph(home)
    if data["stats"]["total"] == 0:
        return _empty_page()
    template = (theme.ASSETS / "brainmap.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    stats = data["stats"]
    lede = (
        "知识节点是主干，原话、资料、对标和成品沿着有依据的关系长在上面。"
        f"共 {stats['total']} 条内容、{stats['relations']} 条真实关系、{stats['classes']} 类。"
    )
    page = (
        template.replace("<!-- INLINE_DESIGN -->", theme.css(False))
        .replace("__FAVICON__", theme.logo_data_uri())
        .replace("__FILTER_CHIPS__", _filter_chips(data))
        .replace("__LEGEND__", _legend_html(data))
        .replace("__LEDE__", _esc(lede))
        .replace("__GRAPH_DATA__", payload)
    )
    return page
