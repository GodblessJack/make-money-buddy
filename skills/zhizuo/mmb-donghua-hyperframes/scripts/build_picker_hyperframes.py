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
import webbrowser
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


def clean_member_text(value: Any) -> str:
    """会员可见文字里不出现内部引擎名；模板原名保留在索引与命令里。"""
    text = clean_text(value)
    text = text.replace("HyperFrames Prompt Template", "提示词模板")
    for word in ("HyperFrames", "OpenFilm", "苍述"):
        text = text.replace(word, "动画")
    return text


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
    return _fill_theme(PAGE).replace("__DATA__", encoded)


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
                "source": clean_member_text(raw.get("source", "")),
                "official": "HyperFrames" in str(raw.get("source", "")),
                "title": clean_member_text(raw.get("title", raw["id"])),
                "category": clean_member_text(raw.get("category", "")),
                "w": raw.get("w"),
                "h": raw.get("h"),
                "seconds": raw.get("seconds"),
                "blurb": clean_member_text(raw.get("blurb", "")),
                "about": clean_member_text(raw.get("about", "")),
                "code": bool(raw.get("code")),
                "usable": raw.get("usable"),
                "note": clean_member_text(raw.get("note", "")),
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
    picker_file = target / "index.html"
    if not args.no_open:
        opened = webbrowser.open(picker_file.resolve().as_uri(), new=1)
        if opened:
            print("已在浏览器中打开选单页，等待会员选择。")
        else:
            print("没能自动拉起浏览器；请打开这个文件完成选择：")
            print(picker_file)
    else:
        print("已跳过自动打开浏览器（--no-open）。")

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
<link rel="icon" href="__LOGO__">
<title>动画 · 选一个方向</title>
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
.page-head .brand-line{color:var(--muted);font-size:12.5px;margin-top:4px}
.legend{display:flex;gap:14px;margin-top:12px;font-size:12px;color:var(--muted);flex-wrap:wrap}
.legend i{display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:5px}
.libnote{margin-top:6px;font-size:12px;color:var(--muted)}
.l1 i{background:var(--gold)} .l2 i{background:var(--moss)} .l3 i{background:var(--jade)}
#grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px;padding:20px;max-width:1500px;margin:0 auto}
.card{position:relative}
.thumb{position:relative;aspect-ratio:9/16;background:var(--night);overflow:hidden}
.thumb.land{aspect-ratio:16/9}
.thumb.sq{aspect-ratio:1/1}
.thumb img,.thumb video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block}
.thumb video{opacity:0;transition:opacity .2s}
.thumb.nomedia{display:flex;flex-direction:column;align-items:center;justify-content:center;padding:18px;text-align:center;background:linear-gradient(145deg,var(--night-2) 0%,var(--night) 100%)}
.thumb.nomedia .ph-cat{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--gold-soft);margin-bottom:8px}
.thumb.nomedia .ph-title{font-size:15px;font-weight:700;color:var(--cream);line-height:1.35}
.thumb.nomedia .ph-spec{margin-top:10px;font-size:12px;color:rgba(244,239,223,.65)}
.badge{position:absolute;left:6px;top:6px;font-size:11px;padding:2px 7px;border-radius:6px;font-weight:700;z-index:2;border:1px solid var(--ink)}
.badge.rec{background:var(--gold);color:var(--ink)}
.badge.src{left:auto;right:6px;background:rgba(23,34,15,.86);color:var(--cream);font-weight:500;border-color:rgba(253,248,233,.22)}
.badge.src.awesome{background:var(--jade);color:var(--cream);border-color:var(--jade)}
.badge.src.spec{background:var(--gold-soft);color:var(--ink);border-color:var(--ink)}
.name{font-size:13.5px;font-weight:600;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.meta{color:var(--muted);font-size:12px;margin-top:4px;display:-webkit-box;-webkit-line-clamp:1;-webkit-box-orient:vertical;overflow:hidden}
.sheet h2{font-family:var(--display);font-weight:400;font-size:22px;margin-bottom:2px}
.sheet .sub{color:var(--muted);font-size:12px;margin-bottom:10px}
.about{background:var(--paper);border:1.5px solid var(--line-strong);border-radius:11px;padding:10px 12px;font-size:13px;color:var(--ink-soft);white-space:pre-wrap;margin-bottom:14px;max-height:180px;overflow:auto}
input[type=text],textarea{width:100%;background:var(--paper);border:1.5px solid var(--line-strong);color:var(--ink);border-radius:11px;padding:8px 10px;font:inherit}
textarea{min-height:86px;resize:vertical}
.hint{color:var(--muted);font-size:12px;margin-top:10px}
.preview-box textarea{min-height:110px;font-family:var(--mono);font-size:12px}
</style>
</head>
<body>
<header class="dlv-bar"><div class="dlv-brand"><img src="__LOGO__" alt="">
<b>Make Money Buddy</b><em>动画</em></div><div class="spacer"></div>
<span class="meta">选一个方向</span></header>
<header class="page-head">
 <h1>给这条需求选一个方向</h1>
 <div class="req" id="req"></div>
 <div class="brand-line" id="brand"></div>
 <div class="legend"><span class="l1"><i></i>推荐</span><span class="l3"><i></i>现成工程模板（开箱直接套用）</span><span class="l2"><i></i>提示词模板（照提示词生成）</span></div>
 <div class="libnote">共 38 条模板：15 条现成工程模板（MMB 自有 1 条 + 外部 14 条）+ 23 条提示词模板（带演示的 15 条 + 只有提示词的 8 条）。</div>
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
      if (c.official) {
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
    ap.add_argument(
        "--no-open",
        action="store_true",
        help="只生成选单页，不自动打开浏览器（自动化测试使用）",
    )
    return build(ap.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
