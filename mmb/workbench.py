"""工作台：会员的统一本地网页界面——一个只绑 127.0.0.1 的本地服务，端出通用的顶部与左侧菜单（壳）。

壳只做一件事（ADR-0011）：实时扫 ``~/.mmb/deliverables/*/*/manifest.json``，按「类型」分菜单、按「编号」归组、
按「日期」排序；内容区加载清单里写的「入口文件」。页面不持有状态：菜单是页面里的 JS 每次去 ``/menu.json``
现取的，skill 跑完或大脑更新后刷一下就是新的。服务没有任何后端逻辑——它不读大脑、不改任何东西，
只端三样：壳页面、菜单 JSON、交付物目录里的文件。

会员这样打开它：``python3 install.py workbench``（Windows 上是 ``py install.py workbench``；起服务、说出地址、顺手把浏览器打开）。
只用 Python 标准库，提示全部是中文。
"""

from __future__ import annotations

import errno
import hashlib
import http.client
import inspect
import json
import math
import os
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from . import atomic, brain, brainmap, brainview, creation, deliverable, fupan, growth, theme, ticiqi, update, workbench_pages, xiangmu, zhuizigao
from .manifest import SKILL_NAME

# 默认从这个端口起；被占了就挨着往后试这么多个。
DEFAULT_PORT = 8765
PORT_TRIES = 20

# 菜单 JSON 里的记号：占用着端口的那个服务是不是我们自己的工作台，靠它认。
MARKER = "MMB"


def build_version() -> str:
    """当前工作台代码指纹；源码变化后旧进程不会继续被当成当前版本。"""
    digest = hashlib.sha256()
    root = Path(__file__).resolve().parents[1]
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix in {".py", ".html", ".css"} and "__pycache__" not in path.parts:
            info = path.stat()
            digest.update(path.relative_to(root).as_posix().encode("utf-8"))
            digest.update(f":{info.st_size}:{info.st_mtime_ns}\n".encode("ascii"))
    return digest.hexdigest()[:16]


BUILD_VERSION = build_version()

# 一次往页面送这么大一块：大件视频不整个读进内存。
CHUNK = 65536

# Range 头只认一段的写法：bytes=起-止、bytes=起-、bytes=-最后多少。多段的（bytes=0-1,3-4）不认，照整个文件给。
BYTE_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")

# 内容区能端出来的文件类型（交付物目录里只该有这些）。
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".json": "application/json; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".wasm": "application/wasm",
    ".task": "application/octet-stream",
    ".gz": "application/gzip",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
    ".glb": "model/gltf-binary",
}

# 提词器页的运行资产：由工作台从 skill 目录端出来，不复制进每一份交付物。
# 主题字体与图谱库也只走这张同源白名单；别的 skill、别的文件都没有这条路。
ASSET_DIRS: dict[str, tuple[Path, frozenset[str]]] = {
    "mmb-ticiqi": (Path("skills") / "zhizuo" / "mmb-ticiqi" / "assets" / "runtime", frozenset(ticiqi.RUNTIME_FILES)),
    theme.THEME_ASSET: (Path("mmb") / "assets", theme.THEME_FILES),
    theme.GRAPH_ASSET: (Path("mmb") / "assets" / "vendor", theme.GRAPH_FILES),
    theme.THREE_ASSET: (Path("mmb") / "assets" / "vendor", theme.THREE_FILES),
}

# 审查页的本地回写接口：只绑 127.0.0.1，校验同源 + 已出审查页的工程目录白名单，把网页标记写进 <工程>/review-marks.json。
SHENCHA_MARKS_API = "/api/shencha/marks"
SHENCHA_SKILL = "mmb-jianji-koubo"
MARKS_FILE = "review-marks.json"
MAX_POST_BYTES = 1024 * 1024
MAX_FUPAN_POST_BYTES = 64 * 1024
MAX_ZHUIZIGAO_POST_BYTES = 2 * 1024 * 1024
_MARKS_LOCK = threading.Lock()

GROWTH_STATUS_API = "/api/growth/status"

# 大脑记录浏览的页面：样式与脚本全内联，里面的内容是会员自己的记录——不许任何脚本从别处来。
# connect-src 只放行工作台自己（同源），台账页的标签写回走它；别的站点一律连不上。
BRAIN_CSP = (
    "default-src 'none'; style-src 'unsafe-inline'; script-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; img-src data:; font-src 'self'; frame-src 'self'; base-uri 'none'; form-action 'none'"
)


def allowed_shencha_projects(home: Path) -> set[Path]:
    """白名单：本机已经出过审查页、且清单里有「工程」字段的剪辑工程目录。"""
    allowed: set[Path] = set()
    root = deliverable.folder(home) / SHENCHA_SKILL
    if not root.is_dir():
        return allowed
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("工程"), str) and data["工程"].strip():
            try:
                allowed.add(Path(data["工程"]).expanduser().resolve())
            except OSError:
                continue
    return allowed


class WorkbenchError(Exception):
    """工作台起不来。消息是给会员看的中文，写明该怎么办。"""


def address_in_use(error: OSError) -> bool:
    """这个 OSError 是不是「端口被占了」。

    Windows 上 Winsock 报的是 10048（WSAEADDRINUSE），跟 errno.EADDRINUSE 不一定同一个数；
    两个都认，才不会把「端口被占」误当成别的事故。
    """
    return (
        error.errno == errno.EADDRINUSE
        or error.errno == getattr(errno, "WSAEADDRINUSE", -1)
        or getattr(error, "winerror", None) == 10048
    )


# ---- 菜单：实时扫交付物目录，拼出左侧菜单要的数据 ----


def scan(home: Path) -> tuple[list[dict[str, Any]], list[str]]:
    """扫全部交付物的清单，返回（菜单的分组，读不出来的目录的说明）。

    分组按「类型」；同一份东西（同一个 skill 的同一个编号）的各版归成一项，版本新的在前、最高的那版标「当前」。
    读不出来的（清单坏了、缺字段）不挡着别的，逐个列在第二样里。
    """
    root = deliverable.folder(home)
    complaints: list[str] = []
    items: dict[tuple[str, str, str], dict[str, Any]] = {}  # （类型，skill，编号）→ 一项
    if root.is_dir():
        for manifest_path in sorted(root.glob("*/*/manifest.json")):
            spot = manifest_path.parent
            try:
                data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                complaints.append(f"{spot.name}：清单读不出来（不是一份完好的 JSON）。")
                continue
            if not isinstance(data, dict):
                complaints.append(f"{spot.name}：清单的内容应该是一个对象。")
                continue
            problems = deliverable.check_manifest(data, spot.name, str(data.get("skill", "")))
            if problems:
                complaints.append(f"{spot.name}：{problems[0]}")
                continue
            version = {
                "版本": data["版本"],
                "日期": data["日期"],
                "标题": data["标题"],
                "地址": f"/d/{data['skill']}/{spot.name}/{data['入口文件']}",
            }
            if isinstance(data.get("摘要"), str) and data["摘要"]:
                version["摘要"] = data["摘要"]
            key = (str(data["类型"]), str(data["skill"]), str(data["编号"]))
            item = items.setdefault(key, {"编号": data["编号"], "版本": []})
            item["版本"].append(version)
    groups: dict[str, list[dict[str, Any]]] = {}
    for (kind, _, _), item in items.items():
        versions = sorted(item["版本"], key=lambda one: int(one["版本"]), reverse=True)
        for index, one in enumerate(versions):
            one["当前"] = index == 0
        groups.setdefault(kind, []).append({"编号": item["编号"], "标题": versions[0]["标题"], "日期": versions[0]["日期"], "版本": versions})
    grouped: list[dict[str, Any]] = [
        {"类型": kind, "项": sorted(these, key=lambda one: (str(one["日期"]), str(one["编号"])), reverse=True)}
        for kind, these in groups.items()
    ]
    # 最近有更新的组在前；同一天更新的几个组按类型的名字排，菜单的位置才稳
    grouped.sort(key=lambda group: (-(int(str(group["项"][0]["日期"]).replace("-", ""))), str(group["类型"])))
    return grouped, complaints


def menu(home: Path) -> dict[str, Any]:
    """/menu.json 的内容：壳页面的 JS 每次现取它。

    「块」是左菜单按定稿顺序拼出的块（本体 → 大脑 → 创作台 → 项目）；「组」保留交付物按类型的分组、
    「未归类」列出没挂项目的产物，供旧客户端与统计读取；前端菜单只展示有页面的块。
    """
    grouped, complaints = scan(home)
    unclassified = workbench_pages.unclassified_items(home)
    blocks = workbench_pages.menu_blocks(home, grouped)
    project_block: dict[str, Any] = next((block for block in blocks if block["名称"] == "项目"), {"项": []})
    return {
        "工作台": MARKER,
        "块": blocks,
        "组": grouped,
        "未归类": unclassified,
        "读不出来": complaints,
        "统计": {
            "内容": workbench_pages.brain_content_count(home),
            "项目": len(project_block.get("项") or []),
        },
    }


# ---- 壳页面：顶部 + 左侧菜单 + 内容区（一个 iframe）。样式与脚本内联 ----

SHELL_TEMPLATE = (Path(__file__).resolve().parent / "assets" / "shell.html").read_text(encoding="utf-8")

# 壳页面：把共享设计系统样式、logo 与菜单脚本内联进去（不请求外网）。
SHELL = (
    SHELL_TEMPLATE.replace("__SHELL_CSS__", theme.shell_css())
    .replace("__LOGO__", theme.logo_data_uri())
)


# ---- 服务：只端三样——壳页面、菜单 JSON、交付物目录里的文件 ----


def _file_name(name: str) -> bool:
    """一个规规矩矩的文件名：不带路径、不带协议、不往上跑、不拿点开头的隐藏件。"""
    return bool(name) and not name.startswith(".") and "/" not in name and "\\" not in name and ":" not in name and ".." not in name


def requested_span(header: str | None, size: int) -> tuple[int, int] | str | None:
    """把 Range 头读成（起，止）（含止）。None 是没有这个头（整个给）；「不合适」是要的这段给不了（回 416）。

    视频在审查页里能拖着看靠的就是这个：浏览器拖进度条时按段要字节，不给段它就从头慢慢下。
    """
    if not header:
        return None
    matched = BYTE_RANGE.match(header.strip())
    if matched is None or not (matched.group(1) or matched.group(2)):
        return None  # 认不出来的写法（多段、别单位）：照没有它处理，整个给
    first, last = matched.group(1), matched.group(2)
    if not first:  # bytes=-最后多少
        count = int(last)
        if count <= 0:
            return "不合适"
        start = max(0, size - count)
        end = size - 1
    else:
        start = int(first)
        end = int(last) if last else size - 1
        if start >= size or end < start:
            return "不合适"
        end = min(end, size - 1)
    return start, end


class Handler(BaseHTTPRequestHandler):
    """工作台的应答。server 上带着 home（会员的家目录）。"""

    server: WorkbenchServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        pass  # 会员不看访问记录；安安静静地跑

    def embedded_request(self, query: str) -> bool:
        """是不是工作台内容区的内嵌请求。"""
        if (self.headers.get("Sec-Fetch-Dest") or "").lower() == "iframe":
            return True
        return parse_qs(query, keep_blank_values=True).get("embed", [""])[0] == "1"

    def redirect_to_shell(self, path: str, query: str) -> None:
        """内容只能在工作台壳里打开；直接访问时换成带侧栏和顶栏的地址。"""
        params = parse_qs(query, keep_blank_values=True)
        params.pop("embed", None)
        original = path + (("?" + urlencode(params, doseq=True)) if params else "")
        target = "/?page=" + quote(original, safe="/")
        try:
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
        except OSError:
            pass

    def do_GET(self) -> None:  # noqa: N802 —— 名字是标准库定的
        parsed = urlsplit(self.path)
        path, query = parsed.path, parsed.query
        if path in ("/", "/index.html"):
            self.answer(200, "text/html; charset=utf-8", SHELL.encode("utf-8"))
            return
        if path == "/menu.json":
            listing = dict(menu(self.server.home))
            listing["目录"] = str(deliverable.folder(self.server.home))
            self.answer(200, "application/json; charset=utf-8", json.dumps(listing, ensure_ascii=False).encode("utf-8"))
            return
        if path == "/api/version":
            self.answer_json(200, {"工作台": MARKER, "版本": BUILD_VERSION})
            return
        if path == "/api/brain/menu":
            listing = {"工作台": MARKER, "域": brainview.menu_data(self.server.home)}
            self.answer(200, "application/json; charset=utf-8", json.dumps(listing, ensure_ascii=False).encode("utf-8"))
            return
        if path == GROWTH_STATUS_API:
            state = growth.describe(self.server.home)
            self.answer_json(
                200,
                {
                    "ok": True,
                    "正在运行": state["正在运行"],
                    "当前步骤": state.get("当前步骤") or "",
                    "修订": int(state.get("修订") or 0),
                    "最近完成": state.get("最近完成") or "",
                    "最近结果": state.get("最近结果") or "",
                },
            )
            return
        embedded = self.embedded_request(query)
        public = path.startswith("/assets/") or path.startswith("/api/")
        if not embedded and not public:
            self.redirect_to_shell(path, query)
            return
        if path == "/projects":
            self.simple_page(workbench_pages.render_projects)
            return
        if path.startswith("/projects/"):
            self.project_page(path[len("/projects/") :])
            return
        if path == "/about":
            self.simple_page(workbench_pages.render_about)
            return
        if path == "/about/dingwei":
            self.dingwei_page(urlsplit(self.path).query)
            return
        if path == "/chuangzuotai/duibiao-zhanghao":
            self.simple_page(creation.render_accounts)
            return
        if path == "/chuangzuotai/duibiao-shipin":
            self.simple_page(creation.render_videos)
            return
        if path == "/chuangzuotai/xuanti":
            self.simple_page(creation.render_topics)
            return
        if path == "/chuangzuotai/fupan":
            self.simple_page(creation.render_fupan)
            return
        if path == "/chuangzuotai/zhuizigao":
            self.simple_page(creation.render_scripts)
            return
        if path == "/brain":
            self.simple_page(brainmap.render_brain_map)
            return
        if path == "/brain/overview":
            self.simple_page(workbench_pages.render_brain)
            return
        if path == "/brain/growth":
            self.simple_page(workbench_pages.render_growth)
            return
        if path == "/brain/sucai":
            self.sucai_page(urlsplit(self.path).query)
            return
        if path.startswith("/brain/sucai/"):
            self.sucai_detail(path[len("/brain/sucai/") :])
            return
        if path.startswith("/brain/list/"):
            self.brain_list(path[len("/brain/list/") :])
            return
        if path.startswith("/brain/page/"):
            self.brain_page(path[len("/brain/page/") :])
            return
        if path.startswith("/d/"):
            self.deliver(path)
            return
        if path.startswith("/assets/"):
            self.deliver_asset(path)
            return
        self.error_page(404, "这里没有这个东西。")

    def brain_html(self, status: int, html_text: str) -> None:
        """端出大脑记录浏览的一页：自包含、只读、带内容安全策略（里面的字是会员的记录，不许外人来）。"""
        body = html_text.encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", BRAIN_CSP)
            self.send_header("Permissions-Policy", "microphone=(), geolocation=(), camera=()")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # 会员半路关了页面：不算事

    def error_page(self, status: int, message: str) -> None:
        """端出一个正式的中文错误页面（400 / 403 / 404 / 500），不泄露内部路径。"""
        try:
            page = workbench_pages.render_error(status, message)
        except OSError:
            page = workbench_pages.render_error(status, "请稍后再试，或从工作台菜单重新进入。")
        self.brain_html(status, page)

    def dingwei_page(self, raw_query: str) -> None:
        """GET /about/dingwei：看定位报告的最新版或指定历史版本（?v=版本号）。"""
        try:
            params = parse_qs(raw_query, keep_blank_values=False, max_num_fields=20)
        except ValueError:
            params = {}
        values = params.get("v")
        version = values[0] if values else ""
        try:
            page = workbench_pages.render_dingwei(self.server.home, version)
        except workbench_pages.PositioningNotFound as error:
            self.error_page(404, str(error))
            return
        except OSError as error:
            self.error_page(500, f"内容暂时打不开（{error.strerror or error}）。")
            return
        self.brain_html(200, page)

    def simple_page(self, renderer: Any) -> None:
        """端出一个只读页面（项目列表、关于我、我的大脑总览等）；读不了如实回 500，不甩 traceback。"""
        try:
            page = renderer(self.server.home)
        except OSError as error:
            self.error_page(500, f"内容暂时打不开（{error.strerror or error}）。")
            return
        self.brain_html(200, page)

    def project_page(self, raw_serial: str) -> None:
        """GET /projects/<编号>：一个项目页。编号不合规矩 400，大脑里没有这一项 404。"""
        if "/" in raw_serial or not raw_serial:
            self.error_page(404, "这里没有这个东西。")
            return
        serial = unquote(raw_serial)
        if not xiangmu.PAGE_PATTERN.match(serial):
            self.error_page(400, "项目编号写法不对，请从项目列表里点开。")
            return
        try:
            page = workbench_pages.render_project(self.server.home, serial)
        except xiangmu.XiangmuError:
            self.error_page(404, "没有找到这个项目。")
            return
        except OSError as error:
            self.error_page(500, f"内容暂时打不开（{error.strerror or error}）。")
            return
        self.brain_html(200, page)

    def sucai_page(self, raw_query: str) -> None:
        """GET /brain/sucai：素材库列表页；类型/标签/日期筛选与文字搜索（走素材库 search）都从查询参数来。"""
        try:
            params = parse_qs(raw_query, keep_blank_values=False, max_num_fields=20)
        except ValueError:
            params = {}

        def pick(name: str) -> str:
            values = params.get(name)
            return values[0] if values else ""

        try:
            page = workbench_pages.render_sucai(
                self.server.home,
                query=pick("q"),
                kind=pick("kind"),
                tag=pick("tag"),
                date=pick("date"),
            )
        except OSError as error:
            self.error_page(500, f"内容暂时打不开（{error.strerror or error}）。")
            return
        self.brain_html(200, page)

    def sucai_detail(self, raw_identifier: str) -> None:
        """GET /brain/sucai/<编号>：一条素材的详情页。编号不规矩 400，素材库里没有 404。"""
        if "/" in raw_identifier or not raw_identifier:
            self.error_page(404, "这里没有这个东西。")
            return
        identifier = unquote(raw_identifier)
        if not workbench_pages.sucai_identifier_ok(identifier):
            self.error_page(400, "素材编号不合规矩。")
            return
        try:
            page = workbench_pages.render_sucai_detail(self.server.home, identifier)
        except workbench_pages.SucaiNotFound:
            self.error_page(404, "素材库里没有这条素材。")
            return
        except OSError as error:
            self.error_page(500, f"内容暂时打不开（{error.strerror or error}）。")
            return
        self.brain_html(200, page)

    def brain_list(self, raw_domain: str) -> None:
        """GET /brain/list/<域>：这一域的表格页。名字不合规矩 400；大脑里没有这个域 404。"""
        if "/" in raw_domain:
            self.error_page(404, "这里没有这个东西。")
            return
        domain = unquote(raw_domain)
        try:
            if domain == "ziliao":
                page = workbench_pages.render_ziliao(self.server.home)
            elif domain == "dongcha":
                page = workbench_pages.render_dongcha(self.server.home)
            else:
                page = brainview.render_list(self.server.home, domain)
        except brainview.BadName as error:
            self.error_page(400, str(error))
            return
        except brainview.NotFound as error:
            self.error_page(404, str(error))
            return
        except brainview.BrainViewError as error:
            self.error_page(403, str(error))
            return
        self.brain_html(200, page)

    def brain_page(self, raw_rest: str) -> None:
        """GET /brain/page/<域>/<相对路径>：这一页的详情；也认大脑根目录的页（/brain/page/USER.md）。

        先按斜杠切开、再逐段解码：编码过的斜杠（%2F）变不出新的一段路径，跟交付物的 /d/ 路由同一个规矩。
        """
        raw_domain, separator, raw_path = raw_rest.partition("/")
        if not separator:
            name = unquote(raw_rest)
            if name.endswith(".md"):
                try:
                    page = brainview.render_root_page(self.server.home, name)
                except brainview.BadName as error:
                    self.error_page(400, str(error))
                    return
                except brainview.NotFound as error:
                    self.error_page(404, str(error))
                    return
                except brainview.BrainViewError as error:
                    self.error_page(403, str(error))
                    return
                self.brain_html(200, page)
                return
            self.error_page(404, "这里没有这个东西。")
            return
        if not raw_path:
            self.error_page(404, "这里没有这个东西。")
            return
        domain = unquote(raw_domain)
        relpath = "/".join(unquote(part) for part in raw_path.split("/"))
        try:
            if domain == "ziliao":
                page = workbench_pages.render_ziliao_detail(self.server.home, relpath)
            elif domain == "dongcha":
                page = workbench_pages.render_dongcha_detail(self.server.home, relpath)
            else:
                page = brainview.render_page(self.server.home, domain, relpath)
        except brainview.BadName as error:
            self.error_page(400, str(error))
            return
        except brainview.NotFound as error:
            self.error_page(404, str(error))
            return
        except brainview.BrainViewError as error:
            self.error_page(403, str(error))
            return
        self.brain_html(200, page)

    def answer_json(self, status: int, data: dict[str, Any]) -> None:
        self.answer(status, "application/json; charset=utf-8", json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _same_origin(self) -> bool:
        """只接受本机工作台同源页面发来的 POST（防跨站请求与 DNS 重绑定，不混配 127.0.0.1 与 localhost）。"""
        port = self.server.server_address[1]
        valid_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in valid_hosts:
            return False
        expected_origin = f"http://{host}"
        origin = (self.headers.get("Origin") or "").strip().lower()
        if origin:
            return origin == expected_origin
        referer = (self.headers.get("Referer") or "").strip().lower()
        return referer.startswith(expected_origin + "/") or referer == expected_origin

    def do_POST(self) -> None:  # noqa: N802 —— 名字是标准库定的
        """工作台是只读视图；所有任务和修改都由 Agent 发起。"""
        self.answer_json(404, {"ok": False, "错误": "这里没有这个接口。"})

    def read_json_body(self, max_bytes: int) -> dict[str, Any] | None:
        """把 POST 的身体读成一个 JSON 对象：同源、格式、大小、合法性一道道过，哪道不过就照实回绝、返回 None。

        审查页与逐字稿页的两个回写接口共用这一套——它们都只接受工作台本页发来的提交。
        """
        if not self._same_origin():
            self.answer_json(403, {"ok": False, "错误": "只接受工作台本页发来的提交（跨站请求已拒绝）。"})
            return None
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            self.answer_json(415, {"ok": False, "错误": "提交格式必须是 application/json。"})
            return None
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            self.answer_json(400, {"ok": False, "错误": "请求长度看不懂。"})
            return None
        if length <= 0:
            self.answer_json(400, {"ok": False, "错误": "提交的内容是空的。"})
            return None
        if length > max_bytes:
            self.answer_json(413, {"ok": False, "错误": "提交内容太大，拒绝写入。"})
            return None
        try:
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            self.answer_json(400, {"ok": False, "错误": "提交的内容不是合法的 JSON。"})
            return None
        if not isinstance(payload, dict):
            self.answer_json(400, {"ok": False, "错误": "提交的内容应该是一个 JSON 对象。"})
            return None
        return payload

    def post_zhuizigao_save(self) -> None:
        """逐字稿页点「保存为新一版」：把页面上的稿子存成下一版（大脑一页 + 交付物一页），返回它的地址。

        真正的保存逻辑在 zhuizigao 里：票 40 的 save_from_workbench 合进来就用它；还没有就用 save 兜底——
        两边出来的是同一种结果（大脑一页、工作台一页、新版号），接口的返回形状不变。
        """
        payload = self.read_json_body(MAX_ZHUIZIGAO_POST_BYTES)
        if payload is None:
            return
        home = self.server.home
        skill = self.server.repo / "skills" / "xiegao" / "mmb-zhuizigao"
        save_from_workbench = getattr(zhuizigao, "save_from_workbench", None)
        try:
            if callable(save_from_workbench):
                params = inspect.signature(save_from_workbench).parameters
                accepts_skill = "skill" in params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
                )
                kwargs: dict[str, Any] = {"home": home, "skill": skill} if accepts_skill else {"home": home}
                result = save_from_workbench(payload, **kwargs)
            else:
                result = self._save_zhuizigao_fallback(payload, home, skill)
        except zhuizigao.ScriptError as error:
            self.answer_json(400, {"ok": False, "错误": str(error)})
            return
        except (deliverable.DeliverableError, OSError) as error:
            self.answer_json(500, {"ok": False, "错误": f"保存时出了问题（{error}）。"})
            return
        if not isinstance(result, dict):
            self.answer_json(500, {"ok": False, "错误": "保存接口返回格式异常。"})
            return
        if result.get("ok") is False:
            self.answer_json(400, result)
            return
        self.answer_json(200, {"ok": True, **result})

    @staticmethod
    def _save_zhuizigao_fallback(payload: dict[str, Any], home: Path, skill: Path) -> dict[str, Any]:
        """票 40 还没合进来时的兜底：照逐字稿脚本 --save 的同一条流水线把稿子存成下一版。

        返回与 save_from_workbench 一样的形状：稿号、版本、入口地址——前端只管刷新菜单。
        """
        draft = zhuizigao.parse_draft(payload, "提交的内容")
        reviewed = zhuizigao.review(home, skill, draft)
        plan = reviewed.plan
        page_path = zhuizigao.page_at(home, plan)
        html_page = zhuizigao.render(home, draft, reviewed)
        problems = deliverable.self_contained(html_page)
        if problems:
            raise zhuizigao.ScriptError("渲染出来的页面不符合交付物契约：" + "；".join(problems))
        brain.fix_typo(brain.folder(home))
        project_serial = zhuizigao.resolve_project(home, draft)
        brain.write(page_path, zhuizigao.page_text(draft, reviewed, project_serial))
        manifest = {
            "标题": draft.title,
            "类型": "逐字稿",
            "日期": brain.today(),
            "入口文件": "index.html",
            "skill": zhuizigao.SKILL,
            "版本": plan.version,
            "编号": plan.serial,
            "大脑页面": [f"brain/{brain.SCRIPT_DOMAIN}/{page_path.name}"],
        }
        if project_serial:
            manifest["项目"] = project_serial
        try:
            placed = deliverable.write(home, zhuizigao.SKILL, f"{plan.serial}-v{plan.version}", manifest, html_page)
        except (deliverable.DeliverableError, OSError):
            zhuizigao.take_back(page_path)  # 页面没写成，大脑里也别留下这一版（照 --save 的同一规矩）
            raise
        if project_serial:
            from . import xiangmu as xiangmu_lib

            try:
                xiangmu_lib.attach(
                    home,
                    project_serial,
                    brain_page=f"brain/{brain.SCRIPT_DOMAIN}/{page_path.name}",
                    manifest=placed / deliverable.MANIFEST,
                )
            except xiangmu_lib.XiangmuError as error:
                raise zhuizigao.ScriptError(f"稿子存好了，但项目页没挂上：{error}") from error
        try:
            brain.log(home, "逐字稿", f"写好了《{draft.title}》第 {plan.version} 版（工作台页面保存）")
        except brain.BrainError:
            pass  # 留痕是顺手的一步，记不上不挡住保存
        return {
            "稿号": plan.serial,
            "版本": plan.version,
            "入口地址": f"/d/{zhuizigao.SKILL}/{plan.serial}-v{plan.version}/index.html",
            "提示": f"已保存为《{draft.title}》第 {plan.version} 版；左边菜单刷新一下就能看到。",
        }

    def post_fupan_tags(self) -> None:
        """复盘台账里点改标签：校验同源、编号与标签合法后，写回大脑内容记录。"""
        payload = self.read_json_body(MAX_FUPAN_POST_BYTES)
        if payload is None:
            return
        serial = payload.get("记录")
        if not isinstance(serial, str) or not serial.strip():
            self.answer_json(400, {"ok": False, "错误": "缺少内容记录编号。"})
            return
        if "标签" not in payload or not isinstance(payload.get("标签"), list):
            self.answer_json(400, {"ok": False, "错误": "标签要写成一组文字。"})
            return
        try:
            tags = fupan.update_tags(self.server.home, serial, payload.get("标签"))
        except fupan.FupanNotFound as error:
            self.answer_json(404, {"ok": False, "错误": str(error)})
            return
        except fupan.FupanError as error:
            self.answer_json(400, {"ok": False, "错误": str(error)})
            return
        except OSError as error:
            self.answer_json(500, {"ok": False, "错误": f"标签写回时出了问题（{error}）。"})
            return
        self.answer_json(200, {"ok": True, "标签": list(tags), "提示": "标签已保存。"})

    def post_shencha_marks(self) -> None:
        payload = self.read_json_body(MAX_POST_BYTES)
        if payload is None:
            return
        given_project = payload.get("project")
        if not isinstance(given_project, str) or not given_project.strip():
            self.answer_json(400, {"ok": False, "错误": "缺少工程目录（project）。"})
            return
        try:
            resolved = Path(given_project).expanduser().resolve()
        except OSError:
            self.answer_json(403, {"ok": False, "错误": "工程目录无效。"})
            return
        if resolved not in allowed_shencha_projects(self.server.home) or not (resolved / "probe.json").is_file():
            self.answer_json(403, {"ok": False, "错误": "这个目录不在已出过审查页的剪辑工程白名单里，拒绝写入。"})
            return
        raw_marks = payload.get("marks")
        if not isinstance(raw_marks, list) or not raw_marks:
            self.answer_json(400, {"ok": False, "错误": "还没有标任何一处。"})
            return
        cleaned: list[dict[str, Any]] = []
        for entry in raw_marks:
            if not isinstance(entry, dict):
                self.answer_json(400, {"ok": False, "错误": "有一条标记不是对象。"})
                return
            action = str(entry.get("action", "")).strip()
            if action not in ("cut", "restore"):
                self.answer_json(400, {"ok": False, "错误": f"不认识的动作「{action}」（只认 cut 或 restore）。"})
                return
            try:
                start = float(entry["from"])
                end = float(entry["to"])
            except (KeyError, TypeError, ValueError):
                self.answer_json(400, {"ok": False, "错误": "标记里缺少有效的起止秒数（from / to）。"})
                return
            if not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end <= start:
                self.answer_json(400, {"ok": False, "错误": f"标记区间不对：{start}–{end} 秒。"})
                return
            item: dict[str, Any] = {
                "action": action,
                "from": round(start, 3),
                "to": round(end, 3),
                "text": str(entry.get("text", "")),
                "source": "selection" if entry.get("source") == "selection" else "row",
            }
            if entry.get("kind"):
                item["kind"] = str(entry["kind"])
            cleaned.append(item)
        record = {
            "版本": 1,
            "提交时间": datetime.now().isoformat(timespec="seconds"),
            "状态": "待处理",
            "工程": str(resolved),
            "marks": cleaned,
        }
        target = resolved / MARKS_FILE
        try:
            with _MARKS_LOCK:
                atomic.write(target, (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        except OSError as error:
            self.answer_json(500, {"ok": False, "错误": f"写不进工程目录（{error.strerror or error}）。"})
            return
        self.answer_json(
            200,
            {
                "ok": True,
                "路径": str(target),
                "条数": len(cleaned),
                "提示": f"已提交 {len(cleaned)} 处标记到工程目录。回到 AI 对话里说「按我标出的继续剪」就行。",
            },
        )

    def answer(self, status: int, kind: str, body: bytes) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            if kind.startswith("text/html"):
                # 提词器页在内容区的 iframe 里要开麦克风；只对本机（self）放行。
                self.send_header("Permissions-Policy", "microphone=(self), geolocation=()")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass  # 会员半路关了页面：不算事

    def deliver(self, path: str) -> None:
        """端出交付物目录里的一个文件：/d/<skill 名>/<编号-v版本>/<文件名>。目录之外的一律 404。

        带着 Range 头的按段给（206）：视频在审查页里拖着看靠的是它。大件不整个读进内存，一块一块送。
        """
        parts = [unquote(part) for part in path[len("/d/") :].split("/")]
        root = deliverable.folder(self.server.home)
        target: Path | None = None
        if len(parts) == 3:
            skill, folder_name, file_name = parts
            if SKILL_NAME.match(skill) and deliverable.SAFE_NAME.match(folder_name) and _file_name(file_name):
                candidate = root / skill / folder_name / file_name
                try:
                    if candidate.is_file() and candidate.resolve().is_relative_to(root.resolve()):
                        target = candidate
                except OSError:
                    target = None
        if target is None:
            self.error_page(404, "这里没有这个东西。")
            return
        self.answer_file(target)

    def deliver_asset(self, path: str) -> None:
        """端出提词器页的运行资产：/assets/<skill 名>/<文件名>，从这份 Make Money Buddy 的 skill 目录读。

        只认 ASSET_DIRS 里列出的 skill 与它们目录下的单个文件；别的 skill、路径、隐藏件一律 404。
        同样支持 Range：WASM 与模型文件不小，浏览器分块取更稳。
        """
        parts = [unquote(part) for part in path[len("/assets/") :].split("/")]
        target: Path | None = None
        if len(parts) == 2:
            skill, file_name = parts
            declared = ASSET_DIRS.get(skill)
            if declared is not None and file_name in declared[1] and _file_name(file_name):
                base = (self.server.repo / declared[0]).resolve()
                candidate = base / file_name
                try:
                    if candidate.is_file() and candidate.resolve().is_relative_to(base):
                        target = candidate
                except OSError:
                    target = None
        if target is None:
            self.error_page(404, "这里没有这个东西。")
            return
        self.answer_file(target)

    def answer_file(self, target: Path) -> None:
        """把一个文件端出去，带 Range 时按段给（206）。"""
        try:
            size = target.stat().st_size
        except OSError:
            self.answer(404, "text/plain; charset=utf-8", "这个东西读不出来。\n".encode("utf-8"))
            return
        span = requested_span(self.headers.get("Range"), size)
        if span == "不合适":
            try:
                self.send_response(416)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Range", f"bytes */{size}")
                body = "要的这一段给不了。\n".encode("utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass
            return
        start, end = span if isinstance(span, tuple) else (0, size - 1)
        self.send_file(target, start, end, size, partial=isinstance(span, tuple))

    def send_file(self, target: Path, start: int, end: int, size: int, partial: bool) -> None:
        """把 target 的 [start, end] 这一段送出去（含 end）；partial 时回 206 并带 Content-Range。"""
        kind = TYPES.get(target.suffix.lower(), "application/octet-stream")
        length = max(end - start + 1, 0)
        try:
            with target.open("rb") as reading:
                reading.seek(start)
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(length))
                self.send_header("Accept-Ranges", "bytes")
                if kind.startswith("text/html"):
                    # 提词器页自己就是一个 HTML：直接打开或在 iframe 里都要能开麦克风；只对本机放行。
                    self.send_header("Permissions-Policy", "microphone=(self), geolocation=()")
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                left = length
                while left > 0:
                    chunk = reading.read(min(CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except OSError:
            pass  # 文件半路读不动、或会员半路关了页面：都不算事


class WorkbenchServer(ThreadingHTTPServer):
    """只绑 127.0.0.1 的工作台服务。home 是会员的家目录；菜单实时读它下面的交付物。

    repo 是这份 Make Money Buddy 的目录：提词器页的运行资产从它的 skill 目录里端出来（不复制进交付物）。

    非 Windows 上保留地址复用，旧进程刚停时浏览器连接留下的 TIME_WAIT / FIN_WAIT 不会把同一个
    地址卡住。macOS 实测第二个监听仍会被拒绝；Windows 的复用语义不同，保持关闭，避免顶掉别的服务。
    关掉它，端口被占时 bind 会老老实实报 EADDRINUSE，run() 才能挨着往后试。
    """

    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def __init__(self, home: Path, port: int, repo: Path | None = None) -> None:
        self.home = home
        self.repo = (repo or default_repo()).resolve()
        super().__init__(("127.0.0.1", port), Handler)


def default_repo() -> Path:
    """这份 Make Money Buddy 的目录（mmb/ 的上一级）。"""
    return Path(__file__).resolve().parents[1]


def start(home: Path, port: int = 0, repo: Path | None = None) -> WorkbenchServer:
    """把服务起起来（port 0 是由系统挑一个空闲端口，测试用），返回服务本身。端口被占时抛 OSError。"""
    return WorkbenchServer(home, port, repo)


def already_running(port: int, timeout: float = 2.0) -> bool:
    """占用端口的是不是当前版本的 MMB 工作台。"""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        conn.request("GET", "/api/version")
        response = conn.getresponse()
        body = response.read()
        conn.close()
    except (OSError, http.client.HTTPException):
        return False  # 连不上、超时，或者对面说的根本不是 HTTP：都当「不是我们的工作台」
    if response.status != 200:
        return False
    try:
        data = json.loads(body.decode("utf-8"))
    except ValueError:
        return False
    return isinstance(data, dict) and data.get("工作台") == MARKER and data.get("版本") == BUILD_VERSION


def _service_state(home: Path) -> Path:
    return home.expanduser() / ".mmb" / "workbench.json"


def _owned_process(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if os.name == "nt":
            command = (
                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"
            )
            text = subprocess.run(
                ["powershell", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
        else:
            text = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=2).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return (
        "mmb.workbench" in text
        or ("install.py" in text and "workbench" in text)
        or ("workbench" in text and "make-money-buddy" in text)
    )


def _replace_old(home: Path, port: int) -> bool:
    """只结束由本机 MMB 登记、且命令确实是工作台的旧进程。"""
    try:
        data = json.loads(_service_state(home).read_text(encoding="utf-8"))
        pid = int(data.get("pid") or 0)
    except (OSError, ValueError, TypeError):
        return False
    if int(data.get("port") or 0) != port or not _owned_process(pid):
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    for _ in range(30):
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.1)
    return False


def open_browser(address: str, timeout: float = 5.0) -> bool:
    """顺手把浏览器打开；开不了（没图形界面的机器）就返回 False，由会员自己把地址粘进去。

    叫浏览器这件事在 macOS 上偶尔会一直不回话（headless 的 CI、没登录桌面会话的机器）。
    放到后台线程里等一小会儿：它卡住也不挡住工作台起来——地址已经先打印给会员了。
    """
    answer: list[bool] = []

    def attempt() -> None:
        try:
            answer.append(bool(webbrowser.open(address)))
        except Exception:  # noqa: BLE001 —— 打不开浏览器不挡正事：地址已经说给会员了
            answer.append(False)

    worker = threading.Thread(target=attempt, daemon=True)
    worker.start()
    worker.join(timeout)
    return bool(answer and answer[0])


# 用法说明在 mmb/usage.py 的 workbench_usage()：install.py 的参数解析用它，这里不重复一份。
def run(repo: Path, home: Path, port: int | None, no_open: bool, notice: str | None = None) -> int:
    """`install.py workbench` 的全部：起服务、说地址、开浏览器，直到会员按 Ctrl+C。返回退出码。

    参数已经由 install.py 的参数解析器读过（用法说明是 mmb/usage.py 的 workbench_usage()）：port 是会员指定的端口
    （None 用默认）。notice 是更新提醒；None 时照老规矩查一次（一天最多一次，连不上静默，不挡住打开工作台）。
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    wanted = DEFAULT_PORT if port is None else port
    if not 1 <= wanted <= 65535:
        print(f"端口要写 1 到 65535 之间的数字，收到的是 {wanted}。")
        return 2
    if notice is None:
        notice = update.greet_on_start(home, repo)
    if notice:
        print(notice)
        print()
    if not deliverable.folder(home).is_dir():
        print("你还没有任何交付物。工作台照样打开：左边会一直列出创作台的各个入口，还没内容的地方会直接告诉你下一步怎么做。")
        print()
    server: WorkbenchServer | None = None
    current = wanted
    for _ in range(PORT_TRIES):
        try:
            server = start(home, current, repo)
            break
        except OSError as error:
            if not address_in_use(error):
                print(f"工作台起不来：{error.strerror or error}。")
                return 1
            if already_running(current):
                address = f"http://127.0.0.1:{current}/"
                print(f"工作台已经开着了，不用再起一个：{address}", flush=True)
                if not no_open:
                    open_browser(address)
                return 0
            if _replace_old(home, current):
                try:
                    server = start(home, current, repo)
                    break
                except OSError:
                    pass
            current += 1
    if server is None:
        print(f"从 {wanted} 起连着 {PORT_TRIES} 个端口都被占着。看看是什么在占，或者用 --port 另指定一个。")
        return 1
    actual = server.server_address[1]
    _service_state(home).parent.mkdir(parents=True, exist_ok=True)
    atomic.write(
        _service_state(home),
        json.dumps({"pid": os.getpid(), "port": actual, "版本": BUILD_VERSION}, ensure_ascii=False).encode("utf-8"),
    )
    address = f"http://127.0.0.1:{actual}/"
    print("工作台开好了（本机服务）：")
    # 地址先冲出去：后面就算叫浏览器卡住、或者会员马上按了 Ctrl+C，地址也已经看得到。
    print(f"  {address}", flush=True)
    if not no_open:
        if open_browser(address):
            print("浏览器已经替你打开；没有的话，把上面这个地址粘到浏览器里。")
        else:
            print("没能替你打开浏览器：把上面这个地址粘到浏览器里就行。")
    print("关掉它：回到这个窗口按 Ctrl+C。", flush=True)  # 服务要一直跑下去：地址先冲出去，别留在缓冲里
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            state = json.loads(_service_state(home).read_text(encoding="utf-8"))
            if int(state.get("pid") or 0) == os.getpid():
                _service_state(home).unlink(missing_ok=True)
        except (OSError, ValueError, TypeError):
            pass
    print()
    print("工作台已经停下来。下次想再打开，还是这条命令。")
    return 0
