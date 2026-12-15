#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）自己的工作台「选单页」生成器。

完全独立于其他动画版本：只摆 OpenFilm 版自己的 5 套风格与 8 种版式，每套风格用它的真实色板画一张竖屏预览，
带画幅、配音、真人素材、垫乐的输入，选完导出 [MMB-动画·长片]…[MMB-动画·长片结束] 粘回对话。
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

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import kit  # noqa: E402

SKILL_NAME = "mmb-donghua-openfilm"
DELIVERABLE_TYPE = "选单页"
DEFAULT_STYLE = "paper"

FRAMES: list[dict[str, str]] = [
    {"id": "1080x1920", "name": "竖屏 1080×1920", "tag": "抖音 / 视频号 / 小红书（推荐）"},
    {"id": "768x1344", "name": "竖屏 768×1344", "tag": "体积小、渲得快"},
    {"id": "1080x1440", "name": "三比四 1080×1440", "tag": "小红书图文位"},
    {"id": "1920x1080", "name": "横屏 1920×1080", "tag": "B 站 / 视频号横版"},
]

INSTR_TMPL = """[MMB-动画·长片]
风格: {style}
风格名: {style_name}
画幅: {frame}
配音: {voice}
真人素材: {pip}
垫乐: {bgm}
补充要求:
{note}
[MMB-动画·长片结束]"""

URL_RE = re.compile(r"https?://", re.IGNORECASE)


def clean_text(value: Any) -> str:
    return URL_RE.sub("", str(value or ""))


def style_preview_svg(style: dict[str, Any]) -> str:
    """一张竖屏预览（270×480）：用这套风格的真实色板画出标题、点亮的卡、大数字、条形与字幕带的样子。"""
    tones: list[str] = style["tones"]
    ink, mute, card, line, accent, bg = style["ink"], style["mute"], style["card"], style["line"], style["accent"], style["bg"]
    title_font = "serif" if style["title_font"] == "serif" else "sans-serif"

    def card_block(y: int, tone: str, lit: bool, text: str, sub: str) -> str:
        border = tone if lit else line
        head = ink if lit else mute
        body = mute if lit else line
        return (
            f'<rect x="18" y="{y}" width="234" height="52" rx="11" fill="{card}" stroke="{border}" stroke-width="{2 if lit else 1.2}"/>'
            f'<rect x="30" y="{y + 11}" width="30" height="30" rx="9" fill="{tone}" fill-opacity="{0.24 if lit else 0}"/>'
            f'<circle cx="45" cy="{y + 26}" r="7" fill="none" stroke="{tone if lit else mute}" stroke-width="2.4"/>'
            f'<rect x="70" y="{y + 12}" width="{len(text) * 11}" height="11" rx="5" fill="{head}"/>'
            f'<rect x="70" y="{y + 30}" width="{len(sub) * 8}" height="7" rx="3.5" fill="{body}"/>'
            + (f'<rect x="30" y="{y + 46}" width="150" height="3" rx="1.5" fill="{tone}"/>' if lit else "")
        )

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 270 480" width="270" height="480">
  <rect width="270" height="480" fill="{bg}"/>
  <circle cx="250" cy="20" r="120" fill="{style["soft"]}" fill-opacity="0.9"/>
  <text x="246" y="24" text-anchor="end" fill="{mute}" font-size="8" font-weight="700" font-family="sans-serif">品牌</text>
  <text x="18" y="74" fill="{ink}" font-size="20" font-weight="800" font-family="{title_font}">装完能做什么</text>
  <rect x="18" y="86" width="34" height="4" rx="2" fill="{accent}"/>
  {card_block(106, tones[2], True, "做短视频", "从选题到成片")}
  {card_block(166, tones[0], False, "写文案", "按你的口吻出稿")}
  {card_block(226, tones[3], False, "找灵感", "模板随手调用")}
  <text x="18" y="352" fill="{tones[2]}" font-size="46" font-weight="900" font-family="sans-serif">73%</text>
  <text x="104" y="350" fill="{mute}" font-size="10" font-weight="700" font-family="sans-serif">完播率</text>
  <rect x="18" y="366" width="234" height="9" rx="4.5" fill="{line}"/>
  <rect x="18" y="366" width="170" rx="4.5" height="9" fill="{tones[0]}"/>
  <rect x="18" y="384" width="234" height="9" rx="4.5" fill="{line}"/>
  <rect x="18" y="384" width="112" rx="4.5" height="9" fill="{tones[4]}"/>
  <rect x="42" y="428" width="186" height="26" rx="8" fill="{'rgba(16,17,28,0.78)' if kit.is_dark(bg) else 'rgba(255,255,255,0.92)'}"/>
  <text x="135" y="445" text-anchor="middle" fill="{'#F5F3FF' if kit.is_dark(bg) else '#1F2329'}" font-size="11" font-weight="700" font-family="sans-serif">字幕走字幕轨，不压内容</text>
</svg>'''
    encoded = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def next_id_and_version(home: Path, item_id: str | None, version: int | None) -> tuple[str, int]:
    root = home / ".mmb" / "deliverables" / SKILL_NAME
    today_compact = datetime.now().strftime("%Y%m%d")
    if item_id is None:
        prefix = f"xuandan-of-{today_compact}-"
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
    repo = kit.find_repo(Path(__file__).resolve())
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
    names = kit.style_names()
    ordered = [name for name in names if name != recommended_id]
    ordered.insert(0, recommended_id if recommended_id in names else DEFAULT_STYLE)
    layouts = [{"id": key, "name": rule["name"], "tag": rule["tag"]} for key, rule in kit.LAYOUTS.items()]
    cards = []
    for index, name in enumerate(ordered):
        style = kit.STYLES[name]
        cards.append(
            {
                "id": name,
                "name": style["name"],
                "tag": style["tag"],
                "desc": style["desc"],
                "recommended": index == 0,
                "preview": style_preview_svg(style),
            }
        )
    frame = str(ctx.get("frame") or "1080x1920")
    payload = {
        "cards": cards,
        "layouts": layouts,
        "frames": FRAMES,
        "frame": frame if frame in {item["id"] for item in FRAMES} else "1080x1920",
        "request": clean_text(ctx.get("request", "")),
        "brand": brand,
        "voice": clean_text(ctx.get("voice", "")),
        "pip": clean_text(ctx.get("pip", "")),
        "bgm": clean_text(ctx.get("bgm", "")),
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
<title>动画 · 选一套风格</title>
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
.note{font-size:12.5px;color:var(--muted);margin-top:8px;max-width:860px;line-height:1.7}
.lay{display:flex;flex-wrap:wrap;gap:4px;margin-top:8px}
.lay i{font-style:normal;font-size:11px;color:var(--muted);border:1px solid var(--line-strong);border-radius:999px;padding:1px 7px;background:var(--paper)}
h2.layh{font-family:var(--display);font-size:20px;font-weight:400;color:var(--ink);margin:22px 20px 0;max-width:1400px}
.layall{display:flex;flex-wrap:wrap;gap:8px;padding:8px 20px 0;max-width:1440px;margin:0 auto}
.layall div{background:var(--card);border:1.5px solid var(--line-strong);border-radius:11px;padding:8px 12px;min-width:150px;box-shadow:1.5px 1.5px 0 rgba(23,34,15,.10)}
.layall b{font-size:13px;display:block}
.layall span{font-size:12px;color:var(--muted)}
input[type=text],select,textarea{width:100%;background:var(--paper);border:1.5px solid var(--line-strong);color:var(--ink);border-radius:11px;padding:8px 10px;font:inherit}
select{appearance:auto}
.preview-box textarea{min-height:130px;font-family:var(--mono);font-size:12px}
</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="__LOGO__" alt="">
<b>Make Money Buddy</b><em>动画</em></div><div class="spacer"></div>
<span class="meta">选一套风格</span></header>
<header class="page-head">
 <h1>选一套风格，做带配音和字幕的口播动效长片</h1>
 <div class="req" id="req"></div>
 <div class="note">一套风格定全片的底色、卡片和七种强调色；每一段用哪种版式（要点、步骤、大数字、对比、条形、金句……）由做完的分镜决定，你不用逐段挑。</div>
</header>
<div id="grid"></div>
<h2 class="layh">这套风格下，每一段可以排成这些样子</h2>
<div class="layall" id="layall"></div>
<div class="sheet" id="sheet">
 <h2 id="st"></h2>
 <div class="desc" id="sd"></div>
 <label for="frame">画幅</label>
 <select id="frame"></select>
 <label for="voice">配音（录好的口播音频或视频）</label>
 <input type="text" id="voice" placeholder="写清文件在哪，或直接把文件拖进来">
 <label for="pip">真人素材（可选；放进小窗当画中画，不出声）</label>
 <input type="text" id="pip" placeholder="写清文件在哪，或直接把文件拖进来">
 <label for="bgm">垫乐（可选；循环铺满全片，音量压得很低）</label>
 <input type="text" id="bgm" placeholder="写清文件在哪，或直接把文件拖进来">
 <label for="note">补充要求（可选：比如片长、要强调的数据、要不要音效）</label>
 <textarea id="note"></textarea>
 <div class="row">
  <button type="button" class="btn" id="btn-use">用这套风格 · 复制指令回对话</button>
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
    document.getElementById("frame").value = D.frame;
    document.getElementById("voice").value = D.voice;
    document.getElementById("pip").value = D.pip;
    document.getElementById("bgm").value = D.bgm;
    document.getElementById("note").value = D.note;
    document.getElementById("preview-box").classList.remove("show");
    document.getElementById("sheet").classList.add("show");
  }

  function exportInstr() {
    if (!cur) { return; }
    var val = function (id) { return document.getElementById(id).value.trim(); };
    var txt = D.instrTmpl
      .replace("{style}", cur.id)
      .replace("{style_name}", cur.name)
      .replace("{frame}", val("frame"))
      .replace("{voice}", val("voice") || "（还没录）")
      .replace("{pip}", val("pip") || "（不用）")
      .replace("{bgm}", val("bgm") || "（不用）")
      .replace("{note}", val("note") || "（无）");
    copyText(txt);
  }

  function init() {
    var reqEl = document.getElementById("req");
    reqEl.textContent = "";
    reqEl.appendChild(el("b", null, "需求："));
    reqEl.appendChild(document.createTextNode(D.request || "把逐字稿做成带配音和字幕的口播动效长片"));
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
    var all = document.getElementById("layall");
    (D.layouts || []).forEach(function (l) {
      var box = el("div", null);
      box.appendChild(el("b", null, l.name));
      box.appendChild(el("span", null, l.tag));
      all.appendChild(box);
    });
    var select = document.getElementById("frame");
    (D.frames || []).forEach(function (f) {
      var opt = el("option", null, f.name + " · " + f.tag);
      opt.value = f.id;
      select.appendChild(opt);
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

    ap = argparse.ArgumentParser(description="生成动画·OpenFilm 版风格选单页（写入工作台交付物）")
    ap.add_argument("--context", help="需求上下文 JSON 文件（request/brand/voice/pip/bgm/note/frame/recommended）")
    ap.add_argument("--recommended", default=DEFAULT_STYLE, help=f"默认推荐风格 id（默认 {DEFAULT_STYLE}）")
    ap.add_argument("--title", help="交付物标题")
    ap.add_argument("--id", help="交付物编号")
    ap.add_argument("--version", type=int, help="交付物版本号")
    ap.add_argument("--project", "--项目", dest="project", default=None, help="显式挂到哪个项目（例如 p001）；不写就按标题认领")
    ap.add_argument("--home", help="家目录（测试用）")
    ap.add_argument("--out", help="写出单个自包含 HTML 文件路径")
    ap.add_argument("--deliverable", action="store_true", help="同时写入工作台交付物（未指定 --out 时默认写入）")
    args = ap.parse_args(argv)

    ctx = json.loads(Path(args.context).expanduser().read_text(encoding="utf-8")) if args.context else {}
    rec = str(ctx.get("recommended") or args.recommended or DEFAULT_STYLE)
    if rec not in kit.STYLES:
        print(f"推荐的风格「{rec}」不在随包 5 套里（可选：{', '.join(kit.STYLES)}）。", file=sys.stderr)
        return 2
    html_text = render_html(ctx, rec)

    script = Path(__file__).resolve()
    repo = kit.find_repo(script)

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
        print(f"已写出 OpenFilm 版自包含选单页：{out}（{len(kit.STYLES)} 套风格）")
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
    title = args.title or (f"OpenFilm 风格选单 · {req_short[:18]}" if req_short else "OpenFilm 风格选单 · 配音字幕长片")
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
        "摘要": f"OpenFilm 版 5 套风格选单（推荐：{kit.STYLES[rec]['name']}）",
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
    print(f"已写入工作台选单页：{target / 'index.html'}（{len(kit.STYLES)} 套风格）")
    print("打开工作台查看：python3 install.py workbench")

    if args.out:
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_text, encoding="utf-8")
        print(f"同时写出单文件副本：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
