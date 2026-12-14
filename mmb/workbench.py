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
import http.client
import inspect
import json
import math
import re
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from . import atomic, brain, brainview, deliverable, ticiqi, update, workbench_pages, xiangmu, zhuizigao
from .manifest import SKILL_NAME

# 默认从这个端口起；被占了就挨着往后试这么多个。
DEFAULT_PORT = 8765
PORT_TRIES = 20

# 菜单 JSON 里的记号：占用着端口的那个服务是不是我们自己的工作台，靠它认。
MARKER = "MMB"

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
}

# 提词器页的运行资产：由工作台从 skill 目录端出来，不复制进每一份交付物。
# 页面按 /assets/<skill 名>/<文件名> 引用；只认这一张表里的目录与文件名，别的 skill、别的文件都没有这条路。
ASSET_DIRS: dict[str, tuple[Path, frozenset[str]]] = {
    "mmb-ticiqi": (Path("skills") / "zhizuo" / "mmb-ticiqi" / "assets" / "runtime", frozenset(ticiqi.RUNTIME_FILES))
}

# 审查页的本地回写接口：只绑 127.0.0.1，校验同源 + 已出审查页的工程目录白名单，把网页标记写进 <工程>/review-marks.json。
SHENCHA_MARKS_API = "/api/shencha/marks"
SHENCHA_SKILL = "mmb-jianji-koubo"
MARKS_FILE = "review-marks.json"
MAX_POST_BYTES = 1024 * 1024
_MARKS_LOCK = threading.Lock()

# 逐字稿页的本地回写接口：改完点「保存为新一版」，同源校验后委托 zhuizigao 存成下一版（票 43）。
ZHUIZIGAO_SAVE_API = "/api/zhuizigao/save"
MAX_ZHUIZIGAO_POST_BYTES = 2 * 1024 * 1024

# 大脑记录浏览的页面：样式与脚本全内联，里面的内容是会员自己的记录——不许任何脚本从别处来。
BRAIN_CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"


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

    「块」是左菜单固定的四块（项目 / 关于我 / 我的大脑 / 全部产物）；「组」保留原交付物按类型的分组，
    供旧客户端与测试读取；「未归类」列出没挂项目的产物。
    """
    grouped, complaints = scan(home)
    unclassified = workbench_pages.unclassified_items(home)
    return {
        "工作台": MARKER,
        "块": workbench_pages.menu_blocks(home, grouped),
        "组": grouped,
        "未归类": unclassified,
        "读不出来": complaints,
    }


# ---- 壳页面：顶部 + 左侧菜单 + 内容区（一个 iframe）。样式与脚本内联 ----

SHELL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MMB 工作台</title>
<style>
:root{--paper:#ffffff;--ink:#1f2328;--muted:#59636e;--line:#d8dee4;--soft:#f6f8fa;--accent:#0969da;--on:#ffffff}
@media (prefers-color-scheme:dark){:root{--paper:#0d1117;--ink:#e6edf3;--muted:#8d96a0;--line:#30363d;--soft:#010409;--accent:#4493f8;--on:#0d1117}}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{display:flex;flex-direction:column;background:var(--soft);color:var(--ink);font:15px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif}
.top{display:flex;align-items:center;gap:12px;padding:10px 16px;background:var(--paper);border-bottom:1px solid var(--line)}
.top h1{margin:0;font-size:17px}
.top .sub{color:var(--muted);font-size:13px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.top .spacer{flex:1}
button{font:inherit;font-size:13px;padding:3px 12px;border:1px solid var(--line);border-radius:6px;background:var(--soft);color:var(--ink);cursor:pointer}
button:hover{border-color:var(--muted)}
#menu-toggle{display:none}
.main{flex:1;display:flex;min-height:0}
.side{width:290px;flex:none;overflow-y:auto;background:var(--paper);border-right:1px solid var(--line);padding:10px 0 30px}
.side .empty{padding:18px 16px;color:var(--muted)}
.group h2{margin:0;padding:12px 16px 4px;font-size:13px;color:var(--muted);letter-spacing:.08em}
.group h3{margin:0;padding:10px 16px 2px;font-size:12.5px;color:var(--muted);font-weight:600}
.nav{display:flex;flex-direction:column;padding:5px 16px;cursor:pointer;border-left:3px solid transparent}
.nav:hover{background:var(--soft)}
.nav.on{border-left-color:var(--accent);background:var(--soft)}
.nav-title{font-size:14px;font-weight:600}
.nav-note{font-size:12px;color:var(--muted)}
.item{padding:6px 16px 2px;font-weight:600;cursor:pointer}
.item small{font-weight:400;color:var(--muted)}
.ver{display:flex;gap:8px;padding:3px 16px 3px 28px;font-size:13.5px;color:var(--muted);cursor:pointer;border-left:3px solid transparent}
.ver .now{color:var(--accent);font-size:12px;border:1px solid var(--accent);border-radius:999px;padding:0 7px;line-height:1.5;align-self:center}
.ver:hover{background:var(--soft)}
.ver.on{border-left-color:var(--accent);background:var(--soft);color:var(--ink)}
.item.on{color:var(--accent)}
details.fold{margin:6px 0 0;border-top:1px solid var(--line)}
details.fold > summary{cursor:pointer;padding:12px 16px 6px;font-size:13px;color:var(--muted);letter-spacing:.08em;list-style:none;display:flex;align-items:center;gap:6px}
details.fold > summary::-webkit-details-marker{display:none}
details.fold > summary::before{content:"▸";font-size:11px}
details.fold[open] > summary::before{content:"▾"}
details.fold .item{padding-left:22px}
details.fold .ver{padding-left:32px}
details.fold .nav{padding-left:22px}
.note{padding:14px 16px 0;font-size:13px;color:var(--muted)}
.content{flex:1;min-width:0;display:flex;flex-direction:column}
.content iframe{flex:1;width:100%;border:0;background:var(--paper)}
.blank{margin:auto;padding:30px;color:var(--muted);text-align:center;max-width:34em}
.blank h2{color:var(--ink);font-size:17px}
@media (max-width:720px){
  #menu-toggle{display:inline-block}
  .side{position:fixed;z-index:9;top:47px;bottom:0;left:0;transform:translateX(-100%);transition:transform .15s ease-out;box-shadow:0 0 24px rgba(0,0,0,.25)}
  .side.open{transform:none}
}
</style>
</head>
<body>
<header class="top">
<button type="button" id="menu-toggle">菜单</button>
<h1>MMB 工作台</h1>
<span class="sub" id="where"></span>
<span class="spacer"></span>
<button type="button" id="refresh">刷新</button>
</header>
<div class="main">
<nav class="side" id="side"></nav>
<div class="content" id="content"></div>
</div>
<script>
(function () {
  var side = document.getElementById("side");
  var content = document.getElementById("content");
  var where = document.getElementById("where");
  var blank =
    '<div class="blank"><h2>从左边挑一项</h2>' +
    "<p>项目、关于我和我的大脑都在左边；写出来的逐字稿、做好的报告在「全部产物」里。</p>" +
    "<p>回到你正在用的 AI 软件，说一句「帮我写逐字稿」就有了第一份。</p></div>";

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = text; }
    return node;
  }
  function pick(link, addr) {
    var frame = content.querySelector("iframe");
    if (!frame) {
      content.textContent = "";
      frame = el("iframe");
      frame.setAttribute("title", "内容区");
      // 提词器页要用麦克风（只在本机处理）；同源 iframe 也显式放行，全屏按钮才能用。
      frame.setAttribute("allow", "microphone; fullscreen");
      frame.setAttribute("allowfullscreen", "");
      content.appendChild(frame);
    }
    frame.src = addr;
    var chosen = side.querySelectorAll(".on"), index;
    for (index = 0; index < chosen.length; index++) { chosen[index].classList.remove("on"); }
    link.classList.add("on");
    document.getElementById("side").classList.remove("open");
  }
  function navLine(item, box, cls) {
    var line = el("div", null, cls || "nav");
    line.appendChild(el("span", item["标题"], "nav-title"));
    if (item["说明"]) { line.appendChild(el("span", item["说明"], "nav-note")); }
    if (item["地址"]) {
      line.setAttribute("data-addr", item["地址"]);
      line.addEventListener("click", function () { pick(line, item["地址"]); });
    }
    box.appendChild(line);
    return line;
  }
  function render(data) {
    where.textContent = data["目录"] || "";
    side.textContent = "";
    var blocks = data["块"] || [];
    var first = null;
    blocks.forEach(function (block) {
      if (block["折叠"]) {
        var fold = document.createElement("details");
        fold.className = "fold";
        fold.appendChild(el("summary", block["名称"]));
        var groups = block["组"] || [];
        groups.forEach(function (group) {
          var items = group["项"] || [];
          if (!items.length) { return; }  // 空分类不显示
          var box = el("div", null, "group");
          box.appendChild(el("h3", group["类型"]));
          items.forEach(function (item) {
            var head = el("div", null, "item");
            head.appendChild(document.createTextNode(item["标题"]));
            head.appendChild(el("small", "　" + item["编号"]));
            box.appendChild(head);
            (item["版本"] || []).forEach(function (one) {
              var line = el("div", null, "ver");
              line.appendChild(el("span", "第 " + one["版本"] + " 版 · " + one["日期"]));
              if (one["当前"]) { line.appendChild(el("span", "当前", "now")); }
              line.title = one["摘要"] || "";
              line.setAttribute("data-addr", one["地址"]);
              line.addEventListener("click", function () { pick(line, one["地址"]); });
              box.appendChild(line);
              if (!first) { first = { line: line, addr: one["地址"] }; }
            });
          });
          fold.appendChild(box);
        });
        var loose = block["未归类"] || [];
        if (loose.length) {
          var looseBox = el("div", null, "group");
          looseBox.appendChild(el("h3", "未归类"));
          loose.forEach(function (one) { navLine(one, looseBox, "ver"); });
          fold.appendChild(looseBox);
        }
        if (!groups.length && !loose.length) {
          fold.appendChild(el("p", "还没有产物。", "empty"));
        }
        side.appendChild(fold);
      } else {
        var blockBox = el("div", null, "group");
        blockBox.appendChild(el("h2", block["名称"]));
        (block["项"] || []).forEach(function (item) {
          var line = navLine(item, blockBox, "nav");
          if (!first) { first = { line: line, addr: item["地址"] }; }
        });
        side.appendChild(blockBox);
      }
    });
    (data["读不出来"] || []).forEach(function (bad) {
      side.appendChild(el("p", "有一份交付物读不出来：" + bad, "note"));
    });
    content.innerHTML = blank;
    if (first) { pick(first.line, first.addr); }
  }
  function load(wantedAddr) {
    fetch("menu.json", { cache: "no-store" }).then(function (answer) {
      return answer.json();
    }).then(function (data) {
      render(data);
      if (typeof wantedAddr === "string" && wantedAddr.charAt(0) === "/") {
        var links = side.querySelectorAll("[data-addr]"), i;
        for (i = 0; i < links.length; i++) {
          if (links[i].getAttribute("data-addr") === wantedAddr) { pick(links[i], wantedAddr); break; }
        }
      }
    }, function () {
      content.innerHTML = '<div class="blank"><h2>菜单没读出来</h2><p>点一下上面的「刷新」再试。</p></div>';
    });
  }
  window.mmbRefreshMenu = load;
  window.addEventListener("message", function (event) {
    if (event.origin !== window.location.origin) { return; }
    var data = event.data;
    if (!data || typeof data !== "object") { return; }
    if (data.type === "mmb:refresh-menu" || data.type === "mmb:zhuizigao-saved" || data.refresh === true) {
      load(data.addr || data["入口地址"] || "");
    }
  });
  document.getElementById("refresh").addEventListener("click", function () { load(); });
  document.getElementById("menu-toggle").addEventListener("click", function () {
    document.getElementById("side").classList.toggle("open");
  });
  load();
})();
</script>
</body>
</html>
"""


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

    def do_GET(self) -> None:  # noqa: N802 —— 名字是标准库定的
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            self.answer(200, "text/html; charset=utf-8", SHELL.encode("utf-8"))
            return
        if path == "/menu.json":
            listing = dict(menu(self.server.home))
            listing["目录"] = str(deliverable.folder(self.server.home))
            self.answer(200, "application/json; charset=utf-8", json.dumps(listing, ensure_ascii=False).encode("utf-8"))
            return
        if path == "/api/brain/menu":
            listing = {"工作台": MARKER, "域": brainview.menu_data(self.server.home)}
            self.answer(200, "application/json; charset=utf-8", json.dumps(listing, ensure_ascii=False).encode("utf-8"))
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
        if path == "/brain":
            self.simple_page(workbench_pages.render_brain)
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
        self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))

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

    def simple_page(self, renderer: Any) -> None:
        """端出一个只读页面（项目列表、关于我、我的大脑总览等）；读不了如实回 500，不甩 traceback。"""
        try:
            page = renderer(self.server.home)
        except OSError as error:
            self.answer(500, "text/plain; charset=utf-8", f"页面暂时打不开（{error.strerror or error}）。\n".encode("utf-8"))
            return
        self.brain_html(200, page)

    def project_page(self, raw_serial: str) -> None:
        """GET /projects/<编号>：一个项目页。编号不合规矩 400，大脑里没有这一项 404。"""
        if "/" in raw_serial or not raw_serial:
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
            return
        serial = unquote(raw_serial)
        if not xiangmu.PAGE_PATTERN.match(serial):
            self.answer(400, "text/plain; charset=utf-8", "项目编号要写成 p001 这样的样子。\n".encode("utf-8"))
            return
        try:
            page = workbench_pages.render_project(self.server.home, serial)
        except xiangmu.XiangmuError as error:
            self.answer(404, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except OSError as error:
            self.answer(500, "text/plain; charset=utf-8", f"页面暂时打不开（{error.strerror or error}）。\n".encode("utf-8"))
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
            self.answer(500, "text/plain; charset=utf-8", f"页面暂时打不开（{error.strerror or error}）。\n".encode("utf-8"))
            return
        self.brain_html(200, page)

    def sucai_detail(self, raw_identifier: str) -> None:
        """GET /brain/sucai/<编号>：一条素材的详情页。编号不规矩 400，素材库里没有 404。"""
        if "/" in raw_identifier or not raw_identifier:
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
            return
        identifier = unquote(raw_identifier)
        if not workbench_pages.sucai_identifier_ok(identifier):
            self.answer(400, "text/plain; charset=utf-8", "素材编号不合规矩。\n".encode("utf-8"))
            return
        try:
            page = workbench_pages.render_sucai_detail(self.server.home, identifier)
        except workbench_pages.SucaiNotFound as error:
            self.answer(404, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except OSError as error:
            self.answer(500, "text/plain; charset=utf-8", f"页面暂时打不开（{error.strerror or error}）。\n".encode("utf-8"))
            return
        self.brain_html(200, page)

    def brain_list(self, raw_domain: str) -> None:
        """GET /brain/list/<域>：这一域的表格页。名字不合规矩 400；大脑里没有这个域 404。"""
        if "/" in raw_domain:
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
            return
        domain = unquote(raw_domain)
        try:
            page = brainview.render_list(self.server.home, domain)
        except brainview.BadName as error:
            self.answer(400, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except brainview.NotFound as error:
            self.answer(404, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except brainview.BrainViewError as error:
            self.answer(403, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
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
                    self.answer(400, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
                    return
                except brainview.NotFound as error:
                    self.answer(404, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
                    return
                except brainview.BrainViewError as error:
                    self.answer(403, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
                    return
                self.brain_html(200, page)
                return
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
            return
        if not raw_path:
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
            return
        domain = unquote(raw_domain)
        relpath = "/".join(unquote(part) for part in raw_path.split("/"))
        try:
            page = brainview.render_page(self.server.home, domain, relpath)
        except brainview.BadName as error:
            self.answer(400, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except brainview.NotFound as error:
            self.answer(404, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
            return
        except brainview.BrainViewError as error:
            self.answer(403, "text/plain; charset=utf-8", f"{error}\n".encode("utf-8"))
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
        path = urlsplit(self.path).path
        if path == SHENCHA_MARKS_API:
            self.post_shencha_marks()
            return
        if path == ZHUIZIGAO_SAVE_API:
            self.post_zhuizigao_save()
            return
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
                "提示": f"已提交 {len(cleaned)} 处标记到工程目录。回到 AI 对话里说「按我网页上标的继续剪」就行。",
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
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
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
            self.answer(404, "text/plain; charset=utf-8", "这里没有这个东西。\n".encode("utf-8"))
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

    allow_reuse_address 必须是 False：Windows 与部分 BSD/macOS 上，带 SO_REUSEADDR 的第二个 bind
    能把别人正占着的端口「抢」过来，于是端口被占时我们不但不换下一个，还会把别人的服务顶掉。
    关掉它，端口被占时 bind 会老老实实报 EADDRINUSE，run() 才能挨着往后试。
    """

    allow_reuse_address = False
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
    """占用着这个端口的是不是我们自己的工作台：问一句 /menu.json，认记号。"""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        conn.request("GET", "/menu.json")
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
    return isinstance(data, dict) and data.get("工作台") == MARKER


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
        print("你还没有任何交付物。工作台照样打开：写出第一份逐字稿（说「帮我写逐字稿」），它就会出现在左边的菜单里。")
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
            current += 1
    if server is None:
        print(f"从 {wanted} 起连着 {PORT_TRIES} 个端口都被占着。看看是什么在占，或者用 --port 另指定一个。")
        return 1
    actual = server.server_address[1]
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
    print()
    print("工作台已经停下来。下次想再打开，还是这条命令。")
    return 0
