#!/usr/bin/env python3
"""动画·OpenFilm 版（mmb-donghua-openfilm）的工程组装器：把分镜稿 board.json 变成一个 OpenFilm 工程。

产物（都在 --out 目录里）：
  film.html            片段表：字幕轨 / 真人小窗 / 场景页面 / 配音 / 垫乐 / 音效，排在前面的轨在上面
  pages/sN.html        一个场景一页，画面是 t 的纯函数（window.film = { duration, frame(t) }）
  captions/captions.vtt  字幕轨（按影片的秒；字幕不画进页面）
  assets/…             配音、真人素材、垫乐、音效，都复制进工程，工程自包含

规矩出自 OpenFilm 自己的规范与交接文档踩过的坑：场景片段首尾相接（留缝就是黑一帧）、时间收到毫秒、
真人素材短于片子时正放/倒放交替撑满、同轨不重叠（音效贪心分轨）、垫乐循环铺到片尾且首尾淡入淡出。
组装完顺手跑一遍 film_check：生成的工程自己先过一遍渲染前检查。
"""

from __future__ import annotations

import argparse
import html
import json
import math
import re
import shutil
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import board_check  # noqa: E402
import film_check  # noqa: E402
import kit  # noqa: E402

NUMBER = re.compile(r"(\d+(?:\.\d+)?)")
TONE_ORDER = ("orange", "gold", "teal", "blue", "violet", "rose", "olive")
# 色相别名：写分镜稿时按语义写也行。
TONE_ALIASES = {"good": "teal", "bad": "rose", "up": "teal", "down": "rose", "hot": "orange", "primary": "orange"}
SPOT_SECONDS = 0.45  # 一张卡从灰态点亮用多久
FADE_SECONDS = 0.5  # 副标题、署名淡入上浮用多久
COUNT_SECONDS = 0.9  # 数字滚动用多久
WORD_STAGGER = 0.07  # 金句逐词出现的间隔
TAIL_PAD = 0.2  # 配音比画面长时，最后一场顺延后再多留的一点余韵


def tone_color(style: dict[str, Any], key: Any, index: int) -> str:
    """第 index 条拍的颜色：写了 tone 就照它（色相名、语义名或十六进制），没写按顺序轮七色相。"""
    tones: list[str] = style["tones"]
    text = str(key or "").strip()
    if not text:
        return tones[index % len(tones)]
    if text.startswith("#"):
        return text
    name = TONE_ALIASES.get(text.lower(), text.lower())
    if name in TONE_ORDER:
        return tones[TONE_ORDER.index(name) % len(tones)]
    return tones[index % len(tones)]


def split_number(value: str) -> tuple[str, float, str, int]:
    """把「¥1.2万」「73%」拆成（前缀、数值、后缀、小数位）。没有数字时数值为 0。"""
    match = NUMBER.search(value)
    if match is None:
        return "", 0.0, "", 0
    digits = match.group(1)
    decimals = len(digits.split(".", 1)[1]) if "." in digits else 0
    return value[: match.start()], float(digits), value[match.end() :], decimals


def font_size_for(text: str, base: float) -> float:
    """标题字数越多字号越小，保证两行以内放得下。"""
    count = len(text)
    if count <= 14:
        return base
    if count <= 22:
        return base * 0.87
    return base * 0.75


def copy_asset(src: Path, folder: Path, root: Path, used: dict[Path, str]) -> str:
    """把一份素材复制进工程的 folder，返回相对工程根的路径；同一个文件只复制一次。"""
    key = src.resolve()
    if key in used:
        return used[key]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / src.name
    nth = 2
    while target.exists() and target.resolve() != key:
        target = folder / f"{src.stem}-{nth}{src.suffix}"
        nth += 1
    if target.resolve() != key:
        shutil.copy2(src, target)
    relative = target.relative_to(root).as_posix()
    used[key] = relative
    return relative


# ---------------------------------------------------------------- 生成页面


def page_css(style: dict[str, Any], layout: str, pip_pos: str | None) -> str:
    sans = kit.FONT_STACKS["sans"]
    serif = kit.FONT_STACKS["serif"]
    title_font = serif if style["title_font"] == "serif" else sans
    shades = "".join(f"--t{i}:{color};" for i, color in enumerate(style["tones"]))
    room = {
        "rt": ".pip-rt{--title-w:56vw}",
        "rb": ".pip-rb{--content-bottom:30vh}",
        "lb": ".pip-lb{--content-bottom:30vh}",
        "big": ".pip-big .head{top:41vh}.pip-big{--content-top:55vh}",
    }.get(pip_pos or "", "")
    if layout == "title":
        room += ".stage.is-title .head{top:32vh}.stage.is-title .subtitle{margin-top:2.6vh}.stage.is-title.pip-rt .head{top:16vh}"
    return (
        f":root{{--bg:{style['bg']};--card:{style['card']};--ink:{style['ink']};--mute:{style['mute']};--line:{style['line']};"
        f"--accent:{style['accent']};--soft:{style['soft']};{shades}--on:0;--p:0}}\n"
        "*{box-sizing:border-box;margin:0;padding:0}\n"
        f"html,body{{width:100%;height:100%;overflow:hidden;background:var(--bg);color:var(--ink);font-family:{sans};-webkit-font-smoothing:antialiased}}\n"
        ".stage{position:absolute;inset:0;overflow:hidden}\n"
        ".glow{position:absolute;right:-22vw;top:-16vw;width:64vw;height:64vw;border-radius:50%;background:radial-gradient(circle,var(--soft) 0%,rgba(0,0,0,0) 68%)}\n"
        ".glow.b{right:auto;top:auto;left:-26vw;bottom:-20vw;width:58vw;height:58vw;opacity:.8}\n"
        ".brand{position:absolute;right:7vw;top:4.6vh;font-size:2.5vw;font-weight:700;letter-spacing:.08em;color:var(--mute)}\n"
        ".head{position:absolute;left:7vw;right:7vw;top:8.6vh}\n"
        f".title{{font-family:{title_font};font-size:var(--title-size,6.4vw);font-weight:800;line-height:1.22;letter-spacing:.01em;max-width:var(--title-w,86vw);text-wrap:balance;overflow-wrap:anywhere}}\n"
        ".subtitle{font-size:3.5vw;line-height:1.5;font-weight:500;color:var(--mute);margin-top:1.6vh;max-width:var(--title-w,86vw)}\n"
        ".rule{height:.9vw;width:15vw;border-radius:1vw;background:var(--accent);margin-top:2.4vh;transform-origin:left center}\n"
        ".content{position:absolute;left:7vw;right:7vw;top:var(--content-top,26vh);bottom:var(--content-bottom,11.5vh);display:flex;flex-direction:column;justify-content:center;gap:2.2vh}\n"
        ".content.tight{gap:1.4vh}\n"
        ".content.linked{gap:0;justify-content:center}\n"
        ".spot{position:relative;display:flex;align-items:center;gap:3.4vw;padding:2.9vh 4.4vw;border-radius:4.2vw;background:var(--card);"
        "border:.4vw solid color-mix(in srgb,var(--line),var(--tone) calc(var(--on)*100%));"
        "box-shadow:0 .7vh 3vh rgba(0,0,0,.07);transform:translateY(calc((1 - var(--on))*1.3vh))}\n"
        ".disc{flex:none;width:11.4vw;height:11.4vw;border-radius:3.2vw;display:flex;align-items:center;justify-content:center;"
        "background:color-mix(in srgb,var(--bg),var(--tone) calc(var(--on)*24%));color:color-mix(in srgb,var(--mute),var(--tone) calc(var(--on)*100%));font-size:4.6vw;font-weight:900}\n"
        ".ic{width:6.4vw;height:6.4vw}\n"
        ".tx{flex:1;min-width:0;display:flex;flex-direction:column;gap:.7vh}\n"
        ".tx b{font-size:4.7vw;font-weight:800;line-height:1.25;color:color-mix(in srgb,var(--mute),var(--ink) calc(var(--on)*100%))}\n"
        ".tx span{font-size:3.4vw;line-height:1.45;font-weight:400;color:color-mix(in srgb,var(--line),var(--mute) calc(var(--on)*100%))}\n"
        ".bar{position:absolute;left:4.4vw;right:4.4vw;bottom:1.5vh;height:.55vw;border-radius:1vw;background:var(--tone);transform-origin:left center;transform:scaleX(var(--on))}\n"
        ".link{display:block;width:.5vw;height:2.4vh;margin-left:9.3vw;border-radius:1vw;background:color-mix(in srgb,var(--line),var(--tone) calc(var(--on)*100%));transform-origin:center top}\n"
        ".big{font-size:23vw;font-weight:900;line-height:1;letter-spacing:-.02em;color:var(--tone);font-variant-numeric:tabular-nums}\n"
        ".lab{font-size:4.6vw;font-weight:800;margin-top:1.8vh}\n"
        ".note{font-size:3.5vw;line-height:1.5;color:var(--mute);margin-top:1vh}\n"
        ".edge{flex:none;align-self:stretch;width:1.6vw;border-radius:1vw;background:color-mix(in srgb,var(--line),var(--tone) calc(var(--on)*100%))}\n"
        ".row{display:flex;align-items:center;gap:3vw}\n"
        ".rlab{flex:none;width:22vw;font-size:3.7vw;font-weight:700;line-height:1.25;color:color-mix(in srgb,var(--mute),var(--ink) calc(var(--on)*100%))}\n"
        ".track{flex:1;height:5.6vh;border-radius:1.4vw;background:color-mix(in srgb,var(--line) 60%,var(--card));overflow:hidden}\n"
        ".fill{display:block;height:100%;border-radius:1.4vw;background:color-mix(in srgb,var(--line),var(--tone) calc(var(--on)*100%));transform-origin:left center;transform:scaleX(var(--p))}\n"
        ".rval{flex:none;width:19vw;text-align:right;font-size:5.4vw;font-weight:900;line-height:1;font-variant-numeric:tabular-nums;color:color-mix(in srgb,var(--mute),var(--tone) calc(var(--on)*100%))}\n"
        ".qmark{font-family:Georgia,serif;font-size:30vw;line-height:.6;color:var(--accent);opacity:.5}\n"
        ".quote{font-size:7.6vw;font-weight:800;line-height:1.38;margin-top:3vh}\n"
        f".quote.serif{{font-family:{serif}}}\n"
        ".quote .w{display:inline-block;opacity:var(--w,.22);transform:translateY(calc((1 - var(--w,.22))*1.6vh))}\n"
        ".by{font-size:3.6vw;color:var(--mute);margin-top:3.4vh}\n"
        f".cta{{position:relative;display:flex;align-items:center;gap:3.4vw;margin-top:4vh;padding:3.4vh 4.6vw;border-radius:4.6vw;background:var(--accent);color:{style['bg']}}}\n"
        ".cta .disc{background:rgba(255,255,255,.22);color:inherit}\n"
        ".cta .tx b{font-size:5.2vw;color:inherit}\n"
        ".cta .tx span{font-size:3.5vw;color:rgba(255,255,255,.9)}\n"
        + room
    )


PAGE_RUNTIME = r"""(function () {
  "use strict";
  var D = __DATA__;
  function byId(id) { return document.getElementById(id); }
  function clamp01(x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }
  function prog(t, at, dur) { return clamp01((t - at) / dur); }
  function easeOut(p) { return 1 - Math.pow(1 - p, 3); }
  function fixed(p) { return p.toFixed(4); }
  function pick(list, make) {
    var out = [], i, el;
    for (i = 0; i < list.length; i++) { el = byId(list[i].id); if (el) { out.push(make(el, list[i])); } }
    return out;
  }
  var spots = pick(D.spots, function (el, s) { return { el: el, at: s.at }; });
  var fades = pick(D.fades, function (el, f) { return { el: el, at: f.at, lift: f.lift }; });
  var grows = pick(D.grows, function (el, g) { return { el: el, at: g.at, dur: g.dur, axis: g.axis }; });
  var counts = pick(D.counters, function (el, c) { return { el: el, at: c.at, to: c.to, dec: c.dec, pre: c.pre, suf: c.suf }; });
  var bars = pick(D.bars, function (el, b) { return { el: el, at: b.at, ratio: b.ratio, val: byId(b.val), to: b.to, dec: b.dec, pre: b.pre, suf: b.suf }; });
  var quotes = pick(D.words, function (el, w) {
    var words = [], source = el.textContent, pieces, part, i, span;
    if (window.Intl && Intl.Segmenter) {
      pieces = new Intl.Segmenter("zh-Hans", { granularity: "word" }).segment(source);
      for (part of pieces) { words.push(part.segment); }
    } else { words = source.split(""); }
    el.textContent = "";
    for (i = 0; i < words.length; i++) {
      if (!words[i]) { continue; }
      span = document.createElement("span");
      span.className = "w";
      span.textContent = words[i];
      el.appendChild(span);
    }
    return { el: el, spans: el.children, at: w.at };
  });
  function text(c, p) {
    return c.pre + (c.to * p).toFixed(c.dec) + c.suf;
  }
  function frame(t) {
    var p, i, c, k;
    for (i = 0; i < spots.length; i++) { p = easeOut(prog(t, spots[i].at, D.spot)); spots[i].el.style.setProperty("--on", fixed(p)); }
    for (i = 0; i < fades.length; i++) { p = easeOut(prog(t, fades[i].at, D.fade)); fades[i].el.style.opacity = fixed(p); fades[i].el.style.transform = "translateY(" + ((1 - p) * fades[i].lift).toFixed(2) + "px)"; }
    for (i = 0; i < grows.length; i++) { p = easeOut(prog(t, grows[i].at, grows[i].dur)); grows[i].el.style.transform = "scale" + grows[i].axis + "(" + fixed(p) + ")"; }
    for (i = 0; i < counts.length; i++) { c = counts[i]; p = easeOut(prog(t, c.at, D.count)); c.el.textContent = text(c, p); }
    for (i = 0; i < bars.length; i++) {
      c = bars[i]; p = easeOut(prog(t, c.at, D.count));
      c.el.style.setProperty("--p", fixed(p * c.ratio));
      c.el.style.setProperty("--on", fixed(p));
      if (c.val) { c.val.textContent = text(c, p); c.val.style.setProperty("--on", fixed(p)); }
    }
    for (i = 0; i < quotes.length; i++) {
      for (k = 0; k < quotes[i].spans.length; k++) {
        p = easeOut(prog(t, quotes[i].at + k * D.stagger, D.word));
        quotes[i].spans[k].style.setProperty("--w", fixed(0.22 + 0.78 * p));
      }
    }
  }
  window.film = { duration: D.duration, frame: function (t) { frame(t); } };
  /* selfplay:start */
  if (!window.filmHost) {
    var started = null;
    var loop = function (now) {
      if (started === null) { started = now; }
      frame(((now - started) / 1000) % D.duration);
      window.requestAnimationFrame(loop);
    };
    window.requestAnimationFrame(loop);
  }
  /* selfplay:end */
})();"""


def page_html(scene: dict[str, Any], meta: dict[str, Any], style: dict[str, Any], pip_pos: str | None, height: int) -> str:
    """一个场景一页：Python 端把画面摆好（第一帧就有标题与灰态的槽位），页面里的 frame(t) 只管按时间点亮。"""
    layout = scene["layout"]
    rule = kit.LAYOUTS[layout]
    start, end = float(scene["start"]), float(scene["end"])
    title = html.escape(str(scene.get("title") or "").strip())
    subtitle = html.escape(str(scene.get("subtitle") or "").strip())
    brand = html.escape(str(meta.get("brand") or "").strip())
    items = scene.get("items") or []

    def local(at: Any) -> float:
        """拍的时间换成这一页自己的秒（页面的 t 从 0 起）。"""
        return round(float(at) - start, 3)

    data: dict[str, Any] = {"spots": [], "fades": [], "grows": [], "counters": [], "bars": [], "words": []}
    body: list[str] = ['<div class="glow"></div>', '<div class="glow b"></div>']
    head: list[str] = []
    content: list[str] = []
    content_cls = "content"
    lift = round(height * 0.016)

    if brand:
        body.append(f'<div class="brand">{brand}</div>')
    if title:
        size = font_size_for(str(scene.get("title") or ""), 6.4)
        head.append(f'<div class="title" style="--title-size:{size:.2f}vw">{title}</div>')
    if subtitle:
        head.append(f'<div class="subtitle" id="sub">{subtitle}</div>')
        data["fades"].append({"id": "sub", "at": 0.3, "lift": lift})

    if layout == "title":
        head.append('<div class="rule" id="rule"></div>')
        data["grows"].append({"id": "rule", "at": 0.0, "dur": 0.7, "axis": "X"})
        if subtitle:
            data["fades"][-1]["at"] = 0.55
        content = []
    elif layout == "points":
        for nth, item in enumerate(items, 1):
            color = tone_color(style, item.get("tone"), nth - 1)
            icon = f'<div class="disc">{kit.icon_svg(str(item["icon"]))}</div>' if item.get("icon") else f'<div class="disc">{nth}</div>'
            content.append(
                f'<div class="spot" id="k{nth}" style="--tone:{color}">{icon}'
                f'<div class="tx"><b>{html.escape(str(item.get("heading") or ""))}</b>'
                + (f'<span>{html.escape(str(item.get("body")))}</span>' if item.get("body") else "")
                + "</div></div>"
            )
            data["spots"].append({"id": f"k{nth}", "at": local(item["at"])})
        if len(items) >= 4:
            content_cls += " tight"
    elif layout == "steps":
        content_cls += " linked"
        for nth, item in enumerate(items, 1):
            color = tone_color(style, item.get("tone"), nth - 1)
            if nth > 1:
                content.append(f'<i class="link" id="l{nth}" style="--tone:{color}"></i>')
                data["spots"].append({"id": f"l{nth}", "at": local(item["at"])})
            content.append(
                f'<div class="spot" id="k{nth}" style="--tone:{color}"><div class="disc">{nth}</div>'
                f'<div class="tx"><b>{html.escape(str(item.get("heading") or ""))}</b>'
                + (f'<span>{html.escape(str(item.get("body")))}</span>' if item.get("body") else "")
                + "</div></div>"
            )
            data["spots"].append({"id": f"k{nth}", "at": local(item["at"])})
    elif layout == "stat":
        first = items[0]
        pre, value, suf, decimals = split_number(str(first.get("value") or "0"))
        color = tone_color(style, first.get("tone"), 0)
        content.append(
            f'<div><div class="big" id="big" style="--tone:{color}">{html.escape(pre)}0{html.escape(suf)}</div>'
            + (f'<div class="lab">{html.escape(str(first.get("label") or first.get("heading") or ""))}</div>' if first.get("label") or first.get("heading") else "")
            + (f'<p class="note">{html.escape(str(first["body"]))}</p>' if first.get("body") else "")
            + "</div>"
        )
        data["counters"].append({"id": "big", "at": local(first["at"]), "to": value, "dec": decimals, "pre": pre, "suf": suf})
        for nth, item in enumerate(items[1:], 2):
            color = tone_color(style, item.get("tone"), nth - 1)
            content.append(
                f'<div class="spot" id="k{nth}" style="--tone:{color}"><div class="tx"><b>{html.escape(str(item.get("heading") or ""))}</b>'
                + (f'<span>{html.escape(str(item.get("body")))}</span>' if item.get("body") else "")
                + "</div></div>"
            )
            data["spots"].append({"id": f"k{nth}", "at": local(item["at"])})
    elif layout == "compare":
        for nth, item in enumerate(items, 1):
            color = tone_color(style, item.get("tone", "bad" if nth == 1 else "good"), nth - 1)
            content.append(
                f'<div class="spot" id="k{nth}" style="--tone:{color}"><i class="edge"></i>'
                f'<div class="tx"><b>{html.escape(str(item.get("heading") or ""))}</b>'
                + (f'<span>{html.escape(str(item.get("body")))}</span>' if item.get("body") else "")
                + "</div></div>"
            )
            data["spots"].append({"id": f"k{nth}", "at": local(item["at"])})
    elif layout == "bars":
        numbers = [split_number(str(item.get("value") or "0")) for item in items]
        top = max((n[1] for n in numbers), default=1.0) or 1.0
        for nth, (item, (pre, value, suf, decimals)) in enumerate(zip(items, numbers), 1):
            color = tone_color(style, item.get("tone"), nth - 1)
            content.append(
                f'<div class="row" id="r{nth}" style="--tone:{color}"><div class="rlab">{html.escape(str(item.get("heading") or item.get("label") or ""))}</div>'
                f'<div class="track"><i class="fill" id="f{nth}"></i></div>'
                f'<div class="rval" id="v{nth}">{html.escape(pre)}0{html.escape(suf)}</div></div>'
            )
            data["bars"].append({"id": f"f{nth}", "val": f"v{nth}", "at": local(item["at"]), "ratio": value / top, "to": value, "dec": decimals, "pre": pre, "suf": suf})
            data["spots"].append({"id": f"r{nth}", "at": local(item["at"])})
    elif layout == "quote":
        item = items[0]
        content.append('<div class="qmark">“</div>')
        serif = " serif" if style["title_font"] == "serif" else ""
        content.append(f'<div class="quote{serif}" id="q">{html.escape(str(item.get("heading") or ""))}</div>')
        data["words"].append({"id": "q", "at": local(item["at"])})
        if item.get("body"):
            content.append(f'<div class="by" id="by">—— {html.escape(str(item["body"]))}</div>')
            data["fades"].append({"id": "by", "at": min(local(item["at"]) + 0.8, end - start - 0.2), "lift": lift})
    elif layout == "outro":
        item = items[0] if items else {}
        color = tone_color(style, item.get("tone", "primary"), 0)
        icon = f'<div class="disc">{kit.icon_svg(str(item["icon"]))}</div>' if item.get("icon") else ""
        content.append(
            f'<div class="cta" id="k1" style="--tone:{color}">{icon}'
            f'<div class="tx"><b>{html.escape(str(item.get("heading") or ""))}</b>'
            + (f'<span>{html.escape(str(item.get("body")))}</span>' if item.get("body") else "")
            + "</div></div>"
        )
        data["fades"].append({"id": "k1", "at": local(item["at"]) if item.get("at") is not None else 0.4, "lift": lift * 2})

    stage_cls = "stage" + (" is-title" if layout == "title" else "") + (f" pip-{pip_pos}" if pip_pos else "")
    data.update({"duration": round(end - start, 3), "spot": SPOT_SECONDS, "fade": FADE_SECONDS, "count": COUNT_SECONDS, "word": FADE_SECONDS, "stagger": WORD_STAGGER})
    encoded = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return (
        '<!doctype html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8">\n'
        f'<meta name="viewport" content="width={int(meta["width"])}, height={int(meta["height"])}">\n'
        f"<title>{title or rule['name']}</title>\n"
        f"<style>\n{page_css(style, layout, pip_pos)}</style>\n</head>\n"
        f'<body>\n<div class="{stage_cls}">\n' + "\n".join(body)
        + (f'\n<div class="head">\n' + "\n".join(head) + "\n</div>" if head else "")
        + (f'\n<div class="{content_cls}">\n' + "\n".join(content) + "\n</div>" if content else "")
        + f"\n</div>\n<script>\n{PAGE_RUNTIME.replace('__DATA__', encoded)}</script>\n</body>\n</html>\n"
    )


# ---------------------------------------------------------------- 字幕轨


def stamp(seconds: float) -> str:
    """秒 → WebVTT 的时间写法（HH:MM:SS.mmm）。"""
    millis = int(round(seconds * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def captions_vtt(captions: list[dict[str, Any]], dark: bool) -> str:
    sans = kit.FONT_STACKS["sans"]
    color, background = ("#F5F3FF", "rgba(16,17,28,0.78)") if dark else ("#1F2329", "rgba(255,255,255,0.9)")
    lines = [
        "WEBVTT",
        "",
        "STYLE",
        "::cue {",
        f"  font-family: {sans};",
        "  font-size: 4.3vh;",
        "  font-weight: 700;",
        "  line-height: 1.35;",
        f"  color: {color};",
        f"  background-color: {background};",
        "}",
        "",
    ]
    for cap in captions:
        text = html.escape(str(cap.get("text") or "").strip(), quote=False)
        if not text:
            continue
        lines.append(f"{stamp(float(cap['start']))} --> {stamp(float(cap['end']))} line:89% position:50% align:center size:86%")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- 片段表


def place(pip_pos: str, width: int, height: int, ratio: float) -> tuple[int, int, int, int]:
    """真人小窗摆在哪：位置、窗口大小（px），按舞台比例算，人物保持原比例、不裁切。"""
    if pip_pos == "big":
        w = width * 0.86
        h = w / ratio
        if h > height * 0.3:
            h = height * 0.3
            w = h * ratio
        return int(round((width - w) / 2)), int(round(height * 0.12)), int(round(w)), int(round(h))
    w = width * 0.30
    h = w / ratio
    if h > height * 0.22:
        h = height * 0.22
        w = h * ratio
    w, h = int(round(w)), int(round(h))
    if pip_pos == "rt":
        return width - int(round(width * 0.05)) - w, int(round(height * 0.105)), w, h
    top = height - int(round(height * 0.20)) - h
    return (int(round(width * 0.05)), top, w, h) if pip_pos == "lb" else (width - int(round(width * 0.05)) - w, top, w, h)


def pip_clips(scenes: list[dict[str, Any]], default_pos: str, source: float, width: int, height: int, ratio: float, used_ids: set[str]) -> tuple[list[str], list[str]]:
    """真人小窗的片段：每个场景一个位置，素材短于这场就正放/倒放交替撑满；换位置时前 0.45 秒平移过去。"""
    clips: list[str] = []
    keyframes: list[str] = []
    previous: tuple[str, tuple[int, int, int, int]] | None = None
    forward = True
    number = 0
    full = max(0.1, source - 0.02)  # 出点留 0.02s 余量，不超过素材的实际时长
    for scene in scenes:
        # 全程用整毫秒推进：一段接一段，浮点误差攒不出缝来
        cursor_ms = int(round(float(scene["start"]) * 1000))
        remain_ms = int(round(float(scene["end"]) * 1000)) - cursor_ms
        pos = str(scene.get("pip_pos") or default_pos)
        left, top, w, h = place(pos, width, height, ratio)
        first = True
        while remain_ms > 0:
            piece_ms = min(int(round(full * 1000)), remain_ms)
            number += 1
            clip_id = f"pip-{number}"
            used_ids.add(clip_id)
            style = f"left: {left}px; top: {top}px; width: {w}px; height: {h}px"
            motion = ""
            if first and previous is not None and previous[0] != pos:
                name = f"pip-move-{number}"
                dx, dy = previous[1][0] - left, previous[1][1] - top
                keyframes.append(f"@keyframes {name} {{ from {{ translate: {dx}px {dy}px }} to {{ translate: 0px 0px }} }}")
                motion = f"; animation: {name} 0.45s ease-out both"
            reverse = " reverse" if not forward else ""
            clips.append(
                f'  <video id="{clip_id}" class="pip" src="__PIP_SRC__#t=0,{board_check.sec(piece_ms / 1000.0)}" '
                f'at="{board_check.sec(cursor_ms / 1000.0)}"{reverse} muted style="{style}{motion}"></video>'
            )
            cursor_ms += piece_ms
            remain_ms -= piece_ms
            forward = not forward
            first = False
        previous = (pos, (left, top, w, h))
    return clips, keyframes


def build_film(board_path: Path, out_dir: Path) -> int:
    board = json.loads(board_path.read_text(encoding="utf-8"))
    must, _, _ = board_check.check_board(board, board_path.parent)
    if must:
        print("分镜稿没通过硬规则校验，不组装工程。先改到「必须改」清零：", file=sys.stderr)
        for item in must:
            print(f"  - {item}", file=sys.stderr)
        return 1

    meta = board["meta"]
    style = dict(kit.STYLES[str(meta["style"])])
    if str(meta.get("accent") or "").strip():
        style["accent"] = str(meta["accent"]).strip()
    width, height = int(meta["width"]), int(meta["height"])
    scenes = [dict(scene) for scene in board["scenes"]]
    # 场次边界收到毫秒，并让相邻两场共用同一个边界：片段之间才真的首尾相接
    for index, scene in enumerate(scenes):
        scene["start"] = board_check.quantize(float(scene["start"]))
        scene["end"] = board_check.quantize(float(scene["end"]))
        if index:
            scene["start"] = scenes[index - 1]["end"]
    total = float(scenes[-1]["end"])

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pages").mkdir(exist_ok=True)
    (out_dir / "captions").mkdir(exist_ok=True)
    used: dict[Path, str] = {}
    used_ids: set[str] = {str(scene["id"]) for scene in scenes}

    # ---- 配音：复制进工程，排成一条轨；配音比画面长时最后一场顺延，片尾不黑
    voice_clips: list[str] = []
    voice_end = 0.0
    for index, clip in enumerate(board["voice"], 1):
        source = board_check.resolve(board_path.parent, str(clip["src"]))
        relative = copy_asset(source, out_dir / "assets" / "vo", out_dir, used)
        length = board_check.media_duration(source) or 0.0
        start = float(clip.get("start") or 0.0)
        end = float(clip["end"]) if clip.get("end") not in (None, "") else max(length - 0.02, 0.1)
        at = board_check.quantize(float(clip.get("at", 0.0)))
        clip_id = str(clip.get("id") or f"vo{index}")
        while clip_id in used_ids:
            clip_id += "-vo"
        used_ids.add(clip_id)
        voice_clips.append(f'  <audio id="{clip_id}" src="{relative}#t={board_check.sec(start)},{board_check.sec(end)}" at="{board_check.sec(at)}"></audio>')
        voice_end = max(voice_end, at + (end - start))
    if voice_end > total:
        print(f"配音比画面长 {board_check.sec(voice_end - total)}s：最后一场顺延到配音结束处，片尾不留黑场。")
        total = board_check.quantize(voice_end + TAIL_PAD)
        scenes[-1]["end"] = total

    # ---- 场景页面
    pip = board.get("pip") or None
    default_pos = str((pip or {}).get("pos") or "rb")
    scene_clips: list[str] = []
    for scene in scenes:
        page = page_html(scene, meta, style, str(scene.get("pip_pos") or default_pos) if pip else None, height)
        (out_dir / "pages" / f"{scene['id']}.html").write_text(page, encoding="utf-8")
        page_len = board_check.sec(float(scene["end"]) - float(scene["start"]))
        scene_clips.append(
            f'  <iframe id="{scene["id"]}" src="pages/{scene["id"]}.html#t=0,{page_len}" at="{board_check.sec(float(scene["start"]))}" '
            f'style="left: 0px; top: 0px; width: {width}px; height: {height}px"></iframe>'
        )

    # ---- 字幕轨（深底配浅字、浅底配深字）
    (out_dir / "captions" / "captions.vtt").write_text(captions_vtt(board.get("captions") or [], kit.is_dark(str(style["bg"]))), encoding="utf-8")

    # ---- 垫乐：切成等长的几段循环铺到片尾（不留零点几秒的尾巴），首段淡入、末段淡出
    music_clips: list[str] = []
    bgm = board.get("bgm")
    if bgm:
        source = board_check.resolve(board_path.parent, str(bgm["src"]))
        relative = copy_asset(source, out_dir / "assets" / "bgm", out_dir, used)
        length = board_check.media_duration(source) or 0.0
        volume = float(bgm.get("volume", 0.16))
        if length > 0.1:
            piece = max(0.1, length - 0.02)  # 出点留 0.02s 余量，不超过素材的实际时长
            count = math.ceil(total / piece - 1e-9)
        else:
            piece, count = total, 1
        step = total / count
        for index in range(count):
            at = board_check.quantize(index * step)
            # 每段长一个步长；末段正好铺到片尾（都比素材短 0.02s 以上，出点不越界）
            span = total - at if index == count - 1 else min(step, piece)
            fade_in = min(1.5, span / 2) if index == 0 else 0.0
            fade_out = min(2.0, span / 2) if index == count - 1 else 0.0
            override = f' overrides=\'[{{"fade":[{board_check.sec(fade_in)},{board_check.sec(fade_out)}]}}]\'' if fade_in or fade_out else ""
            music_clips.append(
                f'  <audio id="bgm-{index + 1}" src="{relative}#t=0,{board_check.sec(span)}" at="{board_check.sec(at)}" volume="{volume:g}"{override}></audio>'
            )

    # ---- 音效：贪心分轨，同轨不重叠
    effect_tracks: list[list[tuple[float, float, str]]] = []
    for index, effect in enumerate(board.get("sfx") or [], 1):
        source = board_check.resolve(board_path.parent, str(effect["src"]))
        relative = copy_asset(source, out_dir / "assets" / "sfx", out_dir, used)
        length = board_check.media_duration(source) or 1.0
        at = board_check.quantize(float(effect.get("at", 0.0)))
        span = min(length, max(0.05, total - at))
        volume = float(effect.get("volume", 0.6))
        clip_id = f"sfx-{index}"
        used_ids.add(clip_id)
        entry = (at, at + span, f'  <audio id="{clip_id}" src="{relative}#t=0,{board_check.sec(span)}" at="{board_check.sec(at)}" volume="{volume:g}"></audio>')
        for track in effect_tracks:
            if all(at >= end or at + span <= begin for begin, end, _ in track):
                track.append(entry)
                break
        else:
            effect_tracks.append([entry])

    # ---- 真人小窗
    pip_section = ""
    pip_src = ""
    keyframes: list[str] = []
    if pip:
        source = board_check.resolve(board_path.parent, str(pip["src"]))
        pip_src = copy_asset(source, out_dir / "assets" / "pip", out_dir, used)
        size = board_check.media_size(source) or (16, 9)
        ratio = size[0] / size[1] if size[1] else 16 / 9
        source_len = board_check.media_duration(source)
        if source_len is None:
            print(f"读不出真人素材的时长（需要 ffprobe）：{source}", file=sys.stderr)
            return 1
        clips, keyframes = pip_clips(scenes, default_pos, source_len, width, height, ratio, used_ids)
        pip_section = "<section>\n" + "\n".join(clip.replace("__PIP_SRC__", pip_src) for clip in clips) + "\n</section>\n"

    film_css = [".pip { object-fit: contain; border-radius: 22px; background: #10131C; box-shadow: 0 10px 30px rgba(0,0,0,.28); }", *keyframes]
    film = (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n<meta charset=\"utf-8\">\n"
        f'<meta name="viewport" content="width={width}, height={height}">\n'
        f"<title>{html.escape(str(meta.get('title') or 'film'))}</title>\n"
        "<style>\n" + "\n".join(film_css) + "\n</style>\n</head>\n<body>\n"
        "<section>\n  <track kind=\"captions\" src=\"captions/captions.vtt\" srclang=\"zh\" label=\"中文字幕\">\n</section>\n"
        + pip_section
        + "<section>\n" + "\n".join(scene_clips) + "\n</section>\n"
        + "<section>\n" + "\n".join(voice_clips) + "\n</section>\n"
        + ("<section>\n" + "\n".join(music_clips) + "\n</section>\n" if music_clips else "")
        + "".join("<section>\n" + "\n".join(clip for _, _, clip in track) + "\n</section>\n" for track in effect_tracks)
        + "</body>\n</html>\n"
    )
    (out_dir / "film.html").write_text(film, encoding="utf-8")

    problems, _ = film_check.check_project(out_dir)
    if problems:
        print("工程组装完了，但没过渲染前检查（这不该发生，请把它当成 bug 报给维护者）：", file=sys.stderr)
        for item in problems:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(f"已组装 OpenFilm 工程：{out_dir}")
    print(f"  片长 {board_check.sec(total)}s · {width}×{height} · {len(scenes)} 个场景 · 风格 {style['name']}")
    print(f"  配音 {len(voice_clips)} 条 · 字幕 {len(board.get('captions') or [])} 行 · 真人小窗 {'有' if pip else '无'} · 垫乐 {'有' if music_clips else '无'} · 音效 {sum(len(t) for t in effect_tracks)} 个")
    print("渲染前检查：通过。接着看帧：npx -y openfilm@latest film look 0.5 3 8")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

    ap = argparse.ArgumentParser(description="动画·OpenFilm 版：把分镜稿 board.json 组装成 OpenFilm 工程")
    ap.add_argument("board", help="board.json 路径")
    ap.add_argument("--out", required=True, help="工程目录（写入 film.html、pages/、captions/、assets/）")
    args = ap.parse_args(argv)
    return build_film(Path(args.board).expanduser().resolve(), Path(args.out).expanduser().resolve())


if __name__ == "__main__":
    raise SystemExit(main())
