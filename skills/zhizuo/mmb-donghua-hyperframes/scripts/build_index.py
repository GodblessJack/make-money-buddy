#!/usr/bin/env python3
"""汇总模板库索引：MMB 自有模板 + awesome-hyperframes-prompt + HyperFrames 官方整片模板。

产出 library/index.jsonl，每行一条整片模板，供 mmb-donghua-hyperframes 检索。
媒体（海报/预览视频）不入库，只记文件名；本地缓存位置见 MMB_TEMPLATE_MEDIA。

用法：
  python3 build_index.py \
    --scenes ~/mmb-output/template-library/scenes/library.json \
    --awesome ~/mmb-output/template-library/awesome/awesome-hyperframes-prompt \
    --hf-ad ~/mmb-output/template-library/hf-ad-templates.json \
    --out ../library/index.jsonl
"""
import argparse
import json
import re
from pathlib import Path
from typing import Any


def add_scenes(lib: list[dict[str, Any]], out: list[dict[str, Any]]) -> None:
    for x in lib:
        seo = x.get("seo") or {}
        about = seo.get("about") or []
        uses = seo.get("uses") or []
        out.append({
            "id": f"scenes/{x['id']}",
            "source": "Scenes",
            "title": x.get("title"),
            "category": x.get("category"),
            "tags": [t for t in [x.get("category")] if t],
            "w": x.get("w"), "h": x.get("h"),
            "seconds": seo.get("seconds"),
            "blurb": x.get("blurb") or "",
            "about": " ".join(about),
            "uses": uses,
            "code": False,
            "poster": f"scenes/media/{x['id']}.jpg",
            "video": f"scenes/media/{x['id']}.mp4",
            "note": "Pro 场景需付费账号复制提示词；免费场景登录后按额度复制。无源码，按描述重建。",
        })


def add_awesome(root: Path, out: list[dict[str, Any]]) -> None:
    for prompt_md in sorted(root.glob("templates/*/*/prompt.md")):
        tdir = prompt_md.parent
        category = tdir.parent.name
        text = prompt_md.read_text(encoding="utf-8", errors="replace")
        title = ""
        m = re.search(r"^#\s+(.+)$", text, re.M)
        if m:
            title = re.sub(r"\s+--\s+.*$", "", m.group(1)).strip()
        specs: dict[str, tuple[str, ...]] = {}
        for key, pat in (("duration", r"Duration\**\s*[:：]\s*\**\s*(\d+(?:\.\d+)?)\s*s"),
                         ("resolution", r"Resolution\**\s*[:：]\s*\**\s*(\d+)\s*x\s*(\d+)"),
                         ("aspect", r"Aspect ratio\**\s*[:：]\s*\**\s*([0-9]+:[0-9]+)")):
            m = re.search(pat, text, re.I)
            if m:
                specs[key] = m.groups()
        w = int(specs["resolution"][0]) if "resolution" in specs else None
        h = int(specs["resolution"][1]) if "resolution" in specs else None
        summary = re.split(r"\n##\s", text, maxsplit=1)[0]
        summary = re.sub(r"^#.*$", "", summary, flags=re.M).strip()
        hp = tdir / "index.html"
        code = hp.exists()
        usable = None
        if code:
            hs = hp.read_text(encoding="utf-8", errors="replace")
            usable = "__timelines" in hs and "data-composition-id" in hs
        out.append({
            "id": f"awesome/{tdir.name}",
            "source": "awesome-hyperframes-prompt (MIT)",
            "title": title or tdir.name,
            "category": category,
            "tags": [category],
            "w": w, "h": h,
            "seconds": float(specs["duration"][0]) if "duration" in specs else None,
            "blurb": (summary.splitlines()[0] if summary else "")[:200],
            "about": text[:4000],
            "uses": [],
            "code": code,
            "usable": usable,
            "poster": None,
            "video": None,
            "path": f"templates/{tdir.name}" if usable else None,
            "note": ("现成工程模板：含提示词与 HyperFrames 时间线源码，可直用（先跑源码直用三步修复）。" if usable
                     else "提示词模板：含提示词与演示页源码，但不是 HyperFrames 结构，照提示词重建。") if code
                    else "提示词模板：仅提示词（prompt.md），无源码，照提示词重建。",
        })


def add_hf_ad(items: list[dict[str, Any]], out: list[dict[str, Any]], media_dir: str | None = None) -> None:
    for it in items:
        d = it.get("dimensions") or {}
        pv = it.get("preview") or {}
        poster = pv.get("poster")
        video = pv.get("video")
        if media_dir:
            lp = Path(media_dir).expanduser() / f"hf-{it['name']}.jpg"
            lv = Path(media_dir).expanduser() / f"hf-{it['name']}.mp4"
            if lp.exists():
                poster = str(lp)
            if lv.exists():
                video = str(lv)
        out.append({
            "id": f"hyperframes/{it['name']}",
            "source": "HyperFrames 官方",
            "title": it.get("title") or it["name"],
            "category": "广告模板",
            "tags": it.get("tags", []),
            "w": d.get("width"), "h": d.get("height"),
            "seconds": round(it.get("duration", 0), 1) or None,
            "blurb": (it.get("description") or "")[:200],
            "about": it.get("description") or "",
            "uses": [],
            "code": False,
            "poster": poster,
            "video": video,
            "install": f"npx hyperframes add {it['name']}",
            "note": "官方整片模板，npx hyperframes add 安装后改文案/品牌渲染。",
        })


def add_mmb(path: Path, out: list[dict[str, Any]]) -> None:
    """保留 Make Money Buddy 自有工程模板，避免重建外部索引时把它们覆盖掉。"""
    if not path.is_file():
        return
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                out.append(json.loads(line))


def main() -> None:
    ap = argparse.ArgumentParser()
    # Scenes 只作本机私人参考：索引里不含 Scenes 内容，不随包发布。
    # 会员用 Scenes 的正路是官方 MCP（会员自己的账号与额度），见 SKILL.md。
    ap.add_argument("--scenes", help="（可选，仅本机私人使用）Scenes library.json；不给则不含 Scenes")
    ap.add_argument("--awesome", required=True)
    ap.add_argument("--hf-ad", required=True)
    ap.add_argument("--hf-media", default=None, help="可选：官方模板本地海报目录")
    ap.add_argument(
        "--mmb",
        default=str(Path(__file__).resolve().parent.parent / "library" / "mmb_templates.jsonl"),
        help="MMB 自有模板记录（默认随包记录）",
    )
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    out: list[dict[str, Any]] = []
    if a.scenes:
        print("!! 注意：包含 Scenes 的索引仅供本机私人使用，不要随包发布")
        add_scenes(json.load(open(a.scenes, encoding="utf-8")), out)
    add_mmb(Path(a.mmb).expanduser(), out)
    add_awesome(Path(a.awesome).expanduser(), out)
    add_hf_ad(json.load(open(a.hf_ad, encoding="utf-8")), out, a.hf_media)

    dest = Path(a.out).expanduser()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(dest, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(
        f"写 {dest}：{len(out)} 条（MMB 自有 + awesome MIT + HyperFrames 官方"
        + (" + Scenes 私人" if a.scenes else "")
        + "）"
    )


if __name__ == "__main__":
    main()
