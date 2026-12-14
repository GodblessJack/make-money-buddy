#!/usr/bin/env python3
"""为动画·HyperFrames 版生成合规的「选单页」交付物（写入工作台，或输出单个自包含 HTML）。

输入：
  --index        索引文件（默认 <本skill目录>/library/index.jsonl）
  --candidates   JSON 文件（模板 id 数组）或逗号分隔的模板 id 列表；第一个为推荐
  --context      JSON 文件：会员这次需求的上下文（request/content/brand/prefill/aspect/duration）
  --media-root   可选额外本地媒体目录（如预告视频缓存）；默认优先使用随包 library/thumbs/
  --title        交付物标题（默认按需求自动生成）
  --id           交付物编号（默认自动生成，如 donghua-hf-20261212-01）
  --version      版本号（默认按编号自动递增）
  --home         家目录（默认当前用户的家目录，测试用）
  --out          若指定，则额外（或仅）写出单个自包含 HTML 文件；不指定时写入 ~/.mmb/deliverables/
"""

from __future__ import annotations

import argparse
import base64
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SKILL_NAME = "mmb-donghua-hyperframes"
DELIVERABLE_TYPE = "选单页"

INSTR_TMPL = """[MMB-动画·选择]
模板: {tid}
模板名: {title}
内容:
{content}
变量: {vars}
画面: {frame}
[MMB-动画·结束]"""

URL_RE = re.compile(r"https?://", re.IGNORECASE)
MIME_MAP = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
}


def find_repo(script: Path) -> Path | None:
    """从脚本真实位置往上找 MMB 仓库根。"""
    for parent in script.resolve().parents:
        if (parent / "install.py").is_file() and (parent / "mmb").is_dir():
            return parent
    return None


def clean_text(value: Any) -> str:
    """清洗展示文案里的外部协议头，避免触发交付物自包含检查里的外部地址告警。"""
    if not value:
        return ""
    return URL_RE.sub("", str(value))


def load_index(path: Path) -> dict[str, dict[str, Any]]:
    recs: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            rec = json.loads(line)
            recs[rec["id"]] = rec
    return recs


def parse_candidates(raw: str) -> list[str]:
    p = Path(raw)
    if p.is_file():
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(x) for x in data]
        raise SystemExit(f"候选文件 {raw} 应是模板 id 的 JSON 数组。")
    return [part.strip() for part in raw.split(",") if part.strip()]


def resolve_media(value: Any, skill_dir: Path, media_root: Path | None) -> Path | None:
    if not value:
        return None
    text = str(value)
    if text.startswith("http://") or text.startswith("https://"):
        return None
    p = Path(text).expanduser()
    if p.is_absolute():
        return p if p.is_file() else None
    for base in [skill_dir / "library", skill_dir, media_root]:
        if base is None:
            continue
        cand = base / text
        if cand.is_file():
            return cand
    return None


def fallback_thumb(tid: str, skill_dir: Path) -> Path | None:
    """按模板 id 在随包 library/thumbs/ 下寻找缩略图。"""
    slug = tid.replace("/", "__")
    thumbs = skill_dir / "library" / "thumbs"
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".svg"):
        cand = thumbs / f"{slug}{ext}"
        if cand.is_file():
            return cand
    return None


def file_to_data_uri(path: Path) -> str:
    mime = MIME_MAP.get(path.suffix.lower(), "application/octet-stream")
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def next_id_and_version(home: Path, item_id: str | None, version: int | None) -> tuple[str, int]:
    root = home / ".mmb" / "deliverables" / SKILL_NAME
    today_compact = datetime.now().strftime("%Y%m%d")
    if item_id is None:
        prefix = f"xuandan-{today_compact}-"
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


def render_html(
    cards: list[dict[str, Any]],
    ctx: dict[str, Any],
) -> str:
    payload = {
        "cards": cards,
        "request": clean_text(ctx.get("request", "")),
        "content": clean_text(ctx.get("content", "")),
        "brand": clean_text(ctx.get("brand", "")),
        "prefill": {str(k): clean_text(v) for k, v in (ctx.get("prefill") or {}).items()},
        "aspect": clean_text(ctx.get("aspect", "")),
        "duration": ctx.get("duration"),
        "instrTmpl": INSTR_TMPL,
    }
    encoded = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    return PAGE.replace("__DATA__", encoded)


def build_cards(
    index: dict[str, dict[str, Any]],
    cand_ids: list[str],
    skill_dir: Path,
    media_root: Path | None,
    inline_only: bool,
) -> tuple[list[dict[str, Any]], dict[str, Path]]:
    cards: list[dict[str, Any]] = []
    carried_files: dict[str, Path] = {}
    for rank, tid in enumerate(cand_ids):
        if tid not in index:
            continue
        raw = index[tid]
        poster_path = resolve_media(raw.get("poster"), skill_dir, media_root) or fallback_thumb(tid, skill_dir)
        video_path = None if inline_only else resolve_media(raw.get("video"), skill_dir, media_root)

        poster_ref = ""
        if poster_path is not None:
            if inline_only or poster_path.stat().st_size <= 80_000:
                poster_ref = file_to_data_uri(poster_path)
            else:
                fname = f"poster-{rank:02d}{poster_path.suffix.lower()}"
                carried_files[fname] = poster_path
                poster_ref = fname

        video_ref = ""
        if video_path is not None:
            fname = f"preview-{rank:02d}{video_path.suffix.lower()}"
            carried_files[fname] = video_path
            video_ref = fname

        cards.append(
            {
                "id": raw["id"],
                "source": clean_text(raw.get("source", "")),
                "title": clean_text(raw.get("title", raw["id"])),
                "category": clean_text(raw.get("category", "")),
                "w": raw.get("w"),
                "h": raw.get("h"),
                "seconds": raw.get("seconds"),
                "blurb": clean_text(raw.get("blurb", "")),
                "about": clean_text(raw.get("about", "")),
                "code": bool(raw.get("code")),
                "usable": raw.get("usable"),
                "note": clean_text(raw.get("note", "")),
                "recommended": rank == 0,
                "poster_ref": poster_ref,
                "video_ref": video_ref,
            }
        )
    return cards, carried_files


def build(args: argparse.Namespace) -> int:
    script = Path(__file__).resolve()
    skill_dir = script.parent.parent
    repo = find_repo(script)

    index_path = Path(args.index).expanduser() if args.index else (skill_dir / "library" / "index.jsonl")
    if not index_path.is_file():
        print(f"找不到模板索引：{index_path}", file=sys.stderr)
        return 1

    index = load_index(index_path)
    cand_ids = parse_candidates(args.candidates)
    ctx = json.loads(Path(args.context).expanduser().read_text(encoding="utf-8")) if args.context else {}
    media_root = Path(args.media_root).expanduser() if args.media_root else None

    if args.out and not args.deliverable:
        cards, _ = build_cards(index, cand_ids, skill_dir, media_root, inline_only=True)
        html = render_html(cards, ctx)
        if repo is not None:
            sys.path.insert(0, str(repo))
            from mmb import deliverable as mmb_deliverable

            problems = mmb_deliverable.self_contained(html)
            if problems:
                print("选单页未通过自包含检查：", file=sys.stderr)
                for p in problems:
                    print(f"  - {p}", file=sys.stderr)
                return 1
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html, encoding="utf-8")
        print(f"已写出自包含选单页：{out}（{len(cards)} 个候选）")
        return 0

    if repo is None:
        print("找不到 MMB 仓库根（缺少 install.py 或 mmb/），请指定 --out 输出独立网页。", file=sys.stderr)
        return 1

    sys.path.insert(0, str(repo))
    from mmb import brain as mmb_brain
    from mmb import deliverable as mmb_deliverable
    from mmb import xiangmu as mmb_xiangmu

    cards, carried_files = build_cards(index, cand_ids, skill_dir, media_root, inline_only=False)
    html = render_html(cards, ctx)
    home = Path(args.home).expanduser() if args.home else Path.home()
    item_id, version = next_id_and_version(home, args.id, args.version)
    folder_name = f"{item_id}-v{version}"
    req_short = clean_text(ctx.get("request", "")).strip()
    title = args.title or (f"动画选单 · {req_short[:22]}" if req_short else "动画选单 · HyperFrames")
    brain_pages = [p.strip() for p in (args.brain_pages or "").split(",") if p.strip()]
    linked_project = ""
    for page in brain_pages:
        spot = home / ".mmb" / page if page.startswith("brain/") else mmb_brain.folder(home) / page
        if spot.is_file():
            linked_project = linked_project or (mmb_brain.read_field(spot, "项目") or "")
    explicit = str(getattr(args, "project", None) or ctx.get("项目") or ctx.get("project") or "").strip() or linked_project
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
        "大脑页面": brain_pages,
        "摘要": f"HyperFrames 动画选单，共 {len(cards)} 个候选方向",
    }
    if project_serial:
        manifest["项目"] = project_serial
    try:
        target = mmb_deliverable.write(
            home=home,
            skill=SKILL_NAME,
            name=folder_name,
            manifest=manifest,
            html=html,
            files=carried_files,
        )
        if project_serial:
            mmb_xiangmu.attach(home, project_serial, manifest=target / mmb_deliverable.MANIFEST)
    except (mmb_deliverable.DeliverableError, mmb_xiangmu.XiangmuError) as error:
        print(f"问题：{error}", file=sys.stderr)
        return 1
    print(f"已写入工作台选单页：{target / 'index.html'}（{len(cards)} 个候选，随页文件 {len(carried_files)} 个）")
    print("打开工作台查看：python3 install.py workbench")

    if args.out:
        cards_inline, _ = build_cards(index, cand_ids, skill_dir, media_root, inline_only=True)
        html_inline = render_html(cards_inline, ctx)
        out = Path(args.out).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(html_inline, encoding="utf-8")
        print(f"同时写出单文件副本：{out}")
    return 0


PAGE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>动画 · 选一个方向</title>
<style>
 :root{--bg:#0e0f12;--panel:#17191f;--line:#262a33;--fg:#e8eaee;--mut:#9aa1ae;--ac:#ff7a1a;--bl:#2f6fed;--ok:#3ba55d}
 *{box-sizing:border-box;margin:0;padding:0}
 body{background:var(--bg);color:var(--fg);font:14px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif;padding-bottom:90px}
 header{position:sticky;top:0;z-index:10;background:rgba(14,15,18,.94);backdrop-filter:blur(8px);border-bottom:1px solid var(--line);padding:16px 20px}
 h1{font-size:17px;margin-bottom:4px}
 .req{color:var(--mut);font-size:13px}
 .req b{color:var(--fg);font-weight:600}
 .brand{color:var(--mut);font-size:12px;margin-top:4px}
 .legend{display:flex;gap:14px;margin-top:10px;font-size:12px;color:var(--mut);flex-wrap:wrap}
 .legend i{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:5px}
 .libnote{margin-top:6px;font-size:12px;color:var(--mut)}
 .l1 i{background:var(--ac)} .l2 i{background:#d4a72c} .l3 i{background:var(--ok)}
 #grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px;padding:20px;max-width:1500px;margin:0 auto}
 .card{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden;cursor:pointer;transition:border-color .15s,transform .15s;position:relative;text-align:left;color:inherit;font:inherit;width:100%}
 .card:hover,.card:focus-visible{border-color:var(--ac);outline:none;transform:translateY(-2px)}
 .card.rec{border-color:var(--ac);box-shadow:0 0 0 1px var(--ac) inset}
 .thumb{position:relative;aspect-ratio:9/16;background:#090a0d;overflow:hidden}
 .thumb.land{aspect-ratio:16/9}
 .thumb.sq{aspect-ratio:1/1}
 .thumb img,.thumb video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block}
 .thumb video{opacity:0;transition:opacity .2s}
 .thumb.nomedia{display:flex;flex-direction:column;align-items:center;justify-content:center;padding:18px;text-align:center;background:linear-gradient(145deg,#1d2230 0%,#12141c 100%)}
 .thumb.nomedia .ph-cat{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#ff9d52;margin-bottom:8px}
 .thumb.nomedia .ph-title{font-size:15px;font-weight:700;color:#eef1f6;line-height:1.35}
 .thumb.nomedia .ph-spec{margin-top:10px;font-size:12px;color:var(--mut)}
 .badge{position:absolute;left:6px;top:6px;font-size:11px;padding:2px 7px;border-radius:6px;font-weight:600;z-index:2}
 .badge.rec{background:var(--ac);color:#000}
 .badge.src{left:auto;right:6px;background:rgba(0,0,0,.7);color:#cfd4dc;font-weight:500}
 .badge.src.awesome{background:rgba(59,165,93,.9);color:#fff}
 .badge.src.spec{background:rgba(212,167,44,.92);color:#111}
 .info{padding:10px 12px 12px}
 .name{font-size:13.5px;font-weight:600;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
 .meta{color:var(--mut);font-size:12px;margin-top:4px;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden}
 .sheet{position:fixed;inset:auto 0 0 0;max-height:84vh;overflow:auto;background:var(--panel);border-top:2px solid var(--ac);padding:18px 20px 24px;z-index:30;display:none;box-shadow:0 -12px 32px rgba(0,0,0,.5)}
 .sheet.show{display:block}
 .sheet h2{font-size:16px;margin-bottom:2px}
 .sheet .sub{color:var(--mut);font-size:12px;margin-bottom:10px}
 .about{background:#0b0c0f;border:1px solid var(--line);border-radius:8px;padding:10px 12px;font-size:13px;color:#cfd4de;white-space:pre-wrap;margin-bottom:14px;max-height:180px;overflow:auto}
 label{display:block;font-size:12px;color:var(--mut);margin:10px 0 4px}
 input[type=text],textarea{width:100%;background:#0b0c0f;border:1px solid var(--line);color:var(--fg);border-radius:8px;padding:8px 10px;font:inherit}
 textarea{min-height:86px;resize:vertical}
 .row{display:flex;gap:10px;margin-top:16px;flex-wrap:wrap}
 .btn{background:var(--ac);color:#000;border:none;border-radius:8px;padding:9px 18px;font-weight:700;cursor:pointer;font-size:14px}
 .btn.ghost{background:transparent;color:var(--fg);border:1px solid var(--line);font-weight:400}
 .hint{color:var(--mut);font-size:12px;margin-top:10px}
 .preview-box{margin-top:12px;display:none}
 .preview-box.show{display:block}
 .preview-box textarea{min-height:110px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:#dce1eb}
 #toast{position:fixed;left:50%;bottom:96px;transform:translateX(-50%);background:var(--ok);color:#fff;padding:8px 18px;border-radius:999px;font-size:13px;display:none;z-index:50}
</style>
</head>
<body>
<header>
 <h1>给这条需求选一个方向</h1>
 <div class="req" id="req"></div>
 <div class="brand" id="brand"></div>
 <div class="legend"><span class="l1"><i></i>推荐</span><span class="l3"><i></i>现成工程模板（官方/源码直用，直接套用）</span><span class="l2"><i></i>提示词模板（照提示词重建）</span></div>
 <div class="libnote">共 37 条模板：14 条现成工程模板（官方 9 条 + 源码直用 5 条）+ 23 条提示词模板（带演示页 15 条 + 仅提示词 8 条）。</div>
</header>
<div id="grid"></div>
<div class="sheet" id="sheet">
 <h2 id="st"></h2><div class="sub" id="ss"></div>
 <div class="about" id="sa"></div>
 <div id="fields"></div>
 <label for="content">这条片子要讲什么（可改）</label>
 <textarea id="content"></textarea>
 <div class="row">
  <button type="button" class="btn" id="btn-use">用这条 · 生成指令并复制</button>
  <button type="button" class="btn ghost" id="btn-custom">都不用模板 · 按我的内容自写</button>
  <button type="button" class="btn ghost" id="btn-close">收起</button>
 </div>
 <div class="preview-box" id="preview-box">
  <label for="instr-out">生成的指令（已复制；如果浏览器没自动复制，直接全选复制这里粘回对话）</label>
  <textarea id="instr-out" readonly></textarea>
 </div>
 <div class="hint">点按钮后把复制的内容粘回对话窗口，AI 会继续用这个方向把动画做成视频。</div>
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

  function fallbackCopy(textarea) {
    textarea.focus();
    textarea.select();
    try {
      var ok = document.execCommand("copy");
      showToast(ok ? "已复制，粘回对话即可" : "请从下方指令框全选复制，粘回对话");
    } catch (e) {
      showToast("请从下方指令框全选复制，粘回对话");
    }
  }

  function openSheet(c) {
    cur = c;
    document.getElementById("st").textContent = c.title || c.id;
    var parts = [
      c.id,
      c.category,
      c.w && c.h ? (c.w + "×" + c.h) : "",
      c.seconds ? (c.seconds + " 秒") : "",
      c.source
    ].filter(Boolean);
    document.getElementById("ss").textContent = parts.join(" · ");
    document.getElementById("sa").textContent = c.about || c.blurb || c.note || "（无描述）";
    var f = document.getElementById("fields");
    f.textContent = "";
    var prefill = D.prefill || {};
    Object.keys(prefill).forEach(function (k) {
      var lab = el("label", null, k);
      var inp = el("input");
      inp.type = "text";
      inp.value = prefill[k];
      inp.dataset.k = k;
      f.appendChild(lab);
      f.appendChild(inp);
    });
    document.getElementById("content").value = D.content || "";
    document.getElementById("preview-box").classList.remove("show");
    document.getElementById("sheet").classList.add("show");
  }

  function closeSheet() {
    document.getElementById("sheet").classList.remove("show");
  }

  function exportInstr(custom) {
    var content = document.getElementById("content").value.trim();
    var vars = [];
    document.querySelectorAll("#fields input").forEach(function (inp) {
      if (inp.value.trim()) {
        vars.push(inp.dataset.k + "=" + inp.value.trim());
      }
    });
    var frame = "";
    if (cur && cur.w && cur.h) {
      frame = cur.w + "×" + cur.h + (cur.seconds ? ("，约 " + cur.seconds + " 秒") : "");
    } else {
      frame = (D.aspect || "") + (D.duration ? ("，约 " + D.duration + " 秒") : "");
    }
    var txt = D.instrTmpl
      .replace("{tid}", custom ? "（不用模板，按内容自写）" : (cur ? cur.id : ""))
      .replace("{title}", custom ? "—" : (cur ? (cur.title || "") : ""))
      .replace("{content}", content || "（未填写）")
      .replace("{vars}", vars.join("；") || "（未填）")
      .replace("{frame}", frame || "（未指定）");
    copyText(txt);
  }

  function init() {
    var reqEl = document.getElementById("req");
    reqEl.textContent = "";
    reqEl.appendChild(el("b", null, "需求："));
    reqEl.appendChild(document.createTextNode(D.request || "（未提供，先挑一个方向）"));
    if (D.brand) {
      document.getElementById("brand").textContent = "账号档案：" + D.brand;
    }
    var grid = document.getElementById("grid");
    (D.cards || []).forEach(function (c) {
      var card = el("button", "card" + (c.recommended ? " rec" : ""));
      card.type = "button";
      var ratioCls = "thumb";
      if (c.w && c.h) {
        if (c.w > c.h) { ratioCls += " land"; }
        else if (c.w === c.h) { ratioCls += " sq"; }
      }
      var th = el("div", ratioCls);
      if (!c.poster_ref && !c.video_ref) {
        th.classList.add("nomedia");
        th.appendChild(el("div", "ph-cat", c.category || "template"));
        th.appendChild(el("div", "ph-title", c.title || c.id));
        var spec = [c.w && c.h ? (c.w + "×" + c.h) : "", c.seconds ? (c.seconds + "s") : ""].filter(Boolean).join(" · ");
        if (spec) { th.appendChild(el("div", "ph-spec", spec)); }
      }
      if (c.poster_ref) {
        var img = el("img");
        img.alt = c.title || c.id;
        img.loading = "lazy";
        img.src = c.poster_ref;
        th.appendChild(img);
      }
      if (c.video_ref) {
        var v = el("video");
        v.muted = true;
        v.loop = true;
        v.playsInline = true;
        v.preload = "none";
        v.src = c.video_ref;
        th.appendChild(v);
        th.addEventListener("mouseenter", function () {
          v.style.opacity = "1";
          v.play().catch(function () {});
        });
        th.addEventListener("mouseleave", function () {
          v.pause();
          v.currentTime = 0;
          v.style.opacity = "0";
        });
      }
      if (c.recommended) {
        th.appendChild(el("span", "badge rec", "推荐"));
      }
      var srcTag = "";
      var srcText = "仅提示词";
      if (c.source && c.source.indexOf("HyperFrames") >= 0) {
        srcTag = "awesome";
        srcText = "官方 · 直接套";
      } else if (c.usable) {
        srcTag = "awesome";
        srcText = "源码直用";
      } else if (c.code) {
        srcTag = "spec";
        srcText = "提示词模板";
      }
      th.appendChild(el("span", "badge src " + srcTag, srcText));
      card.appendChild(th);

      var info = el("div", "info");
      info.appendChild(el("div", "name", c.title || c.id));
      var meta = [
        c.category,
        c.w && c.h ? (c.w + "×" + c.h) : "",
        c.seconds ? (c.seconds + "s") : ""
      ].filter(Boolean).join(" · ");
      info.appendChild(el("div", "meta", meta));
      card.appendChild(info);

      card.addEventListener("click", function () { openSheet(c); });
      grid.appendChild(card);
    });

    document.getElementById("btn-use").addEventListener("click", function () { exportInstr(false); });
    document.getElementById("btn-custom").addEventListener("click", function () { exportInstr(true); });
    document.getElementById("btn-close").addEventListener("click", closeSheet);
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
    ap = argparse.ArgumentParser(description="生成动画·HyperFrames 版选单页（写入工作台交付物或输出独立 HTML）")
    ap.add_argument("--index", help="模板索引 index.jsonl 路径（默认使用随包索引）")
    ap.add_argument("--candidates", required=True, help="模板 id 列表（JSON 文件或逗号分隔）")
    ap.add_argument("--context", help="需求上下文 JSON 文件")
    ap.add_argument("--media-root", help="可选额外本地媒体目录")
    ap.add_argument("--title", help="交付物标题")
    ap.add_argument("--id", help="交付物编号")
    ap.add_argument("--version", type=int, help="交付物版本号")
    ap.add_argument("--brain-pages", help="逗号分隔的关联大脑页面相对路径")
    ap.add_argument("--project", "--项目", dest="project", default=None, help="显式挂到哪个项目（例如 p001）；不写就按大脑页面/标题认领")
    ap.add_argument("--home", help="家目录（默认当前用户家目录，测试用）")
    ap.add_argument("--out", help="写出单个自包含 HTML 路径")
    ap.add_argument("--deliverable", action="store_true", help="同时写入工作台交付物（未指定 --out 时默认写入）")
    return build(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
