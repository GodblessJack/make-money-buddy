#!/usr/bin/env python3
"""动画·苍述版（mmb-donghua-cangshu）自己的工作台「选单页」生成器。

完全独立于其他动画版本：只摆苍述版自己的 10 套 3:4 画风主题，带 3:4 真实色板与安全区预览图、
品牌字墙开关和口播素材路径输入，选完导出 [MMB-动画·画风]…[MMB-动画·画风结束] 粘回对话。
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SKILL_NAME = "mmb-donghua-cangshu"
DELIVERABLE_TYPE = "选单页"

THEMES: list[dict[str, Any]] = [
    {
        "id": "wall",
        "name": "实拍背景墙（推荐默认）",
        "tag": "与实拍无缝衔接",
        "desc": "取自实拍墙面的暖灰渐变与细边框长投影，配底层品牌字墙，进出图形段不跳色。",
        "bg1": "#2B303A", "bg2": "#1D222B", "card": "#262C36", "fg": "#F5F7FA", "accent": "#5EEAD4", "border": "#3E4756", "wall_default": True,
    },
    {
        "id": "dark",
        "name": "深色科普",
        "tag": "商业分析 / 社会观察",
        "desc": "深蓝星空底 + 亮色扁平卡微光，默认开品牌字墙，强信息密度下层次分明。",
        "bg1": "#0C1222", "bg2": "#162038", "card": "#1A2540", "fg": "#F8FAFC", "accent": "#38BDF8", "border": "#2B3C63", "wall_default": True,
    },
    {
        "id": "lux",
        "name": "白卡精致",
        "tag": "商务 / 发布会 / 复盘",
        "desc": "柔和浅灰纸底 + 干净白卡与细线柔投影，克制高级，适合方法论与商业干货。",
        "bg1": "#F4F5F7", "bg2": "#E9ECEF", "card": "#FFFFFF", "fg": "#111827", "accent": "#2563EB", "border": "#D1D5DB", "wall_default": False,
    },
    {
        "id": "white",
        "name": "白卡极简",
        "tag": "教程 / 清单拆解",
        "desc": "冷白细网格底 + 锐利边框与高对比大数字，一眼看清要点。",
        "bg1": "#F8FAFC", "bg2": "#F1F5F9", "card": "#FFFFFF", "fg": "#0F172A", "accent": "#0EA5E9", "border": "#CBD5E1", "wall_default": False,
    },
    {
        "id": "chalk",
        "name": "黑板粉笔",
        "tag": "讲课 / 公式推导",
        "desc": "墨绿黑板底 + 暖白粉笔线框与柠檬黄高亮，像听老师在黑板前逐步推导。",
        "bg1": "#172B23", "bg2": "#10201A", "card": "#1D352B", "fg": "#F7F5EA", "accent": "#FDE047", "border": "#4D705F", "wall_default": False,
    },
    {
        "id": "news",
        "name": "报纸拼贴",
        "tag": "热点点评 / 行业时事",
        "desc": "再生纸底 + 粗黑线与硬投影 + 朱红重点标记，观点犀利、辨识度极高。",
        "bg1": "#EFECE4", "bg2": "#E5E0D5", "card": "#FAF8F2", "fg": "#18181B", "accent": "#DC2626", "border": "#18181B", "wall_default": False,
    },
    {
        "id": "blue",
        "name": "蓝图工程",
        "tag": "拆机制 / 讲底层架构",
        "desc": "工程蓝底 + 白色细网格与精确标注线，适合讲流程、系统机制和因果链。",
        "bg1": "#0F3566", "bg2": "#0A254A", "card": "#15417A", "fg": "#F0F9FF", "accent": "#7DD3FC", "border": "#60A5FA", "wall_default": True,
    },
    {
        "id": "neon",
        "name": "霓虹赛博",
        "tag": "AI 工具 / 科技前沿",
        "desc": "近黑底 + 青紫霓虹微光，适合讲 AI 新工具、效率革命与科技趋势。",
        "bg1": "#090A12", "bg2": "#141026", "card": "#16162A", "fg": "#F5F3FF", "accent": "#22D3EE", "border": "#7C3AED", "wall_default": True,
    },
    {
        "id": "water",
        "name": "水彩手账",
        "tag": "温和叙事 / 个人成长",
        "desc": "米白手账纸底 + 低饱和鼠尾草绿与暖陶土色卡，温柔耐看、不刺眼。",
        "bg1": "#FAF6EE", "bg2": "#F2EBDD", "card": "#FFFDF8", "fg": "#2C2A25", "accent": "#5B8A72", "border": "#D8CEBC", "wall_default": False,
    },
    {
        "id": "toon",
        "name": "动画片米黄纸",
        "tag": "通俗比喻 / 生活化科普",
        "desc": "米黄暖纸底 + 暖棕描边与明快主色，轻松亲切，适合生活化类比。",
        "bg1": "#FDF6E3", "bg2": "#F7EBD0", "card": "#FFFDF7", "fg": "#3B2818", "accent": "#EA580C", "border": "#8C5A32", "wall_default": False,
    },
]

INSTR_TMPL = """[MMB-动画·画风]
主题: {theme}
主题名: {theme_name}
品牌字墙: {wall}
品牌字: {brand}
口播素材: {source}
补充要求:
{note}
[MMB-动画·画风结束]"""

URL_RE = re.compile(r"https?://", re.IGNORECASE)


def find_repo(script: Path) -> Path | None:
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def clean_text(value: Any) -> str:
    return URL_RE.sub("", str(value or ""))


def theme_preview_svg(t: dict[str, Any], brand: str) -> str:
    """生成 3:4（270×360）主题构图预览 SVG（带顶部进度条、品牌字墙示意、主卡与亮黄字幕带）。"""
    btxt = html.escape((brand or "BRAND")[:14])
    wall_layer = ""
    if t["wall_default"]:
        wall_layer = (
            f'<g opacity="0.08" fill="{t["fg"]}" font-family="sans-serif" font-weight="800" font-size="16">'
            f'<text x="12" y="95">{btxt} · {btxt}</text>'
            f'<text x="-10" y="155">{btxt} · {btxt}</text>'
            f'<text x="16" y="215">{btxt} · {btxt}</text>'
            f'</g>'
        )
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 270 360" width="270" height="360">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{t["bg1"]}"/>
      <stop offset="100%" stop-color="{t["bg2"]}"/>
    </linearGradient>
  </defs>
  <rect width="270" height="360" fill="url(#bg)"/>
  {wall_layer}
  <!-- 顶部章节进度条 y 30-74 安全区示意 -->
  <rect x="14" y="10" width="76" height="6" rx="3" fill="{t["accent"]}"/>
  <rect x="96" y="10" width="76" height="6" rx="3" fill="{t["fg"]}" fill-opacity="0.22"/>
  <rect x="178" y="10" width="78" height="6" rx="3" fill="{t["fg"]}" fill-opacity="0.22"/>
  <!-- 图形段主体卡片 -->
  <rect x="20" y="42" width="230" height="62" rx="10" fill="{t["card"]}" stroke="{t["border"]}" stroke-width="1.5"/>
  <rect x="32" y="56" width="26" height="26" rx="6" fill="{t["accent"]}" fill-opacity="0.22"/>
  <circle cx="45" cy="69" r="5" fill="{t["accent"]}"/>
  <rect x="68" y="58" width="120" height="9" rx="4" fill="{t["fg"]}" fill-opacity="0.88"/>
  <rect x="68" y="74" width="160" height="6" rx="3" fill="{t["fg"]}" fill-opacity="0.4"/>
  <!-- 因果链连接线 -->
  <line x1="135" y1="104" x2="135" y2="124" stroke="{t["accent"]}" stroke-width="2" stroke-dasharray="3 3"/>
  <rect x="20" y="124" width="230" height="72" rx="10" fill="{t["card"]}" stroke="{t["accent"]}" stroke-width="2"/>
  <text x="34" y="152" fill="{t["accent"]}" font-size="11" font-weight="700" font-family="sans-serif">STEP 02 · 状态联动</text>
  <text x="34" y="178" fill="{t["fg"]}" font-size="18" font-weight="800" font-family="sans-serif">3:4 知识动效</text>
  <!-- 字幕带 y 1100-1250 安全区示意 -->
  <rect x="28" y="276" width="214" height="32" rx="8" fill="#000000" fill-opacity="0.58"/>
  <text x="135" y="297" text-anchor="middle" fill="#FFFFFF" font-size="12" font-weight="700" font-family="sans-serif">真人定信任，<tspan fill="#FACC15">图形讲机制</tspan></text>
  <!-- 底部平台遮挡留空线 -->
  <line x1="14" y1="318" x2="256" y2="318" stroke="{t["fg"]}" stroke-opacity="0.18" stroke-dasharray="4 4"/>
  <text x="135" y="338" text-anchor="middle" fill="{t["fg"]}" fill-opacity="0.38" font-size="9.5" font-family="sans-serif">底部平台遮挡留空区</text>
</svg>'''
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def next_id_and_version(home: Path, item_id: str | None, version: int | None) -> tuple[str, int]:
    root = home / ".mmb" / "deliverables" / SKILL_NAME
    today_compact = datetime.now().strftime("%Y%m%d")
    if item_id is None:
        prefix = f"xuandan-cs-{today_compact}-"
        seq = 1
        if root.is_dir():
            for child in root.iterdir():
                if child.name.startswith(prefix):
                    tail = child.name[len(prefix) :].split("-v", 1)[0]
                    if tail.isdigit():
                        seq = max(seq, int(tail) + 1)
        item_id = f"{prefix}{seq:02d}"
    if version is None:
        ver = 1
        if root.is_dir():
            for child in root.iterdir():
                if child.name.startswith(f"{item_id}-v"):
                    tail = child.name[len(f"{item_id}-v") :]
                    if tail.isdigit():
                        ver = max(ver, int(tail) + 1)
        version = ver
    return item_id, version



def _theme_assets() -> tuple[str, str]:
    """取共享设计系统的内联样式与 logo（找不到仓库时返回空串，页面仍可用）。"""
    repo = find_repo(Path(__file__).resolve())
    if repo is not None:
        if str(repo) not in sys.path:
            sys.path.insert(0, str(repo))
        try:
            from mmb import theme

            return theme.css(True), theme.logo_data_uri()
        except Exception:  # noqa: BLE001
            pass
    return "", ""


def _fill_theme(page: str) -> str:
    css, logo = _theme_assets()
    return page.replace("__THEME__", css).replace("__LOGO__", logo)


def render_html(ctx: dict[str, Any], recommended_id: str) -> str:
    brand = clean_text(ctx.get("brand", ""))
    ordered = sorted(THEMES, key=lambda x: (0 if x["id"] == recommended_id else 1))
    cards = []
    for idx, t in enumerate(ordered):
        cards.append(
            {
                "id": t["id"],
                "name": t["name"],
                "tag": t["tag"],
                "desc": t["desc"],
                "wall_default": t["wall_default"],
                "recommended": idx == 0,
                "preview": theme_preview_svg(t, brand),
            }
        )
    payload = {
        "cards": cards,
        "request": clean_text(ctx.get("request", "")),
        "brand": brand,
        "source": clean_text(ctx.get("source", "")),
        "note": clean_text(ctx.get("note", "")),
        "instrTmpl": INSTR_TMPL,
    }
    encoded = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return _fill_theme(PAGE).replace("__DATA__", encoded)


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="icon" href="__LOGO__">
<title>动画 · 选一套 3:4 口播动效画风</title>
<style>
__THEME__
*{box-sizing:border-box;margin:0;padding:0}
body{background-color:var(--paper);background-image:radial-gradient(circle at 10% -5%,rgba(232,176,46,.14),transparent 34rem),radial-gradient(circle at 96% 2%,rgba(78,106,28,.10),transparent 30rem);color:var(--ink);font:14px/1.6 var(--body);padding-bottom:96px}
.page-head{max-width:1440px;margin:0 auto;padding:24px 20px 0}
h1{font-family:var(--display);font-weight:400;font-size:clamp(26px,3vw,36px);line-height:1.15;margin-bottom:6px}
.req{font-size:13.5px;color:var(--muted)}
.req b{color:var(--ink);font-weight:600}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:16px;padding:20px;max-width:1440px;margin:0 auto}
.card{background:var(--card);border:1.5px solid var(--line-strong);border-radius:var(--radius);overflow:hidden;cursor:pointer;text-align:left;color:inherit;font:inherit;width:100%;box-shadow:var(--shadow-hard);transition:border-color .15s,transform .15s,box-shadow .15s}
.card:hover,.card:focus-visible{border-color:var(--moss);outline:none;transform:translate(-2px,-2px);box-shadow:4px 5px 0 rgba(23,34,15,.16)}
.card.rec{border-color:var(--moss);box-shadow:0 0 0 2px var(--gold) inset,var(--shadow-hard)}
.thumb{position:relative;aspect-ratio:3/4;background:var(--night);overflow:hidden}
.thumb img{width:100%;height:100%;object-fit:cover;display:block}
.badge{position:absolute;left:8px;top:8px;background:var(--gold);color:var(--ink);border:1px solid var(--ink);font-size:11px;font-weight:700;padding:2px 8px;border-radius:6px}
.info{padding:10px 12px 12px}
.name{font-size:14px;font-weight:700}
.tag{font-size:12px;color:var(--muted);margin-top:3px}
.sheet{position:fixed;inset:auto 0 0 0;max-height:84vh;overflow:auto;background:var(--card);border-top:2px solid var(--gold);border-radius:var(--radius-lg) var(--radius-lg) 0 0;padding:18px 20px 24px;z-index:30;display:none;box-shadow:0 -12px 32px rgba(23,34,15,.25)}
.sheet.show{display:block}
.sheet h2{font-family:var(--display);font-weight:400;font-size:22px;margin-bottom:4px}
.sheet .desc{font-size:13px;color:var(--muted);margin-bottom:12px}
label{display:block;font-size:12px;color:var(--muted);margin:10px 0 4px}
input[type=text],textarea{width:100%;background:var(--paper);border:1.5px solid var(--line-strong);color:var(--ink);border-radius:11px;padding:8px 10px;font:inherit}
textarea{min-height:76px;resize:vertical}
.check-row{display:flex;align-items:center;gap:8px;margin-top:12px;font-size:13px;cursor:pointer}
.row{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap}
.btn{background:var(--moss);color:var(--cream);border:1.5px solid var(--moss-deep);border-radius:11px;padding:9px 18px;font-weight:600;cursor:pointer;font-size:14px;box-shadow:2px 2px 0 rgba(23,34,15,.14)}
.btn:hover{background:var(--moss-deep)}
.btn.ghost{background:transparent;color:var(--ink);border:1.5px solid var(--line-strong);box-shadow:none}
.preview-box{margin-top:12px;display:none}
.preview-box.show{display:block}
.preview-box textarea{min-height:110px;font-family:var(--mono);font-size:12px}
#toast{position:fixed;left:50%;bottom:96px;transform:translateX(-50%);background:var(--ink);color:var(--cream);border:1.5px solid var(--gold);font-weight:600;padding:8px 18px;border-radius:999px;font-size:13px;display:none;z-index:50;box-shadow:0 10px 26px rgba(0,0,0,.25)}
@media (max-width:640px){.page-head{padding:18px 14px 0}#grid{padding:14px;gap:12px}}
</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="__LOGO__" alt="">
<b>Make Money Buddy</b><em>动画</em></div><div class="spacer"></div>
<span class="meta">选一套画风</span></header>
<header class="page-head">
 <h1>选一套 3:4 口播动效画风</h1>
 <div class="req" id="req"></div>
</header>
<div id="grid"></div>
<div class="sheet" id="sheet">
 <h2 id="st"></h2>
 <div class="desc" id="sd"></div>
 <label for="brand">图形段品牌字（留空不开字墙）</label>
 <input type="text" id="brand" placeholder="例如：Make Money Buddy">
 <label class="check-row"><input type="checkbox" id="wall"> 开启底层品牌字墙（图形段背景低透明度交替滚动）</label>
 <label for="source">口播视频（可选；不填就只做 3:4 图形讲解）</label>
 <input type="text" id="source" placeholder="写清文件在哪，或直接把文件拖进来">
 <label for="note">补充要求（可选：比如重点章节、要加的数据卡、是否配 BGM）</label>
 <textarea id="note"></textarea>
 <div class="row">
  <button type="button" class="btn" id="btn-use">用这套画风 · 复制指令回对话</button>
  <button type="button" class="btn ghost" id="btn-close">收起</button>
 </div>
 <div class="preview-box" id="preview-box">
  <label for="instr-out">生成的指令（已复制；若未自动复制请全选手动复制粘回对话）</label>
  <textarea id="instr-out" readonly></textarea>
 </div>
</div>
<div id="toast">已复制，粘回对话即可</div>
<script>
(function () {
  var D = __DATA__;
  var cur = null;

  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = text; }
    return node;
  }

  function showToast(msg) {
    var t = document.getElementById("toast");
    t.textContent = msg;
    t.style.display = "block";
    window.setTimeout(function () { t.style.display = "none"; }, 2200);
  }

  function copyText(txt) {
    var box = document.getElementById("preview-box");
    var out = document.getElementById("instr-out");
    out.value = txt;
    box.classList.add("show");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(
        function () { showToast("已复制，粘回对话即可"); },
        function () { fallbackCopy(out); }
      );
    } else {
      fallbackCopy(out);
    }
  }

  function fallbackCopy(ta) {
    ta.focus();
    ta.select();
    try {
      var ok = document.execCommand("copy");
      showToast(ok ? "已复制，粘回对话即可" : "请从下方全选复制粘回对话");
    } catch (e) {
      showToast("请从下方全选复制粘回对话");
    }
  }

  function openSheet(c) {
    cur = c;
    document.getElementById("st").textContent = c.name;
    document.getElementById("sd").textContent = c.desc;
    document.getElementById("brand").value = D.brand || "";
    document.getElementById("wall").checked = !!c.wall_default;
    document.getElementById("source").value = D.source || "";
    document.getElementById("note").value = D.note || "";
    document.getElementById("preview-box").classList.remove("show");
    document.getElementById("sheet").classList.add("show");
  }

  function exportInstr() {
    if (!cur) { return; }
    var txt = D.instrTmpl
      .replace("{theme}", cur.id)
      .replace("{theme_name}", cur.name)
      .replace("{wall}", document.getElementById("wall").checked ? "开" : "关")
      .replace("{brand}", document.getElementById("brand").value.trim() || "（无）")
      .replace("{source}", document.getElementById("source").value.trim() || "（纯 3:4 图形模式）")
      .replace("{note}", document.getElementById("note").value.trim() || "（无）");
    copyText(txt);
  }

  function init() {
    var reqEl = document.getElementById("req");
    reqEl.textContent = "";
    reqEl.appendChild(el("b", null, "需求："));
    reqEl.appendChild(document.createTextNode(D.request || "选一套 3:4 真人↔图形穿插画风"));
    var grid = document.getElementById("grid");
    (D.cards || []).forEach(function (c) {
      var card = el("button", "card" + (c.recommended ? " rec" : ""));
      card.type = "button";
      var th = el("div", "thumb");
      var img = el("img");
      img.alt = c.name;
      img.src = c.preview;
      th.appendChild(img);
      if (c.recommended) { th.appendChild(el("span", "badge", "推荐")); }
      card.appendChild(th);
      var info = el("div", "info");
      info.appendChild(el("div", "name", c.name));
      info.appendChild(el("div", "tag", c.tag));
      card.appendChild(info);
      card.addEventListener("click", function () { openSheet(c); });
      grid.appendChild(card);
    });
    document.getElementById("btn-use").addEventListener("click", exportInstr);
    document.getElementById("btn-close").addEventListener("click", function () {
      document.getElementById("sheet").classList.remove("show");
    });
  }

  init();
})();
</script>
</body>
</html>"""


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="生成动画·苍述版 3:4 画风选单页（写入工作台交付物）")
    ap.add_argument("--context", help="需求上下文 JSON 文件（request/brand/source/note/recommended）")
    ap.add_argument("--recommended", default="wall", help="默认推荐主题 id（默认 wall）")
    ap.add_argument("--title", help="交付物标题")
    ap.add_argument("--id", help="交付物编号")
    ap.add_argument("--version", type=int, help="交付物版本号")
    ap.add_argument("--project", "--项目", dest="project", default=None, help="显式挂到哪个项目（例如 p001）；不写就按标题认领")
    ap.add_argument("--home", help="家目录（测试用）")
    ap.add_argument("--out", help="写出单个自包含 HTML 文件路径")
    ap.add_argument("--deliverable", action="store_true", help="同时写入工作台交付物（未指定 --out 时默认写入）")
    args = ap.parse_args(argv)

    ctx = json.loads(Path(args.context).expanduser().read_text(encoding="utf-8")) if args.context else {}
    rec = str(ctx.get("recommended") or args.recommended or "wall")
    html_text = render_html(ctx, rec)

    script = Path(__file__).resolve()
    repo = find_repo(script)

    if args.out and not args.deliverable:
        if repo is not None:
            sys.path.insert(0, str(repo))
            from mmb import deliverable as mmb_deliverable

            probs = mmb_deliverable.self_contained(html_text)
            if probs:
                print("选单页未通过自包含检查：", probs, file=sys.stderr)
                return 1
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_text, encoding="utf-8")
        print(f"已写出苍述版自包含选单页：{out}（{len(THEMES)} 套主题）")
        return 0

    if repo is None:
        print("找不到 MMB 仓库根，请指定 --out 输出独立网页。", file=sys.stderr)
        return 1

    sys.path.insert(0, str(repo))
    from mmb import deliverable as mmb_deliverable
    from mmb import xiangmu as mmb_xiangmu

    home = Path(args.home).expanduser() if args.home else Path.home()
    item_id, version = next_id_and_version(home, args.id, args.version)
    folder_name = f"{item_id}-v{version}"
    req_short = clean_text(ctx.get("request", "")).strip()
    title = args.title or (f"苍述画风选单 · {req_short[:18]}" if req_short else "苍述画风选单 · 3:4 口播动效")
    explicit = str(getattr(args, "project", None) or ctx.get("项目") or ctx.get("project") or "").strip()
    try:
        claimed = mmb_xiangmu.claim(home, project=explicit, title=title)
    except mmb_xiangmu.XiangmuError as error:
        print(f"问题：{error}", file=sys.stderr)
        return 1
    project_serial = claimed.serial if claimed is not None else ""
    manifest: dict[str, Any] = {
        "标题": title,
        "类型": DELIVERABLE_TYPE,
        "日期": datetime.now().strftime("%Y-%m-%d"),
        "入口文件": "index.html",
        "skill": SKILL_NAME,
        "版本": version,
        "编号": item_id,
        "大脑页面": [],
        "摘要": f"苍述版 3:4 口播动效 10 套画风选单（推荐：{rec}）",
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        target = mmb_deliverable.write(home=home, skill=SKILL_NAME, name=folder_name, manifest=manifest, html=html_text)
        if project_serial:
            mmb_xiangmu.attach(home, project_serial, manifest=target / mmb_deliverable.MANIFEST)
    except (mmb_deliverable.DeliverableError, mmb_xiangmu.XiangmuError) as error:
        print(f"问题：{error}", file=sys.stderr)
        return 1
    print(f"已写入工作台选单页：{target / 'index.html'}（10 套 3:4 画风主题）")
    print("打开工作台查看：python3 install.py workbench")

    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_text, encoding="utf-8")
        print(f"同时写出单文件副本：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
