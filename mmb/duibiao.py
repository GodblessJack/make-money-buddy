"""对标账号分析：校验账号诊断模型、生成工作台风格报告并写入正式对标账号。

单条视频拆解由 ``mmb-chaijie`` 负责。这里只汇总已经完成的真实视频拆解，
不重复下载、转写或识别视频画面；模型里的代表视频必须能在大脑中找到对应
的对标视频页，证明它们确实经过单条拆解。
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import mimetypes
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import brain, brain_engine, deliverable, theme

SKILL = "mmb-duibiao-fenxizhanghao"
LOG_ACTOR = "对标账号分析"
TYPE = "对标账号诊断"
MAX_IMAGE_BYTES = 12 * 1024 * 1024

PLATFORM_ALIASES: dict[str, tuple[str, str, tuple[str, ...]]] = {
    "xiaohongshu": ("xiaohongshu", "小红书", ("xiaohongshu", "xhs")),
    "xhs": ("xiaohongshu", "小红书", ("xiaohongshu", "xhs")),
    "小红书": ("xiaohongshu", "小红书", ("xiaohongshu", "xhs")),
    "douyin": ("douyin", "抖音", ("douyin", "dy")),
    "dy": ("douyin", "抖音", ("douyin", "dy")),
    "抖音": ("douyin", "抖音", ("douyin", "dy")),
    "shipinhao": ("shipinhao", "视频号", ("shipinhao", "wechat_channels", "wxchannels")),
    "wechat_channels": ("shipinhao", "视频号", ("shipinhao", "wechat_channels", "wxchannels")),
    "wxchannels": ("shipinhao", "视频号", ("shipinhao", "wechat_channels", "wxchannels")),
    "视频号": ("shipinhao", "视频号", ("shipinhao", "wechat_channels", "wxchannels")),
    "微信视频号": ("shipinhao", "视频号", ("shipinhao", "wechat_channels", "wxchannels")),
}


class DuibiaoError(Exception):
    """账号分析模型或保存过程有问题；消息是给 Agent 和会员看的中文。"""


@dataclass(frozen=True)
class Saved:
    report: Path
    account_page: Path
    title: str
    version: int
    serial: str
    video_pages: tuple[Path, ...]
    maintenance: str = ""


def _text(value: object, where: str, *, required: bool = False) -> str:
    text = " ".join(str(value).split()) if value is not None else ""
    if required and not text:
        raise DuibiaoError(f"{where}不能为空。")
    return text


def _text_list(value: object, where: str, *, minimum: int = 0) -> list[str]:
    if value is None:
        rows: list[str] = []
    elif isinstance(value, str):
        rows = [value] if value.strip() else []
    elif isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        rows = [_text(item, f"{where}第 {index} 条", required=True) for index, item in enumerate(value, 1)]
    else:
        raise DuibiaoError(f"{where}要写成文字列表。")
    if len(rows) < minimum:
        raise DuibiaoError(f"{where}至少要有 {minimum} 条。")
    return rows


def _objects(value: object, where: str, *, minimum: int = 0) -> list[dict[str, Any]]:
    if value is None:
        rows: list[dict[str, Any]] = []
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        rows = []
        for index, item in enumerate(value, 1):
            if not isinstance(item, Mapping):
                raise DuibiaoError(f"{where}第 {index} 条要写成一个对象。")
            rows.append(dict(item))
    else:
        raise DuibiaoError(f"{where}要写成一个列表。")
    if len(rows) < minimum:
        raise DuibiaoError(f"{where}至少要有 {minimum} 条。")
    return rows


def _read_model(path: Path) -> dict[str, Any]:
    target = path.expanduser().resolve()
    try:
        loaded = json.loads(target.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as error:
        raise DuibiaoError(f"找不到账号诊断模型：{target}。") from error
    except ValueError as error:
        raise DuibiaoError(f"账号诊断模型不是合法的 JSON：{error}。") from error
    except OSError as error:
        raise DuibiaoError(f"账号诊断模型读不出来（{error.strerror or error}）：{target}。") from error
    if not isinstance(loaded, dict):
        raise DuibiaoError("账号诊断模型的顶层应该是一个对象。")
    return loaded


def _platform(value: object) -> tuple[str, str, tuple[str, ...]]:
    raw = _text(value, "平台", required=True).lower()
    found = PLATFORM_ALIASES.get(raw)
    if found is None:
        supported = "小红书、抖音、视频号"
        raise DuibiaoError(f"暂不支持平台「{raw}」。当前支持：{supported}。")
    return found


def _safe_part(value: str) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", "-", value).strip(" .-")
    return cleaned[:80] or "未命名账号"


def _account_key(platform_key: str, author: str) -> str:
    return f"{platform_key}:{author}"


def _account_filename(platform_key: str, author: str) -> str:
    return f"账号-{platform_key}-{_safe_part(author)}.md"


def _video_page(home: Path, platform_aliases: Sequence[str], content_id: str) -> Path | None:
    root = brain.folder(home) / "duibiao"
    for platform in platform_aliases:
        page = root / f"视频-{platform}-{content_id}.md"
        if page.is_file():
            return page
    return None


def _data_uri(path: Path) -> str:
    if not path.is_file():
        raise DuibiaoError(f"报告证据图片不存在：{path}。")
    try:
        size = path.stat().st_size
    except OSError as error:
        raise DuibiaoError(f"报告证据图片读不出来：{path}（{error.strerror or error}）。") from error
    if size > MAX_IMAGE_BYTES:
        raise DuibiaoError(f"报告证据图片太大（{size} 字节）：{path}。请先压到 12 MB 以内。")
    mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
    if mime not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        raise DuibiaoError(f"报告证据图片只支持 JPEG、PNG、WebP 或 GIF：{path}。")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def validate_model(home: Path, raw: Mapping[str, Any]) -> dict[str, Any]:
    """把 Agent 写出的账号模型收成严格结构，并核对代表视频已经真实拆过。"""
    platform_key, platform_name, aliases = _platform(raw.get("平台"))
    author = _text(raw.get("账号名"), "账号名", required=True)
    verdict = _text(raw.get("一句话判断"), "一句话判断", required=True)
    diagnosis_date = _text(raw.get("诊断日期") or brain.today(), "诊断日期", required=True)
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", diagnosis_date) is None:
        raise DuibiaoError("诊断日期要写成 2026-12-19 这样的格式。")

    conclusions = _objects(raw.get("核心结论"), "核心结论", minimum=1)
    for index, item in enumerate(conclusions, 1):
        item["标签"] = _text(item.get("标签"), f"核心结论第 {index} 条标签", required=True)
        item["标题"] = _text(item.get("标题"), f"核心结论第 {index} 条标题", required=True)
        item["内容"] = _text(item.get("内容"), f"核心结论第 {index} 条内容", required=True)

    highlights = raw.get("亮点")
    if not isinstance(highlights, Mapping):
        raise DuibiaoError("亮点要写成一个对象，包含数值、标题和说明。")
    highlight = {
        "数值": _text(highlights.get("数值"), "亮点数值", required=True),
        "标题": _text(highlights.get("标题"), "亮点标题", required=True),
        "说明": _text(highlights.get("说明"), "亮点说明", required=True),
    }

    metrics = _objects(raw.get("核心数据"), "核心数据", minimum=1)
    for index, item in enumerate(metrics, 1):
        item["标签"] = _text(item.get("标签"), f"核心数据第 {index} 条标签", required=True)
        item["数值"] = _text(item.get("数值"), f"核心数据第 {index} 条数值", required=True)
        item["说明"] = _text(item.get("说明"), f"核心数据第 {index} 条说明", required=True)
        item["突出"] = bool(item.get("突出"))

    cases = _objects(raw.get("代表视频"), "代表视频", minimum=1)
    video_pages: list[Path] = []
    for index, item in enumerate(cases, 1):
        content_id = _text(item.get("作品ID"), f"代表视频第 {index} 条作品ID", required=True)
        page = _video_page(home, aliases, content_id)
        if page is None:
            raise DuibiaoError(
                f"代表视频《{_text(item.get('标题'), f'代表视频第 {index} 条标题', required=True)}》还没有进入大脑。"
                "先调用单个视频拆解完成这条视频，再保存账号诊断。"
            )
        video_pages.append(page)
        item["作品ID"] = content_id
        item["标题"] = _text(item.get("标题"), f"代表视频第 {index} 条标题", required=True)
        item["日期"] = _text(item.get("日期") or "未获取", f"代表视频第 {index} 条日期")
        item["时长"] = _text(item.get("时长") or "未获取", f"代表视频第 {index} 条时长")
        item["摘要"] = _text(item.get("摘要"), f"代表视频第 {index} 条摘要", required=True)
        interactions = _objects(item.get("互动"), f"代表视频第 {index} 条互动", minimum=1)
        for metric_index, metric in enumerate(interactions, 1):
            metric["标签"] = _text(metric.get("标签"), f"第 {index} 条互动第 {metric_index} 项标签", required=True)
            metric["数值"] = _text(metric.get("数值"), f"第 {index} 条互动第 {metric_index} 项数值", required=True)
        item["互动"] = interactions
        item["为什么有效"] = _text_list(item.get("为什么有效"), f"代表视频第 {index} 条为什么有效", minimum=1)
        item["最大风险"] = _text(item.get("最大风险"), f"代表视频第 {index} 条最大风险", required=True)
        item["可借鉴"] = _text(item.get("可借鉴"), f"代表视频第 {index} 条可借鉴", required=True)
        item["不要照搬"] = _text(item.get("不要照搬"), f"代表视频第 {index} 条不要照搬", required=True)
        image_raw = _text(item.get("联系单"), f"代表视频第 {index} 条联系单")
        image_uri = ""
        if image_raw:
            image_path = Path(image_raw).expanduser()
            if not image_path.is_absolute():
                image_path = (Path.cwd() / image_path).resolve()
            image_uri = _data_uri(image_path)
        item["_图片"] = image_uri

    patterns = _objects(raw.get("重复模式"), "重复模式", minimum=1)
    if not 1 <= len(patterns) <= 6:
        raise DuibiaoError("重复模式请写 1–6 条；不要把长尾关系都堆进报告。")
    for index, item in enumerate(patterns, 1):
        item["标题"] = _text(item.get("标题"), f"重复模式第 {index} 条标题", required=True)
        item["内容"] = _text(item.get("内容"), f"重复模式第 {index} 条内容", required=True)

    scores = _objects(raw.get("内容评分"), "内容评分", minimum=1)
    for index, item in enumerate(scores, 1):
        item["维度"] = _text(item.get("维度"), f"内容评分第 {index} 条维度", required=True)
        item["说明"] = _text(item.get("说明"), f"内容评分第 {index} 条说明", required=True)
        value = item.get("分数")
        if value is None or str(value).strip() in ("", "未知", "无法判断"):
            item["分数"] = None
        else:
            try:
                number = float(value)
            except (TypeError, ValueError) as error:
                raise DuibiaoError(f"内容评分第 {index} 条分数要写 0–5 的数字或“未知”。") from error
            if not 0 <= number <= 5:
                raise DuibiaoError(f"内容评分第 {index} 条分数要在 0–5 之间。")
            item["分数"] = number

    peers = _objects(raw.get("同行对照"), "同行对照")
    for index, item in enumerate(peers, 1):
        item["账号"] = _text(item.get("账号"), f"同行对照第 {index} 条账号", required=True)
        item["指标"] = _text(item.get("指标"), f"同行对照第 {index} 条指标", required=True)
        item["说明"] = _text(item.get("说明"), f"同行对照第 {index} 条说明", required=True)
        item["重点"] = bool(item.get("重点"))

    model: dict[str, Any] = {
        "账号名": author,
        "平台": platform_key,
        "平台名": platform_name,
        "平台别名": list(aliases),
        "账号ID": _text(raw.get("账号ID"), "账号ID"),
        "账号链接": _text(raw.get("账号链接"), "账号链接"),
        "诊断日期": diagnosis_date,
        "完整度": _text(raw.get("完整度") or "部分诊断", "完整度"),
        "样本范围": _text(raw.get("样本范围"), "样本范围", required=True),
        "一句话判断": verdict,
        "核心结论": conclusions,
        "亮点": highlight,
        "核心数据": metrics,
        "数据口径": _text(raw.get("数据口径"), "数据口径", required=True),
        "代表视频": cases,
        "重复模式": patterns,
        "重复模式说明": _text(raw.get("重复模式说明"), "重复模式说明", required=True),
        "内容评分": scores,
        "评分结论": _text(raw.get("评分结论"), "评分结论", required=True),
        "评分补充": _text(raw.get("评分补充"), "评分补充", required=True),
        "同行对照": peers,
        "同行对照说明": _text(raw.get("同行对照说明"), "同行对照说明"),
        "可学习": _text_list(raw.get("可学习"), "可学习", minimum=1),
        "不要照搬": _text_list(raw.get("不要照搬"), "不要照搬", minimum=1),
        "对我的启示": _objects(raw.get("对我的启示"), "对我的启示", minimum=1),
        "事实": _text_list(raw.get("事实"), "事实", minimum=1),
        "推断": _text_list(raw.get("推断"), "推断", minimum=1),
        "未知": _text_list(raw.get("未知"), "未知", minimum=1),
        "分析边界": _text(raw.get("分析边界"), "分析边界", required=True),
        "来源": _text_list(raw.get("来源"), "来源"),
        "_视频页面": [str(page) for page in video_pages],
    }
    for index, item in enumerate(model["对我的启示"], 1):
        item["标题"] = _text(item.get("标题"), f"对我的启示第 {index} 条标题", required=True)
        item["内容"] = _text(item.get("内容"), f"对我的启示第 {index} 条内容", required=True)
    for key in ("定位", "内容主线", "钩子习惯", "结构习惯"):
        model[key] = _text(raw.get(key), key, required=True)
    model["当前账号定位"] = _text(raw.get("我的当前关系") or raw.get("与我的关系"), "与我的关系")
    return model


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _score_bar(score: float | None) -> str:
    if score is None:
        return "".join("<i></i>" for _ in range(10)), "未知", "unknown"
    full = max(0, min(10, int(round(score * 2))))
    bars = "".join(f'<i class="{"on" if index < full else ""}"></i>' for index in range(10))
    text = str(int(score)) if float(score).is_integer() else f"{score:.1f}"
    return bars, f"{text} / 5", "low" if score < 3 else ""


def render_report(model: Mapping[str, Any]) -> str:
    """把已经验证的账号模型渲染成工作台风格、自包含的单文件 HTML。"""
    css = theme.css(True) + "\n" + (theme.ASSETS / "duibiao-report.css").read_text(encoding="utf-8")
    script = (theme.ASSETS / "duibiao-report.js").read_text(encoding="utf-8")
    platform = _e(model["平台名"])
    author = _e(model["账号名"])
    full_complete = _e(model["完整度"])
    sample_count = len(model["代表视频"])
    hero = model["亮点"]
    conclusions = "".join(
        '<article class="insight-card%s"><span class="card-index">%02d / %s</span><h3>%s</h3><p>%s</p></article>'
        % (
            " gold" if index == 1 else (" warn" if index == len(model["核心结论"]) else ""),
            index,
            _e(item["标签"]),
            _e(item["标题"]),
            _e(item["内容"]),
        )
        for index, item in enumerate(model["核心结论"], 1)
    )
    metric_cards = "".join(
        '<article class="signal-card%s"><span class="signal-label">%s</span><strong>%s</strong><small>%s</small></article>'
        % (" featured" if item["突出"] else "", _e(item["标签"]), _e(item["数值"]), _e(item["说明"]))
        for item in model["核心数据"]
    )
    cases = []
    for item in model["代表视频"]:
        interactions = "".join(f"<div><span>{_e(metric['标签'])}</span><strong>{_e(metric['数值'])}</strong></div>" for metric in item["互动"])
        reasons = "".join(f"<li>{_e(reason)}</li>" for reason in item["为什么有效"])
        image = item.get("_图片") or ""
        visual = (
            f'<div class="evidence-frame"><img src="{image}" alt="{_e(item["标题"])}的联系单"></div>'
            if image
            else ""
        )
        cases.append(
            f"""
            <article class="video-case">
              <div>
                <div class="case-kicker"><span class="tag leaf">{_e(item.get("类型") or "代表视频")}</span><span class="date">{_e(item["日期"])} · {_e(item["时长"])}</span></div>
                <h3>《{_e(item["标题"])}》</h3>
                <p class="case-summary">{_e(item["摘要"])}</p>
                <div class="case-metrics">{interactions}</div>
                <div class="case-block"><h4>为什么有效</h4><ul>{reasons}</ul></div>
                <div class="case-block"><h4>最大风险</h4><p>{_e(item["最大风险"])}</p></div>
                <div class="risk-note">可借鉴：{_e(item["可借鉴"])}　不要照搬：{_e(item["不要照搬"])}</div>
              </div>
              <div class="case-visual">{visual}<span class="case-link static">已在工作台完成单条视频拆解</span></div>
            </article>
            """
        )
    pattern_steps = "".join(
        f'<article class="pattern-step"><span class="step-dot">{index:02d}</span><h3>{_e(item["标题"])}</h3><p>{_e(item["内容"])}</p></article>'
        for index, item in enumerate(model["重复模式"], 1)
    )
    score_rows = []
    for item in model["内容评分"]:
        bars, value, tone = _score_bar(item["分数"])
        score_rows.append(
            f'<div class="score-row {tone}"><div class="score-name"><b>{_e(item["维度"])}</b><small>{_e(item["说明"])}</small></div>'
            f'<div class="score-bar" aria-hidden="true">{bars}</div><div class="score-value{" na" if tone == "unknown" else ""}">{_e(value)}</div></div>'
        )
    peers = "".join(
        f'<article class="peer-card{" target" if item["重点"] else ""}"><b>{_e(item["账号"])}</b><strong>{_e(item["指标"])}</strong><p>{_e(item["说明"])}</p></article>'
        for item in model["同行对照"]
    )
    if not peers:
        peers = '<article class="peer-card"><b>本次未完成同行对照</b><strong>未获取</strong><p>缺少同平台、同内容形式的可比较公开样本；不据缺席样本补造结论。</p></article>'
    learn = "".join(f"<li>{_e(item)}</li>" for item in model["可学习"])
    avoid = "".join(f"<li>{_e(item)}</li>" for item in model["不要照搬"])
    implications = "".join(f'<article class="mmb-action"><b>{_e(item["标题"])}</b><p>{_e(item["内容"])}</p></article>' for item in model["对我的启示"])
    facts = "".join(f"<li>{_e(item)}</li>" for item in model["事实"])
    inferences = "".join(f"<li>{_e(item)}</li>" for item in model["推断"])
    unknowns = "".join(f"<li>{_e(item)}</li>" for item in model["未知"])
    sources = "；".join(model["来源"]) or "工作台内真实完成的账号与视频分析记录。"
    link = (
        f'<a class="btn btn-secondary" href="{_e(model["账号链接"])}" target="_blank" rel="noopener">打开账号主页</a>'
        if model.get("账号链接")
        else ""
    )
    body = f"""
    <div class="report-layout">
      <aside class="report-rail" aria-label="报告目录">
        <a class="rail-brand" href="#top"><img src="{theme.logo_data_uri()}" alt="Make Money Buddy"><span><b>Make Money Buddy</b><small>账号诊断</small></span></a>
        <div class="rail-target"><span>诊断对象</span><strong>{author}</strong><small>{platform} · {sample_count} 条代表视频</small></div>
        <nav class="report-toc" aria-label="章节导航">
          <a class="active" href="#verdict"><span>01</span>核心判断</a><a href="#signals"><span>02</span>样本数据</a>
          <a href="#samples"><span>03</span>视频证据</a><a href="#pattern"><span>04</span>重复打法</a>
          <a href="#scorecard"><span>05</span>内容评分</a><a href="#peers"><span>06</span>同行对照</a>
          <a href="#actions"><span>07</span>学与不学</a><a href="#method"><span>08</span>证据边界</a>
        </nav>
        <div class="rail-boundary"><span>完整度</span><strong>{full_complete}</strong><small>{_e(model["样本范围"])}</small></div>
      </aside>
      <main class="report-main" id="main">
        <header class="report-hero" id="top"><div>
          <span class="eyebrow hero-kicker">创作台 / 对标账号分析 · {platform}</span><h1>{author}</h1>
          <p class="hero-lede">{_e(model["一句话判断"])}</p>
          <div class="hero-meta"><span class="chip"><i class="dot" style="--tone: var(--gold)"></i>{sample_count} 条代表视频</span><span class="chip"><i class="dot" style="--tone: var(--jade)"></i>{_e(model["诊断日期"])}</span><span class="chip"><i class="dot" style="--tone: var(--ember)"></i>{full_complete}</span></div>
          <div class="hero-actions"><a class="btn btn-primary" href="#verdict">查看核心判断</a><button class="btn btn-secondary" type="button" data-print>打印 / 保存 PDF</button>{link}</div>
        </div><div class="hero-fact"><span class="fact-index">核心亮点</span><strong>{_e(hero["数值"])}</strong><b>{_e(hero["标题"])}</b><p>{_e(hero["说明"])}</p></div></header>
        <section class="report-section" id="verdict"><div class="section-shell"><div class="section-head"><span class="eyebrow">01 / 核心判断</span><h2>这个账号最值得学的是什么</h2></div>
          <p class="verdict-lead">{_e(model["一句话判断"])}</p><div class="auto-grid">{conclusions}</div>
          <div class="boundary-strip"><b>报告边界</b><span>{_e(model["样本范围"])}</span></div></div></section>
        <section class="report-section" id="signals"><div class="section-shell"><div class="section-head"><span class="eyebrow">02 / 样本数据</span><h2>已取得的公开证据</h2></div>
          <div class="signal-grid">{metric_cards}</div><p class="data-disclaimer">{_e(model["数据口径"])}</p></div></section>
        <section class="report-section" id="samples"><div class="section-shell"><div class="section-head"><span class="eyebrow">03 / 视频证据</span><h2>代表视频及单条拆解结论</h2><p class="lede">这里只汇总已经完成真实单条拆解的代表视频。</p></div>{''.join(cases)}</div></section>
        <section class="report-section" id="pattern"><div class="section-shell dark"><div class="section-head"><span class="eyebrow">04 / 重复打法</span><h2>这个账号反复出现的内容机制</h2></div>
          <div class="pattern-flow" style="--pattern-count: {len(model['重复模式'])}">{pattern_steps}</div>
          <div class="pattern-status"><strong>判断：</strong><span>{_e(model["重复模式说明"])}</span></div></div></section>
        <section class="report-section" id="scorecard"><div class="section-shell"><div class="section-head"><span class="eyebrow">05 / 内容评分</span><h2>内容结构快评</h2><p class="lede">评分只用于内容侧比较，不是平台效果分或商业价值分。</p></div>
          <div class="score-layout"><div class="score-list" aria-label="内容侧评分">{''.join(score_rows)}</div>
          <aside class="score-callout"><div><span class="callout-label">内容判断</span><strong>{_e(model["评分结论"])}</strong><p>{_e(model["评分补充"])}</p></div><p>任何账号调整都先围绕真实证据做单变量验证。</p></aside></div></div></section>
        <section class="report-section" id="peers"><div class="section-shell"><div class="section-head"><span class="eyebrow">06 / 同行对照</span><h2>已取得样本中的相对位置</h2></div>
          <div class="peer-notes">{peers}</div><div class="boundary-strip"><b>怎么读</b><span>{_e(model["同行对照说明"])}</span></div></div></section>
        <section class="report-section" id="actions"><div class="section-shell"><div class="section-head"><span class="eyebrow">07 / 学与不学</span><h2>学机制，不搬事实和身份</h2></div>
          <div class="learn-grid"><article class="learn-card"><h3>值得吸收</h3><ul>{learn}</ul></article><article class="learn-card avoid"><h3>不要照搬</h3><ul>{avoid}</ul></article></div>
          <div class="mmb-actions">{implications}</div></div></section>
        <section class="report-section" id="method"><div class="section-shell"><div class="section-head"><span class="eyebrow">08 / 证据边界</span><h2>事实、推断和未知分开</h2></div>
          <div class="evidence-grid"><article class="evidence-card"><h3><i></i>事实</h3><ul>{facts}</ul></article><article class="evidence-card inference"><h3><i></i>推断</h3><ul>{inferences}</ul></article><article class="evidence-card unknown"><h3><i></i>未知</h3><ul>{unknowns}</ul></article></div>
          <div class="boundary-strip"><b>分析边界</b><span>{_e(model["分析边界"])}</span></div></div></section>
        <footer class="report-footer"><hr class="seam"><div class="footer-row"><span><strong>诊断对象：</strong>{author} · {platform}</span><span><strong>生成日期：</strong>{_e(model["诊断日期"])}</span></div><p>证据来源：{_e(sources)}。公开数据会随时间变化。</p></footer>
      </main>
    </div>
    """
    return f"""<!doctype html>
<html lang="zh-CN" data-radius="soft" data-motion="subtle">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="page-type" content="report"><title>{author}｜对标账号分析</title><link rel="icon" href="{theme.logo_data_uri()}">
<style>{css}</style></head>
<body class="report-page"><a class="skip-link" href="#main">跳到报告正文</a><div class="reading-progress" aria-hidden="true"><span id="reading-bar"></span></div>
{body}<script>{script}</script></body></html>
"""


def _existing_reports(home: Path) -> list[dict[str, Any]]:
    root = deliverable.folder(home) / SKILL
    found: list[dict[str, Any]] = []
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*/manifest.json")):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(item, dict):
            found.append(item)
    return found


def _next_report(home: Path, account_key: str) -> tuple[str, int]:
    reports = _existing_reports(home)
    same = [item for item in reports if item.get("账号") == account_key]
    serials = [int(str(item.get("编号", ""))) for item in reports if str(item.get("编号", "")).isdigit()]
    if same:
        serial = str(same[-1].get("编号"))
        version = max(int(item.get("版本", 0)) for item in same if isinstance(item.get("版本"), int)) + 1
        return serial, version
    return f"{max(serials, default=0) + 1:03d}", 1


def _write_account_page(
    home: Path,
    model: Mapping[str, Any],
    report_link: str,
    video_pages: Sequence[Path],
) -> Path:
    root = brain.folder(home) / "duibiao"
    root.mkdir(parents=True, exist_ok=True)
    page = root / _account_filename(model["平台"], model["账号名"])
    day = model["诊断日期"]
    video_links = []
    for video_page, video in zip(video_pages, model["代表视频"], strict=False):
        video_links.append(f"[{video['标题']}]({video_page.name})")
    fields: dict[str, str | Sequence[str]] = {
        "页面": "对标账号",
        "平台": model["平台"],
        "平台名": model["平台名"],
        "作者": model["账号名"],
        "账号ID": model.get("账号ID") or "未获取",
        "账号链接": model.get("账号链接") or "未获取",
        "定位": model["定位"],
        "内容主线": model["内容主线"],
        "钩子习惯": model["钩子习惯"],
        "结构习惯": model["结构习惯"],
        "完整度": model["完整度"],
        "样本范围": model["样本范围"],
        "拆解视频数": str(len(video_pages)),
        "诊断日期": day,
        "最近拆解": f"{model['代表视频'][0]['标题']}（{day}）",
        "报告": report_link,
        "更新": day,
    }
    sections: list[tuple[str, list[str]]] = [
        (
            "当前结论",
            [
                f"一句话判断：{model['一句话判断']}",
                f"定位：{model['定位']}",
                f"内容主线：{model['内容主线']}",
                f"钩子习惯：{model['钩子习惯']}",
                f"结构习惯：{model['结构习惯']}",
                *[f"与我的关系：{item}" for item in ([model["当前账号定位"]] if model["当前账号定位"] else [])],
            ],
        ),
        ("代表视频", video_links),
        ("重复模式", [f"{item['标题']}：{item['内容']}" for item in model["重复模式"]]),
        ("值得学", list(model["可学习"])),
        ("不要照搬", list(model["不要照搬"])),
        (
            "证据边界",
            [f"事实：{item}" for item in model["事实"]]
            + [f"推断：{item}" for item in model["推断"]]
            + [f"未知：{item}" for item in model["未知"]]
            + [model["分析边界"]],
        ),
    ]
    timeline = f"{day} {LOG_ACTOR}：完成《{model['账号名']}》账号诊断，第 {len(video_pages)} 条代表视频已有单条拆解，报告在 {report_link}。"
    if page.is_file():
        try:
            text = page.read_text(encoding="utf-8-sig")
        except OSError as error:
            raise DuibiaoError(f"已有对标账号页读不出来：{page}（{error.strerror or error}）。") from error
        for key, value in fields.items():
            text = brain.set_field(text, key, value)
        for heading, bullets in sections:
            text = brain.replace_section(text, heading, bullets)
        text = brain.append_timeline(text, timeline)
    else:
        text = brain.page(fields, f"对标账号：{model['账号名']}", "这里保存已经完成账号分析的对标账号；底部时间线只追加。", sections, [timeline])
    brain.write(page, text)
    return page


def check(home: Path, model_file: Path) -> dict[str, Any]:
    raw = _read_model(model_file)
    return validate_model(home, raw)


def save(home: Path, model_file: Path) -> Saved:
    if not brain.initialized(home):
        raise DuibiaoError("MMB 大脑还没有初始化。先用采访完成本体与账号档案，再做账号分析。")
    raw = _read_model(model_file)
    model = validate_model(home, raw)
    video_pages = [Path(item) for item in model["_视频页面"]]
    account_key = _account_key(model["平台"], model["账号名"])
    serial, version = _next_report(home, account_key)
    report_link = f"deliverables/{SKILL}/{serial}-v{version}/index.html"
    html_text = render_report(model)
    account_page = _write_account_page(home, model, report_link, video_pages)
    manifest = {
        "标题": f"{model['账号名']}｜对标账号分析",
        "类型": TYPE,
        "日期": model["诊断日期"],
        "入口文件": "index.html",
        "skill": SKILL,
        "版本": version,
        "编号": serial,
        "大脑页面": [f"brain/duibiao/{account_page.name}", *[f"brain/duibiao/{page.name}" for page in video_pages]],
        "账号": account_key,
        "来源": str(model_file.expanduser().resolve()),
    }
    placed = deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html_text)
    maintenance = ""
    try:
        result = brain_engine.maintain(home)
        maintenance = "大脑检索与关联已更新。" if result.get("ok") else "大脑维护有未通过项，账号与报告已经保存；运行诊断查看具体问题。"
    except Exception as error:  # noqa: BLE001 —— 报告与账号已保存，不让维护失败抹掉成果
        maintenance = f"大脑维护暂时没完成：{error}"
    try:
        brain.log(home, LOG_ACTOR, f"分析了对标账号《{model['账号名']}》，形成 {len(video_pages)} 条对标视频证据，报告第 {version} 版。")
    except brain.BrainError:
        pass
    return Saved(
        report=placed / "index.html",
        account_page=account_page,
        title=model["账号名"],
        version=version,
        serial=serial,
        video_pages=tuple(video_pages),
        maintenance=maintenance,
    )


def _show(path: Path) -> str:
    try:
        return str(path.resolve())
    except OSError:
        return str(path)


def run(repo: Path, skill_dir: Path, home: Path, argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="fenxizhanghao.py",
        description="对标账号分析：--check 只核对账号诊断模型；--save 核对、生成报告并写入正式对标账号。",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", metavar="模型文件", help="只核对模型和代表视频是否已经完成单条拆解")
    group.add_argument("--save", metavar="模型文件", help="保存账号诊断、生成报告并形成正式对标账号")
    args = parser.parse_args(list(argv))
    if not args.check and not args.save:
        print("对标账号分析：先让 Agent 完成账号诊断并写出账号模型，再运行 --check 模型文件 或 --save 模型文件。")
        print("账号模型必须引用已经完成单条拆解的对标视频；单条视频拆解由 mmb-chaijie 负责。")
        return 0
    target = Path(args.check or args.save)
    try:
        if args.check:
            model = check(home, target)
            print(f"核对通过：《{model['账号名']}》（{model['平台名']}），{len(model['代表视频'])} 条代表视频均已有单条拆解。")
            print("还没有写大脑、生成报告或形成对标账号。确认后用 --save。")
            return 0
        saved = save(home, target)
        print(f"账号分析完成：《{saved.title}》，报告第 {saved.version} 版。")
        print(f"  正式对标账号：{saved.account_page}")
        print(f"  账号报告：{saved.report}")
        print(f"  代表视频：{'、'.join(_show(page) for page in saved.video_pages)}")
        if saved.maintenance:
            print(f"  {saved.maintenance}")
        print("报告和账号页已经写入工作台；工作台只负责只读展示。")
        return 0
    except (DuibiaoError, brain.BrainError, deliverable.DeliverableError, OSError) as error:
        print(f"MMB 对标账号分析：{error}", file=sys.stderr)
        return 1


__all__ = [
    "DuibiaoError",
    "Saved",
    "check",
    "render_report",
    "run",
    "save",
    "validate_model",
]
