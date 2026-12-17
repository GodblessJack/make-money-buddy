"""本体成长页：简洁人形、六维雷达与环绕式立体卡片。

只用标准库和浏览器原生能力，不依赖 Three.js。六张卡片围绕固定镜头做椭圆轨道，
通过真实的前后层级让人物遮挡后排卡片；文字仍是普通 HTML，保证中文清晰和可点击。
"""

from __future__ import annotations

import base64
import html
import json
import math
import re
from pathlib import Path
from typing import Any


LEVEL_LABELS: tuple[str, ...] = (
    "未记录",
    "少量记录",
    "部分记录",
    "覆盖较多",
    "记录较全",
    "记录较全",
)

AXES: dict[str, tuple[str, str]] = {
    "soul": ("人设", "人设记录覆盖"),
    "pinwei": ("品味", "品味记录覆盖"),
    "shengyi": ("生意", "生意记录覆盖"),
    "huaxiang": ("画像", "画像记录覆盖"),
    "zhanghao": ("账号", "账号记录覆盖"),
    "dongcha": ("洞察", "洞察记录覆盖"),
}

STAGE_COPY: dict[int, str] = {
    1: "记录较少",
    2: "已有基础记录",
    3: "记录覆盖较多",
}

STAGE_SENTENCE: dict[int, str] = {
    1: "这些数字只表示本地已经保存了多少记录，不代表个人能力或信息价值。",
    2: "这里统计已有记录的覆盖程度；具体是否适用，由 Agent 在任务中判断。",
    3: "这里只汇总本地记录的数量与覆盖；没有评价信息是否有用或是否应被采用。",
}

INTERVIEW_FOCUS: dict[str, str] = {
    "soul": "确认我是谁、想帮助谁、说话方式和不能碰的边界",
    "pinwei": "从已有逐字稿和材料里提炼我的语气、口头禅、判断标准和表达禁区",
    "shengyi": "理清我卖什么、卖给谁、怎么交付、凭什么由我来讲，以及明确不做什么",
    "huaxiang": "补齐我的经历、优势、偏好、阶段目标和当前最重要的判断",
    "zhanghao": "补齐我的平台、账号定位、代表作品、读者画像和希望带来的行动",
    "dongcha": "从我的经历、要求和复盘里提炼可以长期复用的判断和原则",
}


def interview_prompt(key: str, level: int | None = None, summary: str = "") -> str:
    """根据当前最弱维度、阶段和已有记录，生成可粘到 Agent 的采访指令。"""
    name = AXES[key][0]
    focus = INTERVIEW_FOCUS[key]
    verb = "继续深化" if level is not None and level >= 5 else "补齐"
    current = ""
    if level is not None:
        if level <= 0 or not summary:
            current = "这一块目前还没有形成记录。"
        else:
            current = (
                f"这一块现在到「{LEVEL_LABELS[level]}」阶段，"
                f"已有的记录概括是：{summary}。请先沿用已经确认的内容，不要重复问。"
            )
    return (
        f"请使用采访 skill（mmb-caifang），带我{verb} MMB 本体里的「{name}」。"
        "先读我已有的画像、人设、品味、生意、账号档案和洞察，只问我真正缺的部分；"
        f"{current}这一轮重点帮我{focus}。一次只问我一个问题，不要让我填表，也不要凭空编造。"
        "聊完后请直接帮我写回大脑里对应的记录，并告诉我这次补全了什么、还有哪些可以下次继续。"
    )


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def growth_level(card: Any) -> int:
    """把档案完整度折成五级成长，0 表示尚未发现，1—5 表示逐渐长成。"""
    if not getattr(card, "has_content", False) or getattr(card, "completeness", 0) <= 0:
        return 0
    score = int(card.completeness)
    if score < 20:
        return 1
    if score < 40:
        return 2
    if score < 60:
        return 3
    if score < 85:
        return 4
    return 5


def _plain_copy(card: Any, limit: int = 58) -> str:
    """卡片上只放会员能读懂的一句话，不露本机路径，不把卷宗正文整段摊开。"""
    text = " ".join(str(card.title or "").split())
    text = re.sub(r"`?/(?:Users|Volumes|home)/[^`；。，、\s]+`?", "", text)
    if not card.has_content:
        text = " ".join(str(card.excerpt or text).split())
    text = text.strip("；;，,。 ")
    if len(text) > limit:
        text = text[:limit].rstrip() + "…"
    return text


def _radar_svg(cards: list[Any]) -> str:
    """六轴五级雷达。每一根轴都带 data-id，方便与环绕卡片联动。"""
    cx, cy, radius = 150.0, 143.0, 88.0
    angles = [(-90 + index * 60) * math.pi / 180 for index in range(6)]

    def points(scale: float) -> str:
        return " ".join(
            f"{cx + math.cos(angle) * radius * scale:.1f},{cy + math.sin(angle) * radius * scale:.1f}"
            for angle in angles
        )

    rings = "".join(
        f'<polygon class="radar-ring" points="{points(level / 5)}"/>'
        for level in range(1, 6)
    )
    data_points = " ".join(
        f"{cx + math.cos(angle) * radius * (growth_level(card) / 5):.1f},"
        f"{cy + math.sin(angle) * radius * (growth_level(card) / 5):.1f}"
        for angle, card in zip(angles, cards, strict=True)
    )

    axes: list[str] = []
    for angle, card in zip(angles, cards, strict=True):
        short, _long = AXES[card.key]
        ex = cx + math.cos(angle) * radius
        ey = cy + math.sin(angle) * radius
        lx = cx + math.cos(angle) * (radius + 31)
        ly = cy + math.sin(angle) * (radius + 31)
        vx = cx + math.cos(angle) * radius * (growth_level(card) / 5)
        vy = cy + math.sin(angle) * radius * (growth_level(card) / 5)
        axes.append(
            f'<g class="radar-axis" data-id="{_esc(card.key)}" tabindex="0" role="button" '
            f'aria-label="查看{_esc(short)}">'
            f'<line x1="{cx:.1f}" y1="{cy:.1f}" x2="{ex:.1f}" y2="{ey:.1f}"/>'
            f'<circle class="radar-vertex" cx="{vx:.1f}" cy="{vy:.1f}" r="4.2"/>'
            f'<text x="{lx:.1f}" y="{ly:.1f}">{_esc(short)}</text>'
            "</g>"
        )

    return (
        '<svg class="radar-chart" viewBox="0 0 300 286" role="img" '
        'aria-label="六维本体记录雷达，当前值来自已有记录的覆盖程度">'
        f'<g class="radar-rings">{rings}</g>'
        f'<polygon class="radar-value" points="{data_points}"/>'
        f'<g class="radar-axes">{"".join(axes)}</g>'
        "</svg>"
    )


def _human_svg(ratio: int) -> str:
    """同一副简洁人形，用由下向上生长填色表达整体阶段，不变形、不做机器人。"""
    ratio = max(0, min(100, ratio))
    edge = 1 - ratio / 100
    fill = (
        '<linearGradient id="personFill" x1="0" y1="0" x2="0" y2="470" '
        'gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="#F6F0DF"/>'
        f'<stop offset="{edge:.3f}" stop-color="#F6F0DF"/>'
        f'<stop offset="{min(1, edge + 0.028):.3f}" stop-color="#A8C47A"/>'
        f'<stop offset="1" stop-color="#E0AF4A"/>'
        "</linearGradient>"
        '<linearGradient id="limbFill" x1="0" y1="0" x2="0" y2="470" '
        'gradientUnits="userSpaceOnUse">'
        f'<stop offset="0" stop-color="#F6F0DF"/>'
        f'<stop offset="{edge:.3f}" stop-color="#F6F0DF"/>'
        f'<stop offset="{min(1, edge + 0.028):.3f}" stop-color="#A8C47A"/>'
        f'<stop offset="1" stop-color="#E0AF4A"/>'
        "</linearGradient>"
    )
    return (
        '<svg class="person-svg" viewBox="0 0 300 470" role="img" '
        'aria-label="本地本体记录示意图">'
        f"<defs>{fill}</defs>"
        '<ellipse class="person-shadow" cx="150" cy="446" rx="82" ry="12"/>'
        '<g class="person-body">'
        '<path class="limb-outline" d="M116 142 C95 159 85 198 84 250 '
        'C84 279 86 304 90 325"/>'
        '<path class="limb-outline" d="M184 142 C205 159 215 198 216 250 '
        'C216 279 214 304 210 325"/>'
        '<path class="limb-fill" d="M116 142 C95 159 85 198 84 250 '
        'C84 279 86 304 90 325"/>'
        '<path class="limb-fill" d="M184 142 C205 159 215 198 216 250 '
        'C216 279 214 304 210 325"/>'
        '<ellipse class="body-fill hand-shape" cx="90" cy="334" rx="7.5" ry="10.5" '
        'transform="rotate(-7 90 334)"/>'
        '<ellipse class="body-fill hand-shape" cx="210" cy="334" rx="7.5" ry="10.5" '
        'transform="rotate(7 210 334)"/>'
        '<path class="limb-outline" d="M138 276 C136 324 132 370 128 416"/>'
        '<path class="limb-outline" d="M162 276 C164 324 168 370 172 416"/>'
        '<path class="limb-fill" d="M138 276 C136 324 132 370 128 416"/>'
        '<path class="limb-fill" d="M162 276 C164 324 168 370 172 416"/>'
        '<path class="body-fill" d="M121 425 C127 418 139 422 139 432 L139 438 '
        'C132 441 123 440 116 437 C114 432 116 429 121 425Z"/>'
        '<path class="body-fill" d="M179 425 C173 418 161 422 161 432 L161 438 '
        'C168 441 177 440 184 437 C186 432 184 429 179 425Z"/>'
        '<rect class="body-fill" x="139" y="94" width="22" height="29" rx="9"/>'
        '<path class="body-fill" d="M150 117 C132 117 119 125 113 141 '
        'C108 155 113 172 121 189 C127 202 130 225 127 252 '
        'C124 275 119 294 120 306 C122 318 138 319 150 303 '
        'C162 319 178 318 180 306 C181 294 176 275 173 252 '
        'C170 225 173 202 179 189 C187 172 192 155 187 141 '
        'C181 125 168 117 150 117Z"/>'
        '<ellipse class="body-fill head-shape" cx="150" cy="65" rx="25" ry="31"/>'
        '<path class="hair-shape" d="M126 56 C128 35 174 34 175 58 '
        'C167 50 159 46 151 45 C141 44 132 48 126 56Z"/>'
        "</g>"
        "</svg>"
    )


def _card_html(card: Any) -> str:
    level = growth_level(card)
    dots = "".join(
        f'<i class="{"on" if index < level else ""}"></i>' for index in range(5)
    )
    short, _long = AXES[card.key]
    return (
        f'<button class="orbit-card c-{_esc(card.key)}" type="button" '
        f'data-id="{_esc(card.key)}" aria-label="查看{_esc(short)}的本体记录">'
        '<span class="card-face">'
        '<span class="card-top">'
        f'<span class="card-index">{_esc(card.kicker.split("·")[0].strip())}</span>'
        f'<span class="card-kicker">{_esc(short)}</span>'
        f'<span class="card-stage">{_esc(LEVEL_LABELS[level])}</span>'
        "</span>"
        f'<span class="card-title">{_esc(_plain_copy(card))}</span>'
        f'<span class="card-copy">记录覆盖 {level} / 5</span>'
        '<span class="card-bottom">'
        f'<span class="card-steps" aria-hidden="true">{dots}</span>'
        '<span class="card-go">查看 <b>↗</b></span>'
        "</span>"
        "</span>"
        "</button>"
    )


STYLE = r"""
.growth-page{box-sizing:border-box;width:100%;max-width:1240px;margin:0 auto;padding:26px 28px 34px;color:var(--ink);overflow-x:hidden}
.growth-head{display:flex;align-items:flex-end;justify-content:space-between;gap:28px;margin:0 0 20px}
.growth-head .eyebrow{margin-bottom:6px;color:#65704e}
.growth-head h1{font-family:var(--display);font-size:clamp(36px,4vw,52px);line-height:.98;letter-spacing:-.035em;margin:0 0 10px;font-weight:650}
.growth-head p{max-width:650px;margin:0;color:#66705b;font-size:14px;line-height:1.7}
.growth-shell{position:relative;box-sizing:border-box;width:100%;min-width:0;display:grid;grid-template-columns:270px minmax(0,1fr);gap:14px;padding:14px;border:1px solid rgba(44,59,29,.16);border-radius:28px;background:#f1ead9;box-shadow:0 24px 60px rgba(37,46,26,.12);overflow:hidden}
.radar-panel{position:relative;z-index:70;display:flex;flex-direction:column;min-width:0;min-height:648px;padding:24px 20px 20px;border:1px solid rgba(44,59,29,.12);border-radius:20px;background:rgba(255,253,247,.88);box-shadow:0 12px 35px rgba(41,50,29,.07);overflow:hidden}
.radar-head{display:flex;align-items:center;justify-content:space-between;gap:10px}
.radar-head h2{margin:0;font-size:18px;letter-spacing:-.02em}
.overall-pill{display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border-radius:999px;background:#e6eddc;color:#3e5529;font-size:11px;font-weight:750}
.overall-pill i{width:6px;height:6px;border-radius:50%;background:#6f914c}
.radar-summary{margin:12px 0 2px;color:#727a69;font-size:12.5px;line-height:1.55}
.radar-chart{display:block;width:100%;height:auto;margin:4px -4px 0;overflow:visible}
.radar-ring{fill:none;stroke:rgba(48,64,31,.13);stroke-width:1.05}
.radar-ring:nth-child(5){stroke:rgba(48,64,31,.24)}
.radar-axes line{stroke:rgba(48,64,31,.16);stroke-width:1}
.radar-value{fill:rgba(93,128,63,.27);stroke:#587d3c;stroke-width:2.2;stroke-linejoin:round}
.radar-axis{cursor:pointer;outline:none}
.radar-axis text{font-family:inherit;font-size:11.5px;font-weight:650;fill:#59634f;text-anchor:middle;dominant-baseline:middle;transition:fill .2s,font-weight .2s}
.radar-vertex{fill:#fbf8ed;stroke:#5d813f;stroke-width:2.2;transition:r .2s,fill .2s}
.radar-axis:hover text,.radar-axis:focus-visible text,.radar-axis.is-active text{fill:#1f3117;font-weight:800}
.radar-axis:hover .radar-vertex,.radar-axis:focus-visible .radar-vertex,.radar-axis.is-active .radar-vertex{r:6;fill:#e0af4a;stroke:#25371c}
.radar-axis.is-active line{stroke:#25371c;stroke-width:1.6}
.radar-focus{margin-top:auto;padding:14px 14px 13px;border-radius:15px;background:#f1f4ea;border:1px solid rgba(50,72,32,.1)}
.radar-focus .tiny{display:block;margin-bottom:4px;color:#7a8370;font-size:10.5px;letter-spacing:.08em}
.radar-focus strong{display:block;font-size:14px;line-height:1.4}
.radar-focus p{margin:5px 0 0;color:#68725f;font-size:11.5px;line-height:1.55}
.radar-next{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-top:10px;padding:0 3px}
.radar-next span{color:#737c69;font-size:11.5px}
.radar-next button{border:0;padding:0;background:none;color:#263b1c;font-weight:750;font-size:12px;cursor:pointer;box-shadow:none}
.radar-next button:hover{color:#a06d00;transform:none}
.radar-next button.is-copied{color:#55753c}
.orbit-stage{position:relative;z-index:1;min-width:0;height:648px;border-radius:20px;overflow:hidden;isolation:isolate;background:radial-gradient(circle at 50% 42%,#40552f 0,#273a20 39%,#1d2d19 72%,#182515 100%);color:#f9f3e3}
.orbit-stage::before{content:"";position:absolute;inset:0;background:radial-gradient(ellipse at 50% 80%,rgba(231,190,89,.13),transparent 42%);pointer-events:none}
.stage-top{position:absolute;z-index:60;left:22px;right:22px;top:19px;display:flex;align-items:center;justify-content:space-between;gap:12px;pointer-events:none}
.stage-title{display:flex;align-items:center;gap:9px;font-size:11px;letter-spacing:.04em;color:rgba(250,244,226,.68)}
.stage-title i{width:7px;height:7px;border-radius:50%;background:#dfad49;box-shadow:0 0 0 4px rgba(223,173,73,.14)}
.stage-title strong{color:#fbf5e5;font-size:12px}
.stage-controls{display:flex;align-items:center;gap:8px;pointer-events:auto}
.stage-control{display:inline-flex;align-items:center;gap:6px;border:1px solid rgba(249,243,227,.2);border-radius:999px;background:rgba(249,243,227,.08);color:rgba(249,243,227,.82);padding:7px 11px;font-size:10.5px;cursor:pointer;backdrop-filter:blur(8px);box-shadow:none}
.stage-control:hover{background:rgba(249,243,227,.15);color:#fff;transform:none;box-shadow:none}
.stage-control svg{width:12px;height:12px}
.stage-note{position:absolute;z-index:60;left:22px;bottom:18px;display:flex;align-items:center;gap:10px;color:rgba(249,243,227,.48);font-size:10.5px}
.stage-note b{color:rgba(249,243,227,.78);font-weight:600}
.orbit-ring{position:absolute;z-index:2;left:50%;top:55%;width:72%;height:104px;border:1px solid rgba(243,216,151,.18);border-radius:50%;transform:translate(-50%,-50%);pointer-events:none;box-shadow:0 0 0 1px rgba(243,216,151,.035) inset}
.orbit-ring::after{content:"";position:absolute;inset:18px 40px;border:1px dashed rgba(243,216,151,.12);border-radius:50%}
.person-wrap{position:absolute;z-index:20;left:50%;top:38%;width:min(44%,360px);aspect-ratio:1;transform:translate(-50%,-50%);pointer-events:none;transition:left .48s cubic-bezier(.2,.8,.2,1),width .48s cubic-bezier(.2,.8,.2,1)}
.growth-shell.has-focus .person-wrap{left:35%;width:min(37%,304px)}
.person-wrap::before{content:"";position:absolute;inset:8% 15% 6%;border-radius:50%;background:radial-gradient(ellipse,rgba(243,216,151,.13),transparent 68%);filter:blur(6px)}
.brand-mascot{position:relative;display:block;width:100%;height:100%;outline:none;filter:drop-shadow(0 20px 24px rgba(5,13,4,.22))}
.orbit-card{position:absolute;z-index:24;left:50%;top:50%;width:148px;min-height:104px;border:0;padding:0;background:none;color:var(--ink);text-align:left;cursor:pointer;transform-origin:50% 50%;will-change:transform,opacity,filter;outline:none;transition:opacity .28s ease,filter .2s ease,box-shadow .22s ease}
.card-face{position:relative;display:flex;flex-direction:column;width:100%;min-height:104px;padding:10px 10px 9px;border:1px solid rgba(42,56,28,.14);border-radius:13px;background:rgba(255,252,242,.96);box-shadow:0 14px 21px rgba(4,10,3,.23),0 2px 5px rgba(4,10,3,.15);overflow:hidden;transition:border-color .2s,transform .2s,box-shadow .2s}
.card-face::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--card-tone,#8ea663)}
.c-soul,.c-dongcha{--card-tone:#d6a43e}
.c-pinwei,.c-zhanghao{--card-tone:#6c9a76}
.c-shengyi{--card-tone:#6f8d49}
.c-huaxiang{--card-tone:#bf7651}
.card-top{display:flex;align-items:center;gap:5px;min-height:16px}
.card-index{font-variant-numeric:tabular-nums;font-size:7.5px;color:#8c9483;letter-spacing:.06em}
.card-kicker{font-size:9.5px;font-weight:800;color:#334628}
.card-stage{margin-left:auto;padding:2px 5px;border-radius:999px;background:#edf1e6;color:#557040;font-size:7.5px;font-weight:700;white-space:nowrap}
.card-title{display:-webkit-box;margin:6px 0 4px;font-size:11.5px;font-weight:760;line-height:1.36;letter-spacing:-.01em;color:#26351e;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.card-copy{font-size:8.5px;color:#7c8474}
.card-bottom{display:flex;align-items:center;justify-content:space-between;gap:5px;margin-top:auto;padding-top:6px}
.card-steps{display:flex;gap:2px}
.card-steps i{display:block;width:9px;height:3px;border-radius:3px;background:#dfe3d8}
.card-steps i.on{background:var(--card-tone,#7b954d)}
.card-go{font-size:8.5px;font-weight:700;color:#405a31}
.card-go b{font-weight:700}
.orbit-card:hover .card-face,.orbit-card:focus-visible .card-face{border-color:rgba(220,176,74,.75);transform:translateY(-3px);box-shadow:0 24px 34px rgba(4,10,3,.32),0 5px 8px rgba(4,10,3,.16)}
.orbit-card:focus-visible .card-face{outline:2px solid #e0ae48;outline-offset:3px}
.orbit-card.is-behind .card-face{justify-content:center;align-items:center;text-align:center;padding:10px;background:rgba(244,239,222,.9);box-shadow:0 8px 16px rgba(4,10,3,.18)}
.orbit-card.is-behind .card-index,.orbit-card.is-behind .card-stage,.orbit-card.is-behind .card-title,.orbit-card.is-behind .card-copy,.orbit-card.is-behind .card-bottom{display:none}
.orbit-card.is-behind .card-top{justify-content:center}
.orbit-card.is-behind .card-kicker{font-size:13px;font-family:var(--display);color:#35482a}
.orbit-card.is-selected .card-face{border-color:#e2b147;box-shadow:0 28px 42px rgba(3,9,2,.38),0 0 0 4px rgba(225,175,70,.15)}
.orbit-card.is-muted{opacity:.32}
.scene-hint{position:absolute;z-index:60;right:22px;bottom:18px;color:rgba(249,243,227,.45);font-size:10.5px}
.detail-drawer{position:absolute;z-index:90;top:14px;right:14px;bottom:14px;width:min(344px,calc(100% - 28px));display:flex;flex-direction:column;padding:21px 21px 18px;border:1px solid rgba(255,255,255,.5);border-radius:20px;background:rgba(255,252,244,.96);color:#283820;box-shadow:0 28px 60px rgba(8,15,6,.35);backdrop-filter:blur(18px);transform:translateX(calc(100% + 26px));opacity:0;pointer-events:none;transition:transform .42s cubic-bezier(.2,.8,.2,1),opacity .25s}
.growth-shell.has-focus .detail-drawer{transform:none;opacity:1;pointer-events:auto}
.drawer-top{display:flex;align-items:center;justify-content:space-between;gap:12px}
.drawer-kicker{font-size:11px;font-weight:750;color:#6a775d;letter-spacing:.07em}
.drawer-close{display:grid;place-items:center;width:33px;height:33px;border:1px solid rgba(41,58,28,.16);border-radius:50%;padding:0;background:#f4f0e4;color:#41522f;font-size:14px;cursor:pointer;box-shadow:none}
.drawer-close:hover{background:#ebe5d5;transform:none;box-shadow:none}
.detail-drawer h2{margin:15px 0 5px;font-size:26px;line-height:1.15;letter-spacing:-.03em}
.drawer-sub{margin:0;color:#6d7763;font-size:12px;line-height:1.55}
.drawer-level{display:flex;align-items:center;gap:9px;margin:15px 0 14px;padding:10px 12px;border-radius:12px;background:#f0f3e9;color:#526544;font-size:11.5px;font-weight:650}
.drawer-level .dots{display:flex;gap:4px}
.drawer-level .dots i{width:18px;height:4px;border-radius:4px;background:#d5dccc}
.drawer-level .dots i.on{background:#71904d}
.drawer-body{flex:1;min-height:0;overflow:auto;padding-right:4px;font-size:13px;line-height:1.72;color:#4b5742}
.drawer-body h1{font-size:21px;margin:.2em 0}
.drawer-body h2{font-size:18px;margin:.9em 0 .3em}
.drawer-body h3{font-size:16px;margin:.8em 0 .3em}
.drawer-body p{margin:.45em 0}
.drawer-body ul,.drawer-body ol{padding-left:1.35em;margin:.45em 0}
.drawer-rel{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 0}
.drawer-rel .tag{font-size:10px;background:#f2eee3;color:#65705a}
.drawer-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:14px;padding-top:13px;border-top:1px solid rgba(44,60,29,.11)}
.drawer-actions .btn{font-size:12px;padding:8px 12px}
.drawer-actions .btn.ghost{background:transparent}
.copy-toast{position:fixed;z-index:300;left:50%;bottom:26px;max-width:min(520px,calc(100vw - 32px));padding:12px 16px;border-radius:14px;background:#1d2c19;color:#fbf5e4;box-shadow:0 18px 46px rgba(8,14,6,.34);font-size:13px;line-height:1.55;text-align:center;transform:translate(-50%,18px);opacity:0;pointer-events:none;transition:transform .25s ease,opacity .25s ease}
.copy-toast.show{transform:translate(-50%,0);opacity:1}
@media (max-width:1100px){
  .growth-shell{grid-template-columns:1fr}
  .radar-panel{min-height:0;display:grid;grid-template-columns:230px 1fr;grid-template-rows:auto 1fr auto;column-gap:18px;padding:18px}
  .radar-head{grid-column:2;grid-row:1}
  .radar-summary{grid-column:2;grid-row:2;margin-top:10px}
  .radar-chart{grid-column:1;grid-row:1/4;width:220px;margin:-4px 0}
  .radar-focus{grid-column:2;grid-row:3;align-self:end;margin-top:12px}
  .radar-next{grid-column:1/-1}
  .orbit-stage{height:590px}
}
@media (max-width:760px){
  .growth-page{padding:18px 14px 28px}
  .growth-head{align-items:flex-start;flex-direction:column;gap:14px}
  .growth-head h1{font-size:38px}
  .growth-shell{padding:10px;border-radius:22px}
  .radar-panel{display:block;padding:18px 15px}
  .radar-chart{width:min(100%,280px);margin:2px auto -2px}
  .radar-focus{margin-top:10px}
  .orbit-stage{height:auto;min-height:0;padding:58px 0 20px;overflow:visible}
  .person-wrap{position:relative;left:auto;top:auto;width:232px;margin:0 auto 8px;transform:none}
  .growth-shell.has-focus .person-wrap{left:auto;width:232px}
  .orbit-ring,.scene-hint,.stage-note{display:none}
  .card-orbit{display:flex;gap:11px;overflow-x:auto;padding:6px 16px 16px;scroll-snap-type:x mandatory}
  .orbit-card{position:relative;left:auto!important;top:auto!important;z-index:auto!important;flex:0 0 168px;width:168px;min-height:118px;transform:none!important;opacity:1!important;filter:none!important;scroll-snap-align:center}
  .orbit-card.is-behind .card-index,.orbit-card.is-behind .card-stage,.orbit-card.is-behind .card-title,.orbit-card.is-behind .card-copy,.orbit-card.is-behind .card-bottom{display:flex}
  .orbit-card.is-behind .card-title{display:-webkit-box}
  .orbit-card.is-behind .card-face{display:flex;align-items:stretch;justify-content:flex-start;text-align:left;padding:10px 10px 9px;background:rgba(255,252,242,.97)}
  .orbit-card.is-behind .card-top{justify-content:flex-start}
  .orbit-card.is-behind .card-kicker{font-family:inherit;font-size:9.5px}
  .detail-drawer{position:fixed;inset:auto 10px 10px;width:auto;max-height:76vh;z-index:200;transform:translateY(calc(100% + 20px))}
  .growth-shell.has-focus .detail-drawer{transform:none}
}
@media (prefers-reduced-motion:reduce){
  .orbit-card,.detail-drawer{transition:none}
}
"""


SCRIPT = r"""
(function(){
  const CARDS = __CARDS__;
  const TAU = Math.PI * 2;
  const STEP = TAU / 6;
  const scene = document.getElementById("orbit-stage");
  const shell = document.querySelector(".growth-shell");
  const cards = Array.from(document.querySelectorAll(".orbit-card"));
  const radarAxes = Array.from(document.querySelectorAll(".radar-axis"));
  const pauseButton = document.getElementById("orbit-toggle");
  const drawer = document.getElementById("detail-drawer");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let rotation = 0;
  let speed = reduceMotion ? 0 : 0.018;
  let hoverIndex = -1;
  let selectedIndex = -1;
  let focusTarget = null;
  let userPaused = reduceMotion;
  let dragging = false;
  let dragStartX = 0;
  let dragStartRotation = 0;
  let dragMoved = 0;
  let lastTime = performance.now();

  function shortest(value){
    return Math.atan2(Math.sin(value), Math.cos(value));
  }

  function isCompact(){
    return window.matchMedia("(max-width: 760px)").matches;
  }

  function setPauseLabel(){
    if (!pauseButton) return;
    const label = pauseButton.querySelector("span");
    const icon = pauseButton.querySelector("svg");
    if (label) label.textContent = userPaused ? "继续旋转" : "暂停";
    pauseButton.setAttribute("aria-pressed", userPaused ? "true" : "false");
    if (icon) icon.innerHTML = userPaused
      ? '<path d="M8 5v14l11-7z"></path>'
      : '<path d="M8 5v14M16 5v14"></path>';
  }

  function setRadarActive(id){
    radarAxes.forEach(function(axis){
      axis.classList.toggle("is-active", axis.getAttribute("data-id") === id);
    });
  }

  function renderDrawer(id){
    const card = CARDS[id];
    if (!card) return;
    document.getElementById("drawer-kicker").textContent = card.kicker;
    document.getElementById("drawer-title").textContent = card.title;
    document.getElementById("drawer-sub").textContent = card.sub;
    document.getElementById("drawer-copy").textContent = card.copy;
    const dots = document.getElementById("drawer-dots");
    dots.innerHTML = "";
    for (let i = 0; i < 5; i++) {
      const dot = document.createElement("i");
      if (i < card.level) dot.className = "on";
      dots.appendChild(dot);
    }
    document.getElementById("drawer-body").innerHTML = card.html || "<p>这块记录还在慢慢长出来。</p>";
    const relations = document.getElementById("drawer-rel");
    relations.innerHTML = "";
    (card.rel || []).forEach(function(text){
      if (!text) return;
      const tag = document.createElement("span");
      tag.className = "tag";
      tag.textContent = text;
      relations.appendChild(tag);
    });
    const link = document.getElementById("drawer-open");
    if (card.link) {
      link.href = card.link;
      link.textContent = (card.linkLabel || "打开完整记录") + " →";
      link.hidden = false;
    } else {
      link.hidden = true;
    }
    document.getElementById("drawer-body").scrollTop = 0;
  }

  function selectCard(index){
    if (!cards[index]) return;
    selectedIndex = index;
    const id = cards[index].getAttribute("data-id");
    const angle = rotation + index * STEP;
    focusTarget = rotation + shortest(Math.PI / 2 - angle);
    cards.forEach(function(card, current){
      card.classList.toggle("is-selected", current === index);
      card.classList.toggle("is-muted", current !== index);
      card.setAttribute("aria-pressed", current === index ? "true" : "false");
    });
    setRadarActive(id);
    renderDrawer(id);
    shell.classList.add("has-focus");
    drawer.setAttribute("aria-hidden", "false");
    requestAnimationFrame(function(){ document.getElementById("drawer-close").focus({preventScroll:true}); });
  }

  function closeCard(restoreFocus){
    const previous = selectedIndex;
    selectedIndex = -1;
    focusTarget = null;
    cards.forEach(function(card){
      card.classList.remove("is-selected", "is-muted");
      card.removeAttribute("aria-pressed");
    });
    setRadarActive("");
    shell.classList.remove("has-focus");
    drawer.setAttribute("aria-hidden", "true");
    if (restoreFocus && previous >= 0) cards[previous].focus({preventScroll:true});
  }

  cards.forEach(function(card, index){
    card.addEventListener("mouseenter", function(){ hoverIndex = index; });
    card.addEventListener("mouseleave", function(){ if (hoverIndex === index) hoverIndex = -1; });
    card.addEventListener("focus", function(){ hoverIndex = index; });
    card.addEventListener("blur", function(){ if (hoverIndex === index) hoverIndex = -1; });
    card.addEventListener("click", function(event){
      if (dragMoved > 6) {
        event.preventDefault();
        dragMoved = 0;
        return;
      }
      selectCard(index);
    });
  });

  radarAxes.forEach(function(axis){
    const id = axis.getAttribute("data-id");
    const index = cards.findIndex(function(card){ return card.getAttribute("data-id") === id; });
    axis.addEventListener("click", function(){ if (index >= 0) selectCard(index); });
    axis.addEventListener("keydown", function(event){
      if ((event.key === "Enter" || event.key === " ") && index >= 0) {
        event.preventDefault();
        selectCard(index);
      }
    });
  });

  document.getElementById("drawer-close").addEventListener("click", function(){ closeCard(true); });
  document.getElementById("drawer-done").addEventListener("click", function(){ closeCard(true); });
  document.addEventListener("keydown", function(event){
    if (event.key === "Escape" && selectedIndex >= 0) closeCard(true);
  });

  if (pauseButton) {
    pauseButton.addEventListener("click", function(){
      userPaused = !userPaused;
      setPauseLabel();
    });
  }
  const copyToast = document.getElementById("copy-toast");
  let toastTimer = 0;
  function showToast(message){
    if (!copyToast) return;
    copyToast.textContent = message;
    copyToast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function(){ copyToast.classList.remove("show"); }, 3600);
  }
  function fallbackCopy(text){
    const field = document.createElement("textarea");
    field.value = text;
    field.setAttribute("readonly", "");
    field.style.position = "fixed";
    field.style.left = "-9999px";
    document.body.appendChild(field);
    field.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (_) {}
    field.remove();
    return ok;
  }
  function copyPrompt(button){
    const text = button.getAttribute("data-copy-prompt") || "";
    if (!text) return;
    const original = button.getAttribute("data-label") || button.textContent;
    const done = function(){
      button.textContent = "已复制 · 去 Agent 发送 ✓";
      button.classList.add("is-copied");
      showToast("指令已复制。到你的 Agent 对话里粘贴发送，它就会用采访 skill 带你补齐。");
      setTimeout(function(){
        button.textContent = original;
        button.classList.remove("is-copied");
      }, 3600);
    };
    const failed = function(){
      if (fallbackCopy(text)) {
        done();
      } else {
        showToast("浏览器没有允许自动复制，请再点一次或检查剪贴板权限。");
        button.textContent = "复制失败，再试一次";
      }
    };
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(done, failed);
    } else {
      failed();
    }
  }
  document.querySelectorAll("[data-copy-prompt]").forEach(function(button){
    button.addEventListener("click", function(){ copyPrompt(button); });
  });
  setPauseLabel();

  scene.addEventListener("pointerdown", function(event){
    if (event.target.closest("button,a")) return;
    if (isCompact()) return;
    dragging = true;
    dragMoved = 0;
    dragStartX = event.clientX;
    dragStartRotation = rotation;
    if (selectedIndex >= 0) closeCard(false);
    scene.setPointerCapture(event.pointerId);
  });
  scene.addEventListener("pointermove", function(event){
    if (!dragging) return;
    const dx = event.clientX - dragStartX;
    dragMoved = Math.max(dragMoved, Math.abs(dx));
    rotation = dragStartRotation - dx * 0.0052;
    speed = 0;
  });
  function endDrag(event){
    if (!dragging) return;
    dragging = false;
    try { scene.releasePointerCapture(event.pointerId); } catch (_) {}
    setTimeout(function(){ dragMoved = 0; }, 30);
  }
  scene.addEventListener("pointerup", endDrag);
  scene.addEventListener("pointercancel", endDrag);

  function clearInlineGeometry(){
    cards.forEach(function(card){
      card.style.left = "";
      card.style.top = "";
      card.style.transform = "";
      card.style.opacity = "";
      card.style.filter = "";
      card.style.zIndex = "";
      card.classList.remove("is-behind");
    });
  }

  function frame(now){
    const dt = Math.min(0.05, (now - lastTime) / 1000 || 0);
    lastTime = now;
    if (isCompact()) {
      clearInlineGeometry();
      requestAnimationFrame(frame);
      return;
    }

    if (!dragging) {
      if (selectedIndex >= 0 && focusTarget !== null) {
        const delta = shortest(focusTarget - rotation);
        rotation += delta * Math.min(1, dt * 8.5);
        if (Math.abs(delta) < 0.002) {
          rotation = focusTarget;
          focusTarget = null;
        }
      } else {
        const wantedSpeed = (userPaused || hoverIndex >= 0 || reduceMotion) ? 0 : 0.018;
        speed += (wantedSpeed - speed) * Math.min(1, dt * 3.2);
        rotation += speed * dt;
      }
    }

    const width = scene.clientWidth;
    const height = scene.clientHeight;
    const focused = selectedIndex >= 0;
    const rx = focused
      ? Math.max(174, Math.min(238, width * 0.275))
      : Math.max(250, Math.min(350, width * 0.38));
    const ry = Math.max(64, Math.min(96, height * 0.145));
    const centerX = focused ? width * 0.36 : width / 2;
    const centerY = height * 0.555;

    cards.forEach(function(card, index){
      const angle = rotation + index * STEP;
      const side = Math.cos(angle);
      const depth = Math.sin(angle);
      const normalized = (depth + 1) / 2;
      const x = centerX + side * rx;
      const bob = reduceMotion ? 0 : Math.sin(now * .00075 + index * 1.15) * (1.2 + normalized * 1.4);
      const y = centerY + depth * ry + bob;
      let scale = 0.76 + normalized * 0.24;
      if (selectedIndex === index) scale *= 1.075;
      const opacity = selectedIndex >= 0 && selectedIndex !== index
        ? Math.max(0.18, normalized * 0.34)
        : 0.64 + normalized * 0.36;
      const blur = depth < -0.2 ? Math.min(1.25, (-depth - 0.2) * 1.45) : 0;
      const saturate = 0.72 + normalized * 0.28;

      card.style.left = x.toFixed(2) + "px";
      card.style.top = y.toFixed(2) + "px";
      card.style.transform = "translate(-50%,-50%) scale(" + scale.toFixed(4) + ")";
      card.style.opacity = opacity.toFixed(3);
      card.style.filter = blur ? "blur(" + blur.toFixed(2) + "px) saturate(" + saturate.toFixed(2) + ")" : "none";
      card.style.zIndex = depth > -0.04
        ? String(24 + Math.round(normalized * 20))
        : String(8 + Math.round(normalized * 8));
      card.classList.toggle("is-behind", depth < -0.08);
    });
    requestAnimationFrame(frame);
  }

  requestAnimationFrame(frame);

  async function initLineHuman(){
    const canvas = document.getElementById("line-human");
    const wrap = canvas && canvas.closest(".person-wrap");
    if (!canvas || !wrap) return;
    try {
      const THREE = await import("/assets/mmb-three/three.module.min.js");
      const ratio = Math.max(0, Math.min(1, Number(canvas.getAttribute("data-growth-ratio")) || 0));
      const renderer = new THREE.WebGLRenderer({
        canvas: canvas,
        alpha: true,
        antialias: true,
        powerPreference: "low-power"
      });
      renderer.setClearColor(0x000000, 0);
      renderer.toneMapping = THREE.NoToneMapping;

      const scene3 = new THREE.Scene();
      const camera3 = new THREE.OrthographicCamera(-1.6, 1.6, 2.25, -2.25, 0.1, 20);
      camera3.position.z = 6;
      const figure = new THREE.Group();
      scene3.add(figure);

      const restColor = new THREE.Color("#f2f0e3");
      const lowerColor = new THREE.Color("#79a86f");
      const upperColor = new THREE.Color("#e2c47a");
      const mirror = function(points){
        return points.map(function(point){ return [-point[0], point[1]]; });
      };
      const leftSilhouette = [
        [-.10, 1.41], [-.30, 1.33], [-.52, 1.17], [-.66, .82],
        [-.72, .38], [-.70, .02], [-.65, -.11], [-.59, -.07],
        [-.60, .20], [-.54, .67], [-.40, .92], [-.38, .62],
        [-.29, .21], [-.33, -.17], [-.29, -.76], [-.23, -1.24],
        [-.27, -1.69], [-.23, -1.96], [-.37, -2.04], [-.36, -2.11],
        [-.18, -2.09], [-.12, -1.93], [-.10, -1.56], [-.075, -1.22],
        [-.06, -.65], [0, -.28]
      ];
      const contours = [
        {points: leftSilhouette, closed: false, steps: 156},
        {points: mirror(leftSilhouette), closed: false, steps: 156},
        {points: [[-.09, 1.49], [-.095, 1.415]], closed: false, steps: 10},
        {points: [[.09, 1.49], [.095, 1.415]], closed: false, steps: 10}
      ];
      const headPoints = [];
      for (let i = 0; i < 52; i++) {
        const angle = i / 52 * Math.PI * 2;
        headPoints.push([Math.cos(angle) * .235, 1.70 + Math.sin(angle) * .29]);
      }
      contours.push({points: headPoints, closed: true, steps: 104});

      // 很暗的身体面只负责前后遮挡，让后排卡片真正藏到人后面。
      const silhouetteShape = new THREE.Shape(
        leftSilhouette.concat(mirror(leftSilhouette).slice(0, -1).reverse()).map(function(point){
          return new THREE.Vector2(point[0], point[1]);
        })
      );
      const headShape = new THREE.Shape();
      headShape.absellipse(0, 1.70, .235, .29, 0, Math.PI * 2, false, 0);
      const veilMaterial = new THREE.ShaderMaterial({
        transparent: true,
        depthTest: false,
        depthWrite: false,
        side: THREE.DoubleSide,
        uniforms: {
          topColor: { value: new THREE.Vector3(0.235, 0.330, 0.205) },
          middleColor: { value: new THREE.Vector3(0.175, 0.265, 0.160) },
          bottomColor: { value: new THREE.Vector3(0.115, 0.180, 0.105) }
        },
        vertexShader: [
          "varying float vHeight;",
          "void main(){",
          "  vHeight = position.y;",
          "  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);",
          "}"
        ].join("\n"),
        fragmentShader: [
          "varying float vHeight;",
          "uniform vec3 topColor;",
          "uniform vec3 middleColor;",
          "uniform vec3 bottomColor;",
          "void main(){",
          "  float h = clamp((vHeight + 2.12) / 4.15, 0.0, 1.0);",
          "  vec3 color = h < 0.58",
          "    ? mix(bottomColor, middleColor, smoothstep(0.0, 0.58, h))",
          "    : mix(middleColor, topColor, smoothstep(0.58, 1.0, h));",
          "  gl_FragColor = vec4(color, 0.985);",
          "}"
        ].join("\n")
      });
      figure.add(new THREE.Mesh(new THREE.ShapeGeometry(silhouetteShape), veilMaterial));
      figure.add(new THREE.Mesh(new THREE.ShapeGeometry(headShape), veilMaterial));

      function colorAt(y){
        const level = Math.max(0, Math.min(1, (y + 2.14) / 4.18));
        const amount = ratio > 0 ? Math.min(1, level / ratio) : 0;
        return lowerColor.clone().lerp(upperColor, amount);
      }

      function curvePoints(contour, z){
        const vectors = contour.points.map(function(point){
          return new THREE.Vector3(point[0], point[1], z);
        });
        const curve = new THREE.CatmullRomCurve3(vectors, contour.closed, "centripetal");
        return curve.getPoints(contour.steps);
      }

      function addBaseContour(contour, z, opacity){
        const points = curvePoints(contour, z);
        const positions = [];
        points.forEach(function(point){ positions.push(point.x, point.y, point.z); });
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
        figure.add(new THREE.Line(geometry, new THREE.LineBasicMaterial({
          color: restColor,
          transparent: true,
          opacity: opacity,
          depthTest: false,
          depthWrite: false,
          blending: THREE.AdditiveBlending
        })));
      }

      function addGrowthContour(contour, z, opacity){
        if (ratio <= 0) return;
        const points = curvePoints(contour, z).filter(function(point){
          return (point.y + 2.14) / 4.18 <= ratio + .012;
        });
        if (points.length < 2) return;
        const positions = [];
        const colors = [];
        points.forEach(function(point){
          positions.push(point.x, point.y, point.z);
          const color = colorAt(point.y);
          colors.push(color.r, color.g, color.b);
        });
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
        geometry.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
        const material = new THREE.LineBasicMaterial({
          vertexColors: true,
          transparent: true,
          opacity: opacity,
          depthTest: false,
          depthWrite: false,
          blending: THREE.AdditiveBlending
        });
        figure.add(new THREE.Line(geometry, material));
      }

      contours.forEach(function(contour){
        addBaseContour(contour, -.070, .055);
        addBaseContour(contour, .055, .055);
        addBaseContour(contour, 0, .29);
        addGrowthContour(contour, -.070, .075);
        addGrowthContour(contour, .055, .075);
        addGrowthContour(contour, 0, .53);
      });

      let targetTurn = 0;
      let currentTurn = 0;
      function resize(){
        const rect = wrap.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(rect.width, rect.height, false);
        const visibleHeight = 4.55;
        const visibleWidth = visibleHeight * rect.width / rect.height;
        camera3.left = -visibleWidth / 2;
        camera3.right = visibleWidth / 2;
        camera3.top = visibleHeight / 2;
        camera3.bottom = -visibleHeight / 2;
        camera3.updateProjectionMatrix();
      }
      resize();
      if ("ResizeObserver" in window) new ResizeObserver(resize).observe(wrap);

      scene.addEventListener("pointermove", function(event){
        const rect = scene.getBoundingClientRect();
        targetTurn = ((event.clientX - rect.left) / Math.max(1, rect.width) - .5) * .35;
      });
      scene.addEventListener("pointerleave", function(){ targetTurn = 0; });

      if (reduceMotion) {
        figure.rotation.y = .08;
        renderer.render(scene3, camera3);
        return;
      }
      const started = performance.now();
      function drawHuman(now){
        const elapsed = (now - started) / 1000;
        currentTurn += (targetTurn - currentTurn) * .045;
        figure.rotation.y = currentTurn + Math.sin(elapsed * .24) * .11;
        figure.rotation.z = Math.sin(elapsed * .19) * .012;
        figure.position.y = Math.sin(elapsed * .31) * .015;
        renderer.render(scene3, camera3);
        requestAnimationFrame(drawHuman);
      }
      requestAnimationFrame(drawHuman);
    } catch (error) {
      console.error("MMB line human failed to render", error);
      canvas.classList.add("is-failed");
    }
  }
  initLineHuman();

  async function initBrandMascot(){
    const canvas = document.getElementById("brand-mascot");
    const wrap = canvas && canvas.closest(".person-wrap");
    if (!canvas || !wrap) return;
    try {
      const THREE = await import("/assets/mmb-three/three.module.min.js");
      const renderer = new THREE.WebGLRenderer({canvas,alpha:true,antialias:true,powerPreference:"low-power"});
      renderer.setClearColor(0x000000,0);
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.12;
      const scene3 = new THREE.Scene();
      const camera3 = new THREE.PerspectiveCamera(28,1,.1,30);
      camera3.position.set(0,0,4.7);
      camera3.lookAt(0,-.14,0);
      scene3.add(new THREE.HemisphereLight(0xfff2cf,0x172315,2.3));
      const key = new THREE.DirectionalLight(0xfff6df,2.1);
      key.position.set(-3,4,5);
      scene3.add(key);
      const fill = new THREE.PointLight(0xe6b54d,1.3,9);
      fill.position.set(2.5,1.2,3.5);
      scene3.add(fill);
      const mascot = new THREE.Group();
      mascot.scale.setScalar(1.05);
      scene3.add(mascot);

      const material = function(color,roughness,metalness){
        return new THREE.MeshStandardMaterial({
          color:new THREE.Color(color),
          roughness:roughness === undefined ? .68 : roughness,
          metalness:metalness === undefined ? .05 : metalness
        });
      };
      const oliveDark = material("#34491f",.72,.06);
      const olive = material("#607228",.66,.08);
      const oliveLight = material("#7c8938",.62,.08);
      const cream = material("#f5ead0",.78,.02);
      const paper = material("#fff8e8",.74,.02);
      const gold = material("#e7b340",.46,.28);
      const red = material("#dc4e31",.48,.12);
      const screenGreen = material("#203722",.52,.12);
      const textureLoader = new THREE.TextureLoader();

      function roundedRect(width,height,radius){
        const shape = new THREE.Shape();
        const x=-width/2, y=-height/2;
        shape.moveTo(x+radius,y);
        shape.lineTo(x+width-radius,y);
        shape.quadraticCurveTo(x+width,y,x+width,y+radius);
        shape.lineTo(x+width,y+height-radius);
        shape.quadraticCurveTo(x+width,y+height,x+width-radius,y+height);
        shape.lineTo(x+radius,y+height);
        shape.quadraticCurveTo(x,y+height,x,y+height-radius);
        shape.lineTo(x,y+radius);
        shape.quadraticCurveTo(x,y,x+radius,y);
        return shape;
      }
      function roundedSolid(width,height,radius,depth,mat){
        const geometry = new THREE.ExtrudeGeometry(roundedRect(width,height,radius),{
          depth:depth,
          bevelEnabled:true,
          bevelSegments:3,
          bevelSize:.045,
          bevelThickness:.04,
          curveSegments:14
        });
        geometry.translate(0,0,-depth/2);
        return new THREE.Mesh(geometry,mat);
      }

      const head = new THREE.Group();
      head.position.set(-.07,.31,.18);
      head.rotation.z=-.075;
      const shell = roundedSolid(1.18,.76,.25,.28,oliveDark);
      head.add(shell);
      const face = roundedSolid(1.03,.60,.21,.12,cream);
      face.position.z=.22;
      head.add(face);
      const screen = roundedSolid(.76,.39,.14,.07,screenGreen);
      screen.position.set(-.015,.005,.33);
      head.add(screen);
      const lamp = new THREE.Mesh(new THREE.SphereGeometry(.052,18,14),red);
      lamp.position.set(.45,.205,.37);
      head.add(lamp);

      const waveBars = [];
      const barHeights = [.12,.22,.31,.39,.29,.20,.13];
      for (let i=0;i<barHeights.length;i++){
        const bar = new THREE.Mesh(new THREE.BoxGeometry(.042,barHeights[i],.03),gold);
        bar.position.set(-.24+i*.08,.005,.405);
        bar.userData.base = barHeights[i];
        waveBars.push(bar);
        head.add(bar);
      }
      const earMaterial = new THREE.MeshBasicMaterial({transparent:true,alphaTest:.015,depthWrite:false,toneMapped:false,side:THREE.DoubleSide});
      textureLoader.load("__EARCUP_DATA__",function(texture){
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.magFilter = THREE.LinearFilter;
        earMaterial.map = texture;
        earMaterial.needsUpdate = true;
      });
      const earCup = new THREE.Mesh(
        new THREE.PlaneGeometry(.44,.54),
        earMaterial
      );
      earCup.position.set(-.59,-.045,.31);
      head.add(earCup);
      const boomCurve = new THREE.CatmullRomCurve3([
        new THREE.Vector3(-.66,-.08,.31),
        new THREE.Vector3(-.47,-.35,.38),
        new THREE.Vector3(-.10,-.43,.40),
        new THREE.Vector3(.25,-.29,.40)
      ]);
      const boom = new THREE.Mesh(new THREE.TubeGeometry(boomCurve,34,.028,8,false),oliveDark);
      head.add(boom);
      const mic = new THREE.Mesh(new THREE.SphereGeometry(.068,18,14),gold);
      mic.position.set(.265,-.275,.41);
      head.add(mic);
      mascot.add(head);

      const neck = roundedSolid(.25,.38,.10,.23,olive);
      neck.position.set(-.12,-.27,.04);
      neck.rotation.z=.04;
      mascot.add(neck);
      const torso = roundedSolid(.92,.64,.25,.22,cream);
      torso.position.set(-.14,-.70,-.01);
      torso.rotation.z=.11;
      mascot.add(torso);
      const strap = new THREE.Mesh(new THREE.BoxGeometry(.115,.73,.05),gold);
      strap.position.set(-.18,-.70,.15);
      strap.rotation.z=-.56;
      mascot.add(strap);

      const laptop = new THREE.Group();
      laptop.position.set(.06,-.42,.47);
      const lidShape = new THREE.Shape();
      lidShape.moveTo(-.72,-.35);
      lidShape.lineTo(.67,-.35);
      lidShape.lineTo(.48,.25);
      lidShape.lineTo(-.43,.25);
      lidShape.lineTo(-.72,-.35);
      const lidGeometry = new THREE.ExtrudeGeometry(lidShape,{
        depth:.13,bevelEnabled:true,bevelSegments:2,bevelSize:.025,bevelThickness:.025
      });
      lidGeometry.translate(0,0,-.065);
      const lid = new THREE.Mesh(lidGeometry,screenGreen);
      lid.position.z=.03;
      laptop.add(lid);
      const base = roundedSolid(1.46,.095,.04,.40,paper);
      base.rotation.x=Math.PI/2;
      base.position.set(0,-.395,.08);
      laptop.add(base);
      const miningMaterial = new THREE.MeshBasicMaterial({transparent:true,alphaTest:.02,depthWrite:false,toneMapped:false,side:THREE.DoubleSide});
      textureLoader.load("__MINING_DATA__",function(texture){
        texture.colorSpace = THREE.SRGBColorSpace;
        texture.magFilter = THREE.LinearFilter;
        miningMaterial.map = texture;
        miningMaterial.needsUpdate = true;
      });
      const miningIcon = new THREE.Mesh(
        new THREE.PlaneGeometry(.79,.70),
        miningMaterial
      );
      miningIcon.position.set(-.025,-.015,.17);
      laptop.add(miningIcon);
      mascot.add(laptop);

      let targetTurn=0,currentTurn=0;
      function resize(){
        const rect=wrap.getBoundingClientRect();
        if(!rect.width||!rect.height)return;
        renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));
        renderer.setSize(rect.width,rect.height,false);
        camera3.aspect=rect.width/rect.height;
        camera3.updateProjectionMatrix();
      }
      resize();
      if("ResizeObserver" in window)new ResizeObserver(resize).observe(wrap);
      scene.addEventListener("pointermove",function(event){
        const rect=scene.getBoundingClientRect();
        targetTurn=((event.clientX-rect.left)/Math.max(1,rect.width)-.5)*.48;
      });
      scene.addEventListener("pointerleave",function(){targetTurn=0;});

      if(reduceMotion){
        mascot.rotation.y=.07;
        renderer.render(scene3,camera3);
        return;
      }
      const started=performance.now();
      function animateMascot(now){
        const t=(now-started)/1000;
        currentTurn+=(targetTurn-currentTurn)*.045;
        mascot.rotation.y=currentTurn+Math.sin(t*.55)*.10;
        mascot.rotation.x=Math.sin(t*.41)*.028;
        mascot.rotation.z=Math.sin(t*.42)*.016;
        mascot.position.y=.02+Math.sin(t*1.35)*.035;
        head.rotation.z=-.075+Math.sin(t*.9)*.012;
        waveBars.forEach(function(bar,i){
          const pulse=.58+.58*Math.abs(Math.sin(t*3.6+i*.72));
          bar.scale.y=pulse;
        });
        renderer.render(scene3,camera3);
        requestAnimationFrame(animateMascot);
      }
      requestAnimationFrame(animateMascot);
    } catch(error) {
      console.error("MMB brand mascot failed to render",error);
      canvas.classList.add("is-failed");
    }
  }

  async function initBuddyGLB(){
    const canvas = document.getElementById("brand-mascot");
    const wrap = canvas && canvas.closest(".person-wrap");
    if (!canvas || !wrap) return;
    try {
      const [THREE, loaderModule] = await Promise.all([
        import("/assets/mmb-three/three.module.min.js"),
        import("/assets/mmb-three/GLTFLoader.js")
      ]);
      const renderer = new THREE.WebGLRenderer({
        canvas,
        alpha: true,
        antialias: true,
        powerPreference: "low-power"
      });
      renderer.setClearColor(0x000000, 0);
      renderer.outputColorSpace = THREE.SRGBColorSpace;
      renderer.toneMapping = THREE.NoToneMapping;

      const scene3 = new THREE.Scene();
      const camera3 = new THREE.PerspectiveCamera(28, 1, .1, 40);
      camera3.position.set(0, .08, 6.6);
      camera3.lookAt(0, -.02, 0);
      scene3.add(new THREE.AmbientLight(0xfff7e6, 1.85));
      const key = new THREE.DirectionalLight(0xfff5dc, 1.7);
      key.position.set(-4, 6, 5);
      scene3.add(key);
      const fill = new THREE.DirectionalLight(0xf5dfae, .65);
      fill.position.set(4, 1.5, 4);
      scene3.add(fill);

      const mascot = new THREE.Group();
      mascot.position.y = .06;
      scene3.add(mascot);
      const loader = new loaderModule.GLTFLoader();
      const gltf = await loader.loadAsync("/assets/mmb-three/Buddy-Matte.glb");
      const model = gltf.scene;
      model.updateMatrixWorld(true);
      const bounds = new THREE.Box3().setFromObject(model);
      const center = bounds.getCenter(new THREE.Vector3());
      const size = bounds.getSize(new THREE.Vector3());
      const fit = 2.72 / Math.max(size.x, size.y, size.z || 1);
      const content = new THREE.Group();
      content.scale.setScalar(fit);
      content.position.set(-center.x * fit, -center.y * fit, -center.z * fit);
      content.add(model);
      mascot.add(content);

      let mixer = null;
      if (gltf.animations && gltf.animations.length) {
        mixer = new THREE.AnimationMixer(model);
        const voiceClip = gltf.animations.find(function(clip){
          return /voice|pulse|声波/i.test(clip.name || "");
        }) || gltf.animations[0];
        mixer.clipAction(voiceClip).play();
      }

      let targetTurn = 0;
      let currentTurn = 0;
      function resize(){
        const rect = wrap.getBoundingClientRect();
        if (!rect.width || !rect.height) return;
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(rect.width, rect.height, false);
        camera3.aspect = rect.width / rect.height;
        camera3.updateProjectionMatrix();
      }
      resize();
      if ("ResizeObserver" in window) new ResizeObserver(resize).observe(wrap);
      scene.addEventListener("pointermove", function(event){
        const rect = scene.getBoundingClientRect();
        targetTurn = ((event.clientX - rect.left) / Math.max(1, rect.width) - .5) * .36;
      });
      scene.addEventListener("pointerleave", function(){ targetTurn = 0; });

      if (reduceMotion) {
        mascot.rotation.y = .05 + rotation * .24;
        if (mixer) mixer.setTime(.65);
        renderer.render(scene3, camera3);
        return;
      }
      const started = performance.now();
      let previous = started;
      function animateBuddy(now){
        const dt = Math.min(.05, (now - previous) / 1000);
        previous = now;
        const elapsed = (now - started) / 1000;
        if (mixer) mixer.update(dt);
        currentTurn += (targetTurn - currentTurn) * .045;
        mascot.rotation.y = currentTurn + rotation * .24 + Math.sin(elapsed * .48) * .055;
        mascot.rotation.x = Math.sin(elapsed * .37) * .020 + Math.sin(rotation) * .035;
        mascot.rotation.z = Math.sin(elapsed * .41) * .009;
        mascot.position.y = .06 + Math.sin(elapsed * 1.25) * .035;
        renderer.render(scene3, camera3);
        requestAnimationFrame(animateBuddy);
      }
      requestAnimationFrame(animateBuddy);
    } catch (error) {
      console.error("MMB Buddy GLB failed to render", error);
      canvas.classList.add("is-failed");
    }
  }
  initBuddyGLB();

  const initialCard = location.hash.indexOf("#card-") === 0 ? location.hash.slice(6) : "";
  if (initialCard) {
    const initialIndex = cards.findIndex(function(card){ return card.getAttribute("data-id") === initialCard; });
    if (initialIndex >= 0) setTimeout(function(){ selectCard(initialIndex); }, 320);
  }
})();
"""


def render(home: Path) -> str:
    """渲染本体记录概况首页。"""
    from . import benti

    insights = benti._insight_items(home)
    cards = [benti._build_card(home, spec, insights) for spec in benti.CARDS]
    brain_count = benti.brain_accumulation(home)
    growth = benti.growth_of(cards, brain_count)

    levels = [growth_level(card) for card in cards]
    highest = max(levels)
    lowest = min(levels)
    strongest = cards[levels.index(highest)] if highest > 0 else None
    weakest = cards[levels.index(lowest)]
    overall = STAGE_COPY[growth.stage]

    card_data: dict[str, dict[str, Any]] = {}
    for card in cards:
        level = growth_level(card)
        card_data[card.key] = {
            "kicker": f"{AXES[card.key][0]} · 本体记录",
            "title": _plain_copy(card, 120) if not card.has_content else card.title,
            "sub": card.sub,
            "copy": f"{AXES[card.key][1]} · {LEVEL_LABELS[level]}",
            "level": level,
            "html": card.detail_html,
            "rel": list(card.rel_tags),
            "link": card.link,
            "linkLabel": "打开我的洞察" if card.key == "dongcha" else "打开完整记录",
        }
    data_json = json.dumps(card_data, ensure_ascii=False).replace("</", "<\\/")

    cards_html = "".join(_card_html(card) for card in cards)
    radar_svg = _radar_svg(cards)
    person_canvas = (
        '<canvas class="brand-mascot" id="brand-mascot" role="img" '
        'aria-label="MMB 品牌伙伴三维动画"></canvas>'
    )

    if strongest is not None:
        strongest_short, strongest_long = AXES[strongest.key]
        radar_focus = (
            '<div class="radar-focus" id="radar-focus">'
            '<span class="tiny">现在最清晰</span>'
            f"<strong>{_esc(strongest_short)} · {_esc(LEVEL_LABELS[growth_level(strongest)])}</strong>"
            f"<p>{_esc(strongest_long)}已经有稳定的记录，点开可以看它如何影响其他五块。</p>"
            "</div>"
        )
    else:
        radar_focus = (
            '<div class="radar-focus" id="radar-focus">'
            '<span class="tiny">从第一块开始</span>'
            "<strong>本地还没有记录</strong>"
            "<p>先写下你是什么样的人，其他几块就会从这里慢慢连起来。</p>"
            "</div>"
        )
    weakest_short, _long = AXES[weakest.key]
    weakest_level = growth_level(weakest)
    copy_label = f"复制{'深化' if weakest_level >= 5 else '补'}{weakest_short}指令"
    live_prompt = interview_prompt(
        weakest.key,
        weakest_level,
        _plain_copy(weakest, 78) if weakest.has_content else "",
    )
    radar_next = (
        '<div class="radar-next"><span>下一步可以深化</span>'
        f'<button type="button" data-copy-prompt="{_esc(live_prompt)}" '
        f'data-label="{_esc(copy_label)}" title="复制后去 Agent 对话里粘贴发送">{_esc(copy_label)}</button></div>'
    )
    body = (
        '<div class="growth-page">'
        '<header class="growth-head">'
        "<div>"
        '<span class="eyebrow">本体 · 本地记录</span>'
        "<h1>本体记录概况</h1>"
        '<p>这里只展示本地已经保存的本体记录、来源与覆盖数量。信息是否有用、是否采用，由 Agent 在执行具体任务时判断。</p>'
        "</div>"
        "</header>"
        f'<section class="growth-shell" data-stage="{growth.stage}" style="--growth-score:{growth.body_score}%">'
        '<aside class="radar-panel" aria-label="六维本体记录雷达">'
        '<div class="radar-head"><h2>本体记录雷达</h2>'
        f'<span class="overall-pill"><i></i>{_esc(overall)}</span></div>'
        f'<p class="radar-summary">{_esc(STAGE_SENTENCE[growth.stage])}</p>'
        f"{radar_svg}"
        f"{radar_focus}"
        f"{radar_next}"
        "</aside>"
        '<section class="orbit-stage" id="orbit-stage" aria-label="围绕本体的六张记录卡片">'
        '<div class="stage-top">'
        f'<div class="stage-title"><i></i><strong>{_esc(overall)}</strong><span>· 第 {growth.stage} 阶段 · 大脑已有 {growth.brain_count} 条内容</span></div>'
        "</div>"
        '<div class="orbit-ring" aria-hidden="true"></div>'
        f'<div class="person-wrap">{person_canvas}</div>'
        f'<div class="card-orbit" aria-label="六块设定">{cards_html}</div>'
        '<div class="stage-note"><b>本地记录</b><span>只统计覆盖，不评价价值</span></div>'
        '<div class="scene-hint">拖动旋转 · 点一张卡查看已有记录</div>'
        "</section>"
        '<aside class="detail-drawer" id="detail-drawer" aria-hidden="true" aria-label="本体记录详情">'
        '<div class="drawer-top"><span class="drawer-kicker" id="drawer-kicker">本体记录</span>'
        '<button class="drawer-close" id="drawer-close" type="button" aria-label="收起详情">✕</button></div>'
        '<h2 id="drawer-title">本体记录</h2>'
        '<p class="drawer-sub" id="drawer-sub"></p>'
        '<div class="drawer-level"><span class="dots" id="drawer-dots" aria-hidden="true"></span>'
        '<span id="drawer-copy"></span></div>'
        '<div class="drawer-body" id="drawer-body"></div>'
        '<div class="drawer-rel" id="drawer-rel"></div>'
        '<div class="drawer-actions"><button class="btn ghost" id="drawer-done" type="button">收起</button>'
        '<a class="btn primary" id="drawer-open" href="#">打开完整记录 →</a></div>'
        "</aside>"
        "</section>"
        "</div>"
        '<div class="copy-toast" id="copy-toast" role="status" aria-live="polite"></div>'
    )
    asset_dir = Path(__file__).resolve().parent / "assets" / "vendor"
    earcup_data = "data:image/png;base64," + base64.b64encode((asset_dir / "brand-earcup.png").read_bytes()).decode("ascii")
    mining_data = "data:image/png;base64," + base64.b64encode((asset_dir / "brand-mining.png").read_bytes()).decode("ascii")
    script = (
        SCRIPT.replace("__CARDS__", data_json)
        .replace("__EARCUP_DATA__", earcup_data)
        .replace("__MINING_DATA__", mining_data)
    )
    return benti._shell("本体 · MMB 工作台", body, STYLE, script)
