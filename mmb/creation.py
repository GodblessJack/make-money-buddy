"""创作台：从大脑对标档案现算的对标账号表与对标视频表（只读、自包含、不联网）。

所有数据都来自 ``~/.mmb/brain/duibiao/`` 的真实页面；页面不持有状态，筛选、搜索、排序都在本页内完成。
对标视频表列齐飞书要求的 14 项数据列（标题另作首列），点一行打开那条视频的拆解报告。
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import brain, brainview, deliverable, fupan, theme, xiangmu, xuanti, zhuizigao

# 对标视频表的 14 项数据列（发布日期与距今合在同一列显示）；视频标题另作首列。
VIDEO_COLUMNS: tuple[str, ...] = (
    "对标视频链接",
    "作者",
    "点赞",
    "收藏",
    "转发",
    "评论",
    "发布日期",
    "赛道",
    "核心观点",
    "开头第一句话",
    "金句",
    "使用案例",
    "名人名言",
    "标签",
)

# 数值交集筛选的五个指标：数据属性键、列名。
VIDEO_METRICS: tuple[tuple[str, str], ...] = (
    ("plays", "播放量"),
    ("likes", "点赞"),
    ("collects", "收藏"),
    ("shares", "转发"),
    ("comments", "评论"),
)

PLATFORM_LABELS: dict[str, str] = {
    "douyin": "抖音",
    "xiaohongshu": "小红书",
    "shipinhao": "视频号",
    "other": "其他平台",
}

CREATION_STYLE = """
.creation-tools{display:flex;flex-direction:column;align-items:stretch;gap:10px}
.creation-tools input#q{width:100%;flex:none}
.metric-filters{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center}
.metric-filters label{font-size:12.5px;color:var(--muted);display:inline-flex;align-items:center;gap:5px;flex:0 0 auto;white-space:nowrap}
.metric-filters input{flex:0 0 auto;width:72px;min-width:0;padding:5px 8px;font-size:12.5px}
.creation .table-wrap{max-width:100%;overflow-x:auto}
.creation-table table{min-width:1520px;font-size:13px}
.creation-table th,.creation-table td{padding:9px 10px}
.creation-table th{font-size:10.5px;letter-spacing:.02em}
.creation-table td{max-width:220px;overflow-wrap:anywhere}
.creation-table td.title{position:sticky;left:0;z-index:1;background:var(--card);min-width:170px;max-width:200px}
.creation-table th:first-child{position:sticky;left:0;z-index:2;background:var(--card)}
.creation-table td.title a{color:var(--ink);text-decoration:none}
.creation-table td.title a:hover{text-decoration:underline}
.creation-table td .sub{display:block;font-size:11.5px;color:var(--muted);font-weight:400;margin-top:2px}
.creation-table td.link{min-width:170px;max-width:200px}
.creation-table td.link a{color:var(--moss-deep);display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;text-decoration:underline}
.creation-table td.num{white-space:nowrap;font-variant-numeric:tabular-nums;min-width:64px}
.creation-table td.date{white-space:nowrap;min-width:114px}
.creation-table td.author{white-space:nowrap;min-width:72px}
.creation-table th[data-key]{cursor:pointer}
.creation-table th .arrow{font-size:10px;margin-left:4px}
.creation-table tr.row-link{cursor:pointer}
.creation-table .date-main{display:block;font-weight:600}
.creation-table .ago{display:block;font-size:11.5px;color:var(--muted);margin-top:2px}
.creation-table td.cell-wrap{white-space:normal;line-height:1.5;min-width:140px}
.account-table td.title a{color:var(--ink);text-decoration:none}
.account-table td.title a:hover{text-decoration:underline}
.creation .stats b{color:var(--ink);font-family:var(--mono);font-weight:600}
.scroll-hint{color:var(--muted);font-size:12.5px;margin-left:6px}
.creation-list table{width:100%;font-size:13.5px}
.creation-list-topics table{min-width:980px}
.creation-list-scripts table{min-width:760px}
.creation-list td.title{min-width:170px}
.creation-list td.title a{color:var(--ink);text-decoration:none}
.creation-list td.title a:hover{text-decoration:underline}
.creation-list td.num{white-space:nowrap;font-variant-numeric:tabular-nums}
.creation-list td.wrap-text{max-width:360px;line-height:1.55}
.creation-list td.nowrap{white-space:nowrap}
.creation-list .sub{display:block;font-size:12px;color:var(--muted);margin-top:2px}
.creation-list .ref-list{display:flex;flex-direction:column;gap:3px}
.creation-list .ref-link,.creation-list .plain-link{color:var(--moss-deep);text-decoration:underline}
.creation-list .ver-links{display:flex;flex-wrap:wrap;gap:6px}
.ver-link{display:inline-block;font-size:12px;border:1.5px solid var(--line-strong);border-radius:999px;padding:2px 9px;background:var(--card);color:var(--ink);text-decoration:none;white-space:nowrap;box-shadow:1px 1px 0 rgba(23,34,15,.08)}
.ver-link:hover{border-color:var(--ink);background:var(--faint)}
.status-pill{display:inline-block;font-size:12px;border-radius:999px;padding:1px 9px;border:1.5px solid var(--line-strong);background:var(--paper);white-space:nowrap}
.status-pill.s-adopt{color:var(--moss-deep);border-color:rgba(78,106,28,.45);background:rgba(78,106,28,.12)}
.status-pill.s-shot{color:#6B4B04;border-color:rgba(232,176,46,.6);background:rgba(232,176,46,.18)}
.status-pill.s-reject{color:#8A3B1C;border-color:rgba(212,90,44,.45);background:rgba(212,90,44,.12)}
.inline-filters{display:flex;flex-wrap:wrap;gap:10px;align-items:center}
.inline-filters label{font-size:12.5px;color:var(--muted);display:inline-flex;align-items:center;gap:6px;white-space:nowrap;flex:0 0 auto}
.inline-filters input{flex:0 0 auto;width:300px;min-width:0;padding:7px 11px;font-size:13.5px}
.inline-filters select{font:inherit;font-size:13px;padding:6px 9px;border:1.5px solid var(--line-strong);border-radius:10px;background:var(--paper);color:var(--ink)}
.ledger-table table{min-width:1860px}
.ledger-table td.peer-cell{min-width:210px;max-width:280px;line-height:1.5;white-space:normal}
.ledger-table td.day-cell{min-width:150px;max-width:220px;line-height:1.5;white-space:normal}
.ledger-table td.tag-cell{min-width:200px;max-width:270px;white-space:normal;vertical-align:top}
.tag-chips{display:flex;flex-wrap:wrap;gap:4px;margin-bottom:5px}
.tag-chip,.tag-edit{font:inherit;font-size:12px;border:1.5px solid var(--line-strong);border-radius:999px;padding:1px 8px;background:var(--paper);color:var(--ink);cursor:pointer;line-height:1.5}
.tag-chip:hover,.tag-edit:hover{border-color:var(--ink);background:var(--faint)}
.tag-edit{color:var(--moss-deep);border-style:dashed}
.tag-form{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-top:4px}
.tag-form[hidden]{display:none}
.tag-input{font:inherit;font-size:12px;padding:4px 7px;width:150px;border:1.5px solid var(--line-strong);border-radius:8px;background:var(--paper);color:var(--ink)}
.tag-save,.tag-cancel{font:inherit;font-size:11.5px;border:1.5px solid var(--line-strong);border-radius:8px;padding:3px 8px;background:var(--card);color:var(--ink);cursor:pointer}
.tag-save{background:var(--moss);border-color:var(--moss-deep);color:#fff}
.tag-msg{font-size:11.5px;color:var(--moss-deep);white-space:nowrap}
.quiet{font-size:12px;color:var(--muted)}
@media (max-width:680px){.metric-filters{gap:6px 10px}.metric-filters input{width:58px}.creation-table table{min-width:1400px}.ledger-table table{min-width:1760px}.inline-filters input{width:220px}.inline-filters{width:100%}}
"""

VIDEO_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#rows tr"));
  var tbody = document.getElementById("rows");
  var q = document.getElementById("q");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  var metrics = ["plays", "likes", "collects", "shares", "comments", "ratio"];
  var headers = Array.prototype.slice.call(document.querySelectorAll("th[data-key]"));
  var sortState = { key: "", dir: 1 };

  function monthsSince(iso) {
    var match = /^(\\d{4})-(\\d{2})-(\\d{2})/.exec(iso || "");
    if (!match) { return ""; }
    var now = new Date();
    var months = (now.getFullYear() - Number(match[1])) * 12 + (now.getMonth() + 1 - Number(match[2]));
    if (now.getDate() < Number(match[3])) { months -= 1; }
    if (months < 0) { months = 0; }
    return "至今 " + months + " 个月";
  }

  Array.prototype.forEach.call(document.querySelectorAll(".ago[data-date]"), function (node) {
    var text = monthsSince(node.getAttribute("data-date") || "");
    if (text) { node.textContent = text; } else { node.style.display = "none"; }
  });

  function bound(id) {
    var field = document.getElementById(id);
    if (!field) { return null; }
    var raw = String(field.value || "").trim();
    if (!raw) { return null; }
    var value = Number(raw.replace(/,/g, ""));
    return isFinite(value) ? value : null;
  }

  function applyFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var terms = needle ? needle.split(/\\s+/) : [];
    var bounds = {};
    metrics.forEach(function (key) {
      bounds[key] = [bound("min-" + key), bound("max-" + key)];
    });
    var visible = 0;
    rows.forEach(function (row) {
      var hay = (String(row.getAttribute("data-search") || "") + " " + String(row.getAttribute("data-tags") || "")).toLowerCase();
      var ok = terms.every(function (term) { return hay.indexOf(term) >= 0; });
      if (ok) {
        for (var i = 0; i < metrics.length; i++) {
          var key = metrics[i];
          var low = bounds[key][0];
          var high = bounds[key][1];
          if (low === null && high === null) { continue; }
          var raw = String(row.getAttribute("data-" + key) || "");
          if (raw === "") { ok = false; break; }
          var value = Number(raw);
          if (!isFinite(value)) { ok = false; break; }
          if (low !== null && value < low) { ok = false; break; }
          if (high !== null && value > high) { ok = false; break; }
        }
      }
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }

  function sortRows(key, kind) {
    var dir = sortState.key === key ? -sortState.dir : 1;
    sortState = { key: key, dir: dir };
    rows.sort(function (a, b) {
      var av = String(a.getAttribute("data-" + key) || "");
      var bv = String(b.getAttribute("data-" + key) || "");
      if (av === "" && bv === "") { return 0; }
      if (av === "") { return 1; }
      if (bv === "") { return -1; }
      if (kind === "num") {
        return (Number(av) - Number(bv)) * dir;
      }
      if (kind === "date") {
        if (av === bv) { return 0; }
        return (av < bv ? -1 : 1) * dir;
      }
      return av.localeCompare(bv, "zh-CN") * dir;
    });
    rows.forEach(function (row) { tbody.appendChild(row); });
    headers.forEach(function (th) {
      var arrow = th.querySelector(".arrow");
      if (!arrow) { return; }
      if (th.getAttribute("data-key") === key) {
        th.setAttribute("aria-sort", dir > 0 ? "ascending" : "descending");
        arrow.textContent = dir > 0 ? "▲" : "▼";
      } else {
        th.setAttribute("aria-sort", "none");
        arrow.textContent = "";
      }
    });
  }

  if (q) { q.addEventListener("input", applyFilters); }
  metrics.forEach(function (key) {
    ["min-", "max-"].forEach(function (prefix) {
      var field = document.getElementById(prefix + key);
      if (field) { field.addEventListener("input", applyFilters); }
    });
  });
  headers.forEach(function (th) {
    th.addEventListener("click", function () {
      sortRows(String(th.getAttribute("data-key") || ""), String(th.getAttribute("data-kind") || "text"));
    });
  });
  rows.forEach(function (row) {
    row.addEventListener("click", function (event) {
      if (event.target && event.target.closest && event.target.closest("a,input,button,select,label")) { return; }
      var href = row.getAttribute("data-href");
      if (href) { window.location.href = href; }
    });
    row.addEventListener("keydown", function (event) {
      if (event.key !== "Enter") { return; }
      var href = row.getAttribute("data-href");
      if (href) { window.location.href = href; }
    });
  });
})();
"""


@dataclass(frozen=True)
class AccountRecord:
    relpath: str
    author: str
    platform: str
    count: int
    recent: str
    positioning: str
    mainline: str
    hooks: str
    structure: str


@dataclass(frozen=True)
class VideoRecord:
    relpath: str
    title: str
    author: str
    platform: str
    link: str
    published: str
    published_iso: str
    metrics_text: dict[str, str]
    metrics_number: dict[str, str]
    track: str
    viewpoint: str
    opening: str
    quotes: str
    cases: str
    famous: str
    tags: str
    report: str
    date_key: str
    search: str


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _clean(value: object) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _missing(value: object) -> str:
    text = _clean(value)
    return text if text and text != "未获取" else "未获取"


def _metric_number(text: str) -> str:
    """把 1,200 / 1.2万 / 12k 这样的公开数字规整成纯数字；认不得的留空，不估算。"""
    raw = text.strip().replace(",", "").replace("，", "")
    if not raw or raw == "未获取":
        return ""
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(万|亿|w|k)?$", raw, re.I)
    if not match:
        return ""
    value = float(match.group(1))
    unit = (match.group(2) or "").lower()
    if unit in ("万", "w"):
        value *= 10000
    elif unit == "亿":
        value *= 100000000
    elif unit == "k":
        value *= 1000
    if value.is_integer():
        return str(int(value))
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _iso_date(text: str) -> str:
    match = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text.strip())
    if not match:
        return ""
    return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _artifact_href(path: str) -> str:
    text = path.strip()
    if not text or text == "未获取":
        return ""
    if text.startswith("/d/"):
        return text
    if text.startswith("deliverables/"):
        rest = text[len("deliverables/") :]
    else:
        return ""
    parts = [part for part in rest.split("/") if part]
    if len(parts) < 2 or any(part in (".", "..") for part in parts):
        return ""
    return "/d/" + brainview.encode_path("/".join(parts))


def _body_value(body: str, key: str) -> str:
    for line in body.splitlines():
        match = re.match(rf"^\s*-\s*{re.escape(key)}\s*[：:]\s*(.+)$", line)
        if match:
            return match.group(1).strip()
    return ""


def _fields_of(detail: Mapping[str, object]) -> dict[str, str]:
    raw = detail.get("字段")
    if not isinstance(raw, Mapping):
        return {}
    return {str(key): _clean(value) for key, value in raw.items()}


def _load(home: Path) -> tuple[list[AccountRecord], list[VideoRecord]]:
    try:
        pages = brainview.list_pages(home, "duibiao")
    except brainview.BrainViewError:
        return [], []
    raw_accounts: list[tuple[str, dict[str, str], str]] = []
    raw_videos: list[tuple[str, dict[str, str]]] = []
    for record in pages:
        relpath = _clean(record.get("文件"))
        if not relpath:
            continue
        try:
            detail = brainview.read_page(home, "duibiao", relpath)
        except brainview.BrainViewError:
            continue
        fields = _fields_of(detail)
        if fields.get("占位") == "是":
            continue
        kind = fields.get("页面", "")
        name = relpath.rsplit("/", 1)[-1]
        if kind == "对标账号" or (not kind and name.startswith("账号-")):
            body = detail.get("正文")
            raw_accounts.append((relpath, fields, body if isinstance(body, str) else ""))
        elif kind == "对标视频" or (not kind and name.startswith("视频-")):
            raw_videos.append((relpath, fields))

    videos: list[VideoRecord] = []
    for relpath, fields in raw_videos:
        title = _clean(fields.get("标题")) or relpath.rsplit("/", 1)[-1].removesuffix(".md")
        author = _missing(fields.get("作者"))
        platform_key = _clean(fields.get("平台"))
        platform = _clean(fields.get("平台名")) or PLATFORM_LABELS.get(platform_key, platform_key or "未获取")
        link = _missing(fields.get("原视频链接") or fields.get("来源链接"))
        published = _missing(fields.get("发布日期"))
        published_iso = _iso_date(published)
        metrics_text: dict[str, str] = {}
        metrics_number: dict[str, str] = {}
        for key, label in VIDEO_METRICS:
            text = _missing(fields.get(label))
            metrics_text[key] = text
            metrics_number[key] = _metric_number(text)
        track = _missing(fields.get("赛道"))
        viewpoint = _missing(fields.get("核心观点"))
        opening = _missing(fields.get("开头第一句话"))
        quotes = _missing(fields.get("金句"))
        cases = _missing(fields.get("使用案例"))
        famous = _missing(fields.get("名人名言"))
        tags = _missing(fields.get("标签"))
        report = _artifact_href(fields.get("报告", ""))
        date_key = _clean(fields.get("拆解日期")) or _clean(fields.get("更新"))
        search = " ".join(
            [title, author, platform, link, track, viewpoint, opening, quotes, cases, famous, tags, metrics_text.get("plays", "")]
        ).lower()
        videos.append(
            VideoRecord(
                relpath=relpath,
                title=title,
                author=author,
                platform=platform,
                link=link,
                published=published,
                published_iso=published_iso,
                metrics_text=metrics_text,
                metrics_number=metrics_number,
                track=track,
                viewpoint=viewpoint,
                opening=opening,
                quotes=quotes,
                cases=cases,
                famous=famous,
                tags=tags,
                report=report,
                date_key=date_key,
                search=search,
            )
        )
    videos.sort(key=lambda item: (item.date_key, item.title), reverse=True)

    accounts: list[AccountRecord] = []
    for relpath, fields, body in raw_accounts:
        author = _missing(fields.get("作者"))
        platform_key = _clean(fields.get("平台"))
        platform = _clean(fields.get("平台名")) or PLATFORM_LABELS.get(platform_key, platform_key or "未获取")
        matching = [video for video in videos if _video_matches(video, author, platform_key, platform)]
        try:
            recorded = int(fields.get("拆解视频数", ""))
        except ValueError:
            recorded = 0
        count = len(matching) if matching else recorded
        recent = _clean(fields.get("最近拆解")) or max((video.date_key for video in matching), default="")
        positioning = _missing(fields.get("定位") or _body_value(body, "定位"))
        mainline = _missing(fields.get("内容主线") or _body_value(body, "内容主线"))
        hooks = _missing(fields.get("钩子习惯") or _body_value(body, "钩子习惯"))
        structure = _missing(fields.get("结构习惯") or _body_value(body, "结构习惯"))
        accounts.append(
            AccountRecord(
                relpath=relpath,
                author=author,
                platform=platform,
                count=count,
                recent=recent or "未获取",
                positioning=positioning,
                mainline=mainline,
                hooks=hooks,
                structure=structure,
            )
        )
    accounts.sort(key=lambda item: (item.recent, item.author), reverse=True)
    return accounts, videos


def _video_matches(video: VideoRecord, author: str, platform_key: str, platform: str) -> bool:
    if video.author != author:
        return False
    return not platform_key or video.platform == platform or video.platform == platform_key


def _shell(title: str, body: str, script: str = "") -> str:
    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_e(title)}</title>",
        f'<link rel="icon" href="{theme.logo_data_uri()}">',
        f"<style>{theme.css(False)}{brainview.STYLE}{CREATION_STYLE}</style>",
        "</head>",
        "<body>",
        body,
    ]
    if script:
        parts.append(f"<script>{script}</script>")
    parts += ["</body>", "</html>"]
    return "\n".join(parts) + "\n"


def menu_items(home: Path) -> list[dict[str, object]]:
    """创作台二级：有数据才出现（不摆空菜单）：对标账号、对标视频、选题、复盘、逐字稿。"""
    accounts, videos = _load(home)
    topics, _ = _load_topics(home)
    ledger, _ = _load_ledger(home)
    scripts, _ = _load_scripts(home)
    items: list[dict[str, object]] = []
    if accounts or videos:
        items.append(
            {
                "标题": "对标账号",
                "说明": f"{len(accounts)} 个账号",
                "地址": "/chuangzuotai/duibiao-zhanghao",
                "条数": len(accounts),
            }
        )
        items.append(
            {
                "标题": "对标视频",
                "说明": f"{len(videos)} 条视频",
                "地址": "/chuangzuotai/duibiao-shipin",
                "条数": len(videos),
            }
        )
    if topics:
        items.append(
            {
                "标题": "选题",
                "说明": f"{len(topics)} 条选题",
                "地址": "/chuangzuotai/xuanti",
                "条数": len(topics),
            }
        )
    if ledger:
        items.append(
            {
                "标题": "复盘",
                "说明": f"{len(ledger)} 条台账",
                "地址": "/chuangzuotai/fupan",
                "条数": len(ledger),
            }
        )
    if scripts:
        items.append(
            {
                "标题": "逐字稿",
                "说明": f"{len(scripts)} 份逐字稿",
                "地址": "/chuangzuotai/zhuizigao",
                "条数": len(scripts),
            }
        )
    return items


def render_accounts(home: Path) -> str:
    accounts, _ = _load(home)
    head = '<div class="head"><h1>对标账号</h1><span class="crumb">创作台</span></div>'
    if not accounts:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有对标账号</h2>'
            "<p>在对话里说「拆解这条视频」并贴链接，拆完会在这里出现。</p></div></div>"
        )
        return _shell("对标账号 · MMB 工作台", body)
    rows: list[str] = []
    for account in accounts:
        href = f"/brain/page/duibiao/{brainview.encode_path(account.relpath)}"
        rows.append(
            "<tr>"
            f'<td class="title"><a href="{_e(href)}">{_e(account.author)}</a></td>'
            f"<td>{_e(account.platform)}</td>"
            f"<td>{account.count}</td>"
            f"<td>{_e(account.recent)}</td>"
            f"<td>{_e(account.positioning)}</td>"
            f"<td>{_e(account.mainline)}</td>"
            f"<td>{_e(account.hooks)}<span class=\"sub\">{_e(account.structure)}</span></td>"
            "</tr>"
        )
    table = (
        '<div class="table-wrap account-table"><table><thead><tr>'
        "<th>作者</th><th>平台</th><th>拆解数</th><th>最近拆解</th><th>定位</th><th>内容主线</th><th>钩子与结构习惯</th>"
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(accounts)}</b> 个账号。</p>{table}</div>'
    )
    return _shell("对标账号 · MMB 工作台", body)


def _video_row(video: VideoRecord) -> str:
    title_html = _e(video.title)
    if video.report:
        title_html = f'<a href="{_e(video.report)}">{title_html}</a>'
    else:
        title_html = f"<span>{title_html}</span>"
    link_html = _e(video.link)
    if video.link.startswith(("http://", "https://")):
        link_html = f'<a href="{_e(video.link)}" target="_blank" rel="noopener" title="{_e(video.link)}">{_e(video.link)}</a>'
    published_html = _e(video.published)
    if video.published_iso:
        ago = f'<span class="ago" data-date="{_e(video.published_iso)}"></span>'
        published_html = f'<span class="date-main">{_e(video.published)}</span>{ago}'
    cells = [
        f'<td class="title">{title_html}<span class="sub">{_e(video.platform)}</span></td>',
        f'<td class="link">{link_html}</td>',
        f'<td class="author">{_e(video.author)}</td>',
        f'<td class="num">{_e(video.metrics_text["likes"])}</td>',
        f'<td class="num">{_e(video.metrics_text["collects"])}</td>',
        f'<td class="num">{_e(video.metrics_text["shares"])}</td>',
        f'<td class="num">{_e(video.metrics_text["comments"])}</td>',
        f'<td class="date">{published_html}</td>',
        f"<td>{_e(video.track)}</td>",
        f"<td>{_e(video.viewpoint)}</td>",
        f"<td>{_e(video.opening)}</td>",
        f'<td class="cell-wrap">{_e(video.quotes)}</td>',
        f'<td class="cell-wrap">{_e(video.cases)}</td>',
        f'<td class="cell-wrap">{_e(video.famous)}</td>',
        f"<td>{_e(video.tags)}</td>",
    ]
    attrs = {
        "data-href": video.report,
        "data-search": video.search,
        "data-title": video.title,
        "data-link": video.link,
        "data-author": video.author,
        "data-likes": video.metrics_number["likes"],
        "data-collects": video.metrics_number["collects"],
        "data-shares": video.metrics_number["shares"],
        "data-comments": video.metrics_number["comments"],
        "data-plays": video.metrics_number["plays"],
        "data-published": video.published_iso,
        "data-track": video.track,
        "data-viewpoint": video.viewpoint,
        "data-opening": video.opening,
        "data-quotes": video.quotes,
        "data-cases": video.cases,
        "data-famous": video.famous,
        "data-tags": video.tags,
    }
    attr_text = " ".join(f'{name}="{_e(value)}"' for name, value in attrs.items())
    css = "row-link" if video.report else ""
    return f'<tr class="{css}" tabindex="0" {attr_text}>{"".join(cells)}</tr>'


def render_videos(home: Path) -> str:
    _, videos = _load(home)
    head = '<div class="head"><h1>对标视频</h1><span class="crumb">创作台</span></div>'
    if not videos:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有拆解过对标视频</h2>'
            "<p>在对话里说「拆解这条视频」并贴链接，拆完会在这里出现。</p></div></div>"
        )
        return _shell("对标视频 · MMB 工作台", body)
    headers = [
        '<th data-key="title" data-kind="text">视频标题<span class="arrow"></span></th>',
        '<th data-key="link" data-kind="text">对标视频链接<span class="arrow"></span></th>',
        '<th data-key="author" data-kind="text">作者<span class="arrow"></span></th>',
        '<th data-key="likes" data-kind="num">点赞<span class="arrow"></span></th>',
        '<th data-key="collects" data-kind="num">收藏<span class="arrow"></span></th>',
        '<th data-key="shares" data-kind="num">转发<span class="arrow"></span></th>',
        '<th data-key="comments" data-kind="num">评论<span class="arrow"></span></th>',
        '<th data-key="published" data-kind="date">发布日期<span class="arrow"></span></th>',
        '<th data-key="track" data-kind="text">赛道<span class="arrow"></span></th>',
        '<th data-key="viewpoint" data-kind="text">核心观点<span class="arrow"></span></th>',
        '<th data-key="opening" data-kind="text">开头第一句话<span class="arrow"></span></th>',
        '<th data-key="quotes" data-kind="text">金句<span class="arrow"></span></th>',
        '<th data-key="cases" data-kind="text">使用案例<span class="arrow"></span></th>',
        '<th data-key="famous" data-kind="text">名人名言<span class="arrow"></span></th>',
        '<th data-key="tags" data-kind="text">标签<span class="arrow"></span></th>',
    ]
    metric_inputs: list[str] = []
    for key, label in VIDEO_METRICS:
        metric_inputs.append(
            f'<label>{_e(label)}'
            f'<input id="min-{key}" type="number" min="0" placeholder="最小" aria-label="{_e(label)}最小值">'
            "–"
            f'<input id="max-{key}" type="number" min="0" placeholder="最大" aria-label="{_e(label)}最大值">'
            "</label>"
        )
    table = (
        '<div class="table-wrap creation-table"><table><thead><tr>'
        + "".join(headers)
        + '</tr></thead><tbody id="rows">'
        + "".join(_video_row(video) for video in videos)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(videos)}</b> 条视频，当前显示 <b id="shown-count">{len(videos)}</b> 条。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools">'
        '<input id="q" type="search" placeholder="搜索标题、作者、核心观点、金句或标签" aria-label="搜索对标视频">'
        f'<div class="metric-filters">{"".join(metric_inputs)}</div>'
        "</div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的视频。</p>'
        "</div>"
    )
    return _shell("对标视频 · MMB 工作台", body, VIDEO_SCRIPT)


TOPIC_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#topic-rows tr"));
  var q = document.getElementById("search");
  var status = document.getElementById("status-filter");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  function applyTopicFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var wanted = status ? String(status.value || "") : "";
    var visible = 0;
    rows.forEach(function (row) {
      var hay = String(row.getAttribute("data-search") || "").toLowerCase();
      var ok = (!needle || hay.indexOf(needle) >= 0) && (!wanted || row.getAttribute("data-status") === wanted);
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }
  if (q) { q.addEventListener("input", applyTopicFilters); }
  if (status) { status.addEventListener("change", applyTopicFilters); }
})();
"""

SCRIPT_SCRIPT = """(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll("#script-rows tr"));
  var q = document.getElementById("search");
  var empty = document.getElementById("empty");
  var shown = document.getElementById("shown-count");
  function applyScriptFilters() {
    var needle = q ? String(q.value || "").trim().toLowerCase() : "";
    var visible = 0;
    rows.forEach(function (row) {
      var hay = String(row.getAttribute("data-search") || "").toLowerCase();
      var ok = !needle || hay.indexOf(needle) >= 0;
      row.style.display = ok ? "" : "none";
      if (ok) { visible += 1; }
    });
    if (shown) { shown.textContent = String(visible); }
    if (empty) { empty.style.display = visible === 0 ? "" : "none"; }
  }
  if (q) { q.addEventListener("input", applyScriptFilters); }
})();
"""


@dataclass(frozen=True)
class TopicRow:
    serial: str
    title: str
    status: str
    track: str
    angle: str
    reason: str
    references: tuple[tuple[str, str], ...]
    title_href: str
    project_title: str
    project_href: str
    list_href: str
    date: str
    search: str


@dataclass(frozen=True)
class ScriptVersionRow:
    version: int
    label: str
    href: str


@dataclass(frozen=True)
class ScriptRow:
    serial: str
    title: str
    date: str
    project_title: str
    project_href: str
    versions: tuple[ScriptVersionRow, ...]
    title_href: str
    search: str


def _project_maps(home: Path) -> tuple[dict[str, xiangmu.Project], dict[str, xiangmu.Project]]:
    try:
        projects = xiangmu.find(home)
    except (xiangmu.XiangmuError, OSError):
        return {}, {}
    by_serial = {project.serial: project for project in projects}
    by_topic: dict[str, xiangmu.Project] = {}
    for project in projects:
        if project.topic:
            raw = project.topic.strip()
            matched = re.search(r"xuanti/([^/]+)\.md$", raw)
            key = matched.group(1) if matched else raw.removesuffix(".md")
            if not re.fullmatch(r"\d+", key):
                digits = re.findall(r"\d+", key)
                if len(digits) == 1:
                    key = digits[0]
            if key:
                by_topic.setdefault(key, project)
        for link in project.links:
            matched = re.search(r"xuanti/([^/]+)\.md$", link)
            if matched:
                by_topic.setdefault(matched.group(1), project)
    return by_serial, by_topic


def _topic_list_href(home: Path) -> str:
    root = deliverable.folder(home) / xuanti.SKILL
    if not root.is_dir():
        return ""
    best_version = 0
    best_href = ""
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != xuanti.KIND or data.get("skill") != xuanti.SKILL:
            continue
        version = data.get("版本")
        entry = data.get("入口文件")
        serial = data.get("编号")
        if not isinstance(version, int) or not isinstance(entry, str) or not isinstance(serial, str):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        if version > best_version:
            best_version = version
            best_href = f"/d/{xuanti.SKILL}/{manifest_path.parent.name}/{entry}"
    return best_href


def _reference_href(reference: xuanti.Reference) -> str:
    if reference.report:
        href = _artifact_href(reference.report)
        if href:
            return href
    page = reference.page
    if page.startswith("brain/"):
        page = page[len("brain/") :]
    if page.startswith("duibiao/"):
        return f"/brain/page/duibiao/{brainview.encode_path(page[len('duibiao/') :])}"
    return ""


def _load_topics(home: Path) -> tuple[list[TopicRow], str]:
    try:
        topics = xuanti.load_topics(home)
    except (xuanti.XuantiError, OSError):
        topics = ()
    by_serial, by_topic = _project_maps(home)
    list_href = _topic_list_href(home)
    rows: list[TopicRow] = []
    for topic in topics:
        field_project = brain.read_field(topic.path, "项目") or ""
        project = by_serial.get(field_project) or by_topic.get(topic.serial)
        project_title = project.title if project is not None else ""
        project_href = f"/projects/{project.serial}" if project is not None else ""
        references: list[tuple[str, str]] = []
        for reference in topic.references:
            label = reference.title or reference.file_name
            references.append((label, _reference_href(reference)))
        brain_href = f"/brain/page/xuanti/{brainview.encode_path(topic.serial + '.md')}"
        title_href = project_href or list_href or brain_href
        search = " ".join(
            [topic.title, topic.angle, topic.reason, topic.track, topic.status, project_title, *[label for label, _ in references]]
        ).lower()
        rows.append(
            TopicRow(
                serial=topic.serial,
                title=topic.title,
                status=topic.status,
                track=topic.track,
                angle=topic.angle,
                reason=topic.reason,
                references=tuple(references),
                title_href=title_href,
                project_title=project_title,
                project_href=project_href,
                list_href=list_href,
                date=topic.date or topic.updated,
                search=search,
            )
        )
    rows.sort(key=lambda item: (int(item.serial) if item.serial.isdigit() else 0, item.serial))
    return rows, list_href


def _script_deliverables(home: Path) -> dict[tuple[str, int], tuple[str, str]]:
    root = deliverable.folder(home) / zhuizigao.SKILL
    if not root.is_dir():
        return {}
    found: dict[tuple[str, int], tuple[str, str]] = {}
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != "逐字稿":
            continue
        serial = data.get("编号")
        version = data.get("版本")
        entry = data.get("入口文件")
        if not isinstance(serial, str) or not isinstance(version, int) or not isinstance(entry, str):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        raw_project = data.get("项目")
        project = raw_project if isinstance(raw_project, str) else ""
        found[(serial, version)] = (f"/d/{zhuizigao.SKILL}/{manifest_path.parent.name}/{entry}", project)
    return found


def _load_scripts(home: Path) -> tuple[list[ScriptRow], str]:
    try:
        found = zhuizigao.versions(brain.folder(home))
    except OSError:
        found = {}
    deliverables = _script_deliverables(home)
    by_serial, by_topic = _project_maps(home)
    rows: list[ScriptRow] = []
    for serial in sorted(found, key=lambda item: int(item) if item.isdigit() else 0):
        versions = sorted(found[serial], key=lambda item: item[0])
        if not versions:
            continue
        latest_version, latest_path = versions[-1]
        title = brain.read_field(latest_path, "标题") or latest_path.stem
        date = brain.read_field(latest_path, "更新") or brain.read_field(latest_path, "日期") or ""
        project_serial = brain.read_field(latest_path, "项目") or deliverables.get((serial, latest_version), ("", ""))[1]
        project = by_serial.get(project_serial)
        if project is None:
            topic_ref = brain.read_field(latest_path, "关联选题") or ""
            matched = re.search(r"xuanti/([^/]+)\.md$", topic_ref)
            topic_serial = matched.group(1) if matched else topic_ref.removesuffix(".md")
            if topic_serial:
                project = by_topic.get(topic_serial)
        project_title = project.title if project is not None else ""
        project_href = f"/projects/{project.serial}" if project is not None else ""
        version_rows: list[ScriptVersionRow] = []
        titles: list[str] = []
        for version, path in versions:
            href = deliverables.get((serial, version), ("", ""))[0]
            if not href:
                domain = path.parent.name
                href = f"/brain/page/{brainview.encode_path(domain)}/{brainview.encode_path(path.name)}"
            version_rows.append(ScriptVersionRow(version=version, label=f"第 {version} 版", href=href))
            titles.append(brain.read_field(path, "标题") or "")
        latest_href = version_rows[-1].href
        search = " ".join([serial, title, project_title, *titles, *[row.label for row in version_rows]]).lower()
        rows.append(
            ScriptRow(
                serial=serial,
                title=title,
                date=date,
                project_title=project_title,
                project_href=project_href,
                versions=tuple(version_rows),
                title_href=latest_href,
                search=search,
            )
        )
    return rows, ""


def _status_class(status: str) -> str:
    return {"待定": "s-draft", "采纳": "s-adopt", "已拍": "s-shot", "否决": "s-reject"}.get(status, "s-draft")


def render_topics(home: Path) -> str:
    rows, _ = _load_topics(home)
    head = '<div class="head"><h1>选题</h1><span class="crumb">创作台</span></div>'
    if not rows:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有选题</h2>'
            "<p>在对话里说「给我几个选题」并告诉我你的账号定位，这里就会出现候选选题。</p></div></div>"
        )
        return _shell("选题 · MMB 工作台", body)
    options = ['<option value="">全部</option>'] + [
        f'<option value="{_e(state)}">{_e(state)}</option>' for state in xuanti.STATES
    ]
    table_rows: list[str] = []
    for row in rows:
        references_html = (
            '<div class="ref-list">'
            + "".join(
                (
                    f'<a class="ref-link" href="{_e(href)}">{_e(label)}</a>'
                    if href
                    else f"<span>{_e(label)}</span>"
                )
                for label, href in row.references
            )
            + "</div>"
            if row.references
            else "未获取"
        )
        project_html = (
            f'<a class="plain-link" href="{_e(row.project_href)}">{_e(row.project_title)}</a>'
            if row.project_href
            else "还没有项目"
        )
        list_html = (
            f'<a class="plain-link" href="{_e(row.list_href)}">打开选题清单</a>'
            if row.list_href
            else "还没有生成"
        )
        table_rows.append(
            f'<tr data-status="{_e(row.status)}" data-search="{_e(row.search)}">'
            f'<td class="num">{_e(row.serial)}</td>'
            f'<td class="title"><a href="{_e(row.title_href)}">{_e(row.title)}</a></td>'
            f'<td><span class="status-pill {_status_class(row.status)}">{_e(row.status)}</span></td>'
            f'<td class="nowrap">{_e(row.track or "未获取")}</td>'
            f'<td class="wrap-text">{_e(row.angle)}<span class="sub">{_e(row.reason)}</span></td>'
            f"<td>{references_html}</td>"
            f"<td>{project_html}</td>"
            f"<td>{list_html}</td>"
            f'<td class="nowrap">{_e(row.date or "未获取")}</td>'
            "</tr>"
        )
    table = (
        '<div class="table-wrap creation-list creation-list-topics"><table><thead><tr>'
        "<th>编号</th><th>标题</th><th>状态</th><th>赛道</th><th>角度与理由</th><th>参考对标</th>"
        "<th>项目</th><th>选题清单</th><th>日期</th>"
        '</tr></thead><tbody id="topic-rows">'
        + "".join(table_rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(rows)}</b> 条选题，当前显示 <b id="shown-count">{len(rows)}</b> 条。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools"><div class="inline-filters">'
        f'<label>状态 <select id="status-filter" aria-label="按状态筛选">{"".join(options)}</select></label>'
        '<label>搜索 <input id="search" type="search" placeholder="搜索标题、角度、理由或赛道" aria-label="搜索选题"></label>'
        "</div></div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的选题。</p>'
        "</div>"
    )
    return _shell("选题 · MMB 工作台", body, TOPIC_SCRIPT)


def render_scripts(home: Path) -> str:
    rows, _ = _load_scripts(home)
    head = '<div class="head"><h1>逐字稿</h1><span class="crumb">创作台</span></div>'
    if not rows:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有逐字稿</h2>'
            "<p>在对话里说「写一条逐字稿」并给我选题，这里就会把写过的稿子攒起来。</p></div></div>"
        )
        return _shell("逐字稿 · MMB 工作台", body)
    table_rows: list[str] = []
    for row in rows:
        project_html = (
            f'<a class="plain-link" href="{_e(row.project_href)}">{_e(row.project_title)}</a>'
            if row.project_href
            else "还没有项目"
        )
        versions_html = '<div class="ver-links">' + "".join(
            f'<a class="ver-link" href="{_e(version.href)}">{_e(version.label)}</a>' for version in row.versions
        ) + "</div>"
        table_rows.append(
            f'<tr data-search="{_e(row.search)}">'
            f'<td class="num">{_e(row.serial)}</td>'
            f'<td class="title"><a href="{_e(row.title_href)}">{_e(row.title)}</a></td>'
            f'<td class="nowrap">{_e(row.date or "未获取")}</td>'
            f"<td>{project_html}</td>"
            f'<td class="num">{len(row.versions)}</td>'
            f"<td>{versions_html}</td>"
            "</tr>"
        )
    table = (
        '<div class="table-wrap creation-list creation-list-scripts"><table><thead><tr>'
        "<th>稿号</th><th>标题</th><th>日期</th><th>项目</th><th>版本数</th><th>版本</th>"
        '</tr></thead><tbody id="script-rows">'
        + "".join(table_rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(rows)}</b> 份逐字稿，当前显示 <b id="shown-count">{len(rows)}</b> 份。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools"><div class="inline-filters">'
        '<label>搜索 <input id="search" type="search" placeholder="搜索标题、项目或稿号" aria-label="搜索逐字稿"></label>'
        "</div></div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的逐字稿。</p>'
        "</div>"
    )
    return _shell("逐字稿 · MMB 工作台", body, SCRIPT_SCRIPT)


LEDGER_METRICS: tuple[tuple[str, str], ...] = (
    ("plays", "播放"),
    ("likes", "点赞"),
    ("collects", "收藏"),
    ("shares", "转发"),
    ("comments", "评论"),
    ("ratio", "赞藏比"),
)

LEDGER_TAG_SCRIPT = """(function () {
  var body = document.getElementById("rows");
  if (!body) { return; }
  function chipsFor(tags) {
    var box = document.createElement("div");
    box.className = "tag-chips";
    if (!tags.length) {
      var quiet = document.createElement("span");
      quiet.className = "quiet";
      quiet.textContent = "未标注";
      box.appendChild(quiet);
      return box;
    }
    tags.forEach(function (tag) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "tag-chip";
      button.setAttribute("data-tag", tag);
      button.textContent = tag;
      box.appendChild(button);
    });
    return box;
  }
  function openForm(cell) {
    var form = cell.querySelector(".tag-form");
    var input = cell.querySelector(".tag-input");
    var msg = cell.querySelector(".tag-msg");
    if (!form || !input) { return; }
    var tags = String(cell.getAttribute("data-tags") || "").split(/[,，、|]/).map(function (part) {
      return part.trim();
    }).filter(Boolean);
    input.value = tags.join("，");
    form.hidden = false;
    if (msg) { msg.textContent = ""; }
    input.focus();
  }
  body.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) { return; }
    var edit = target.closest(".tag-chip, .tag-edit");
    if (edit) {
      var cell = edit.closest(".tag-cell");
      if (cell) { openForm(cell); }
      return;
    }
    var cancel = target.closest(".tag-cancel");
    if (cancel) {
      var form = cancel.closest(".tag-form");
      if (form) { form.hidden = true; }
    }
  });
  body.addEventListener("submit", function (event) {
    var form = event.target;
    if (!form || !form.classList || !form.classList.contains("tag-form")) { return; }
    event.preventDefault();
    var cell = form.closest(".tag-cell");
    var input = form.querySelector(".tag-input");
    var msg = cell ? cell.querySelector(".tag-msg") : null;
    if (!cell || !input) { return; }
    var serial = String(cell.getAttribute("data-serial") || "");
    var tags = String(input.value || "").split(/[,，、|]/).map(function (part) {
      return part.trim();
    }).filter(Boolean);
    var unique = [];
    tags.forEach(function (tag) { if (unique.indexOf(tag) < 0) { unique.push(tag); } });
    if (msg) { msg.textContent = "正在保存……"; }
    fetch("/api/fupan/tags", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({"记录": serial, "标签": unique})
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok || !data.ok) {
          throw new Error(data["错误"] || "保存没有成功，请再试一次。");
        }
        return data;
      });
    }).then(function (data) {
      var saved = Array.isArray(data["标签"]) ? data["标签"] : unique;
      var row = cell.closest("tr");
      var oldChips = cell.querySelector(".tag-chips");
      if (oldChips) { cell.replaceChild(chipsFor(saved), oldChips); }
      cell.setAttribute("data-tags", saved.join(" "));
      if (row) { row.setAttribute("data-tags", saved.join(" ")); }
      form.hidden = true;
      if (msg) { msg.textContent = "已保存"; }
    }).catch(function (error) {
      if (msg) { msg.textContent = error && error.message ? error.message : "保存没有成功，请再试一次。"; }
    });
  });
})();
"""


@dataclass(frozen=True)
class LedgerRow:
    serial: str
    relpath: str
    title: str
    platform: str
    link: str
    published: str
    metrics_text: dict[str, str]
    metrics_number: dict[str, str]
    ratio: str
    ratio_number: str
    peer: str
    tags: tuple[str, ...]
    day1: str
    day3: str
    review_status: str
    report_href: str
    brain_href: str
    search: str


def _report_hrefs(home: Path) -> dict[str, str]:
    root = deliverable.folder(home) / "mmb-baogao"
    if not root.is_dir():
        return {}
    best: dict[str, tuple[int, str]] = {}
    for manifest_path in root.glob("*/manifest.json"):
        try:
            data = deliverable.read_manifest(manifest_path)
        except (deliverable.DeliverableError, OSError):
            continue
        if data.get("类型") != "报告":
            continue
        version = data.get("版本")
        serial = data.get("编号")
        entry = data.get("入口文件")
        pages = data.get("大脑页面")
        if not isinstance(version, int) or not isinstance(serial, str) or not isinstance(entry, str):
            continue
        if not isinstance(pages, list):
            continue
        if manifest_path.parent.name != f"{serial}-v{version}":
            continue
        if not (manifest_path.parent / entry).is_file():
            continue
        target = f"brain/shipin/{serial}.md"
        if target not in [str(page) for page in pages]:
            continue
        href = f"/d/mmb-baogao/{manifest_path.parent.name}/{entry}"
        current = best.get(serial)
        if current is None or version > current[0]:
            best[serial] = (version, href)
    return {serial: href for serial, (_, href) in best.items()}


def _ledger_tags(path: Path, fields: Mapping[str, str]) -> tuple[str, ...]:
    tags = tuple(brain.read_list(path, "标签"))
    if tags:
        return tags
    raw = _clean(fields.get("标签"))
    if raw and raw != "未获取":
        return tuple(part.strip() for part in re.split(r"[、,，;；|]", raw) if part.strip())
    return ()


def _load_ledger(home: Path) -> tuple[list[LedgerRow], str]:
    try:
        pages = brainview.list_pages(home, "shipin")
    except brainview.BrainViewError:
        return [], ""
    reports = _report_hrefs(home)
    rows: list[LedgerRow] = []
    ledger_keys = ("播放量", "点赞量", "收藏量", "转发量", "评论量", "发布日期", "点赞收藏比", "同类对比", "取数日期")
    for record in pages:
        relpath = _clean(record.get("文件"))
        if not relpath:
            continue
        try:
            detail = brainview.read_page(home, "shipin", relpath)
        except brainview.BrainViewError:
            continue
        fields = _fields_of(detail)
        if fields.get("占位") == "是":
            continue
        if not any(key in fields for key in ledger_keys):
            continue
        path = brain.folder(home) / "shipin" / relpath
        serial = path.stem
        title = _clean(fields.get("标题")) or _clean(record.get("标题")) or serial
        platform = _missing(fields.get("平台"))
        link = _missing(fields.get("发布链接"))
        published = _missing(fields.get("发布日期"))
        metrics_text: dict[str, str] = {}
        metrics_number: dict[str, str] = {}
        for key, label in (("plays", "播放量"), ("likes", "点赞量"), ("collects", "收藏量"), ("shares", "转发量"), ("comments", "评论量")):
            raw = _missing(fields.get(label))
            metrics_text[key] = raw
            metrics_number[key] = "" if raw == "未获取" else _metric_number(raw)
        ratio = _clean(fields.get("点赞收藏比"))
        if not ratio:
            ratio = fupan.like_collect_ratio(fields.get("点赞量", ""), fields.get("收藏量", ""))
        ratio_number = "" if ratio in ("未获取", "数据不足") else _metric_number(ratio)
        peer = _missing(fields.get("同类对比"))
        tags = _ledger_tags(path, fields)
        day1 = _missing(fields.get("首日要点"))
        day3 = _missing(fields.get("三日要点"))
        report_href = reports.get(serial, "")
        brain_href = f"/brain/page/shipin/{brainview.encode_path(relpath)}"
        review_status = "已出报告" if report_href else "待出报告"
        search = " ".join(
            [
                serial,
                title,
                platform,
                link,
                peer,
                " ".join(tags),
                day1,
                day3,
                _clean(fields.get("数据来源")),
            ]
        ).lower()
        rows.append(
            LedgerRow(
                serial=serial,
                relpath=relpath,
                title=title,
                platform=platform,
                link=link,
                published=published,
                metrics_text=metrics_text,
                metrics_number=metrics_number,
                ratio=ratio,
                ratio_number=ratio_number,
                peer=peer,
                tags=tags,
                day1=day1,
                day3=day3,
                review_status=review_status,
                report_href=report_href,
                brain_href=brain_href,
                search=search,
            )
        )
    rows.sort(key=lambda item: (int(item.serial) if item.serial.isdigit() else 0, item.serial))
    return rows, ""


def _ledger_row_html(row: LedgerRow) -> str:
    title_href = row.report_href or row.brain_href
    title_html = f'<a href="{_e(title_href)}">{_e(row.title)}</a>'
    link_html = _e(row.link)
    if row.link.startswith(("http://", "https://")):
        link_html = (
            f'<a href="{_e(row.link)}" target="_blank" rel="noopener" '
            f'title="{_e(row.link)}">{_e(row.link)}</a>'
        )
    chips = "".join(
        f'<button type="button" class="tag-chip" data-tag="{_e(tag)}">{_e(tag)}</button>' for tag in row.tags
    )
    if not chips:
        chips = '<span class="quiet">未标注</span>'
    tags_joined = "、".join(row.tags)
    tags_input = "，".join(row.tags)
    status_class = "s-adopt" if row.report_href else "s-draft"
    cells = [
        f'<td class="title">{title_html}<span class="sub">{_e(row.platform)} · {_e(row.published)}</span></td>',
        f'<td class="link">{link_html}</td>',
        f'<td class="num">{_e(row.metrics_text["plays"])}</td>',
        f'<td class="num">{_e(row.metrics_text["likes"])}</td>',
        f'<td class="num">{_e(row.metrics_text["collects"])}</td>',
        f'<td class="num">{_e(row.metrics_text["shares"])}</td>',
        f'<td class="num">{_e(row.metrics_text["comments"])}</td>',
        f'<td class="num">{_e(row.ratio)}</td>',
        f'<td class="peer peer-cell">{_e(row.peer)}</td>',
        (
            f'<td class="tag-cell" data-serial="{_e(row.serial)}" data-tags="{_e(tags_joined)}">'
            f'<div class="tag-chips">{chips}</div>'
            '<button type="button" class="tag-edit" aria-label="修改标签">修改标签</button>'
            '<form class="tag-form" hidden>'
            f'<input class="tag-input" type="text" value="{_e(tags_input)}" aria-label="标签，用逗号分隔">'
            '<button type="submit" class="tag-save">保存</button>'
            '<button type="button" class="tag-cancel">取消</button>'
            "</form>"
            '<span class="tag-msg" role="status"></span>'
            "</td>"
        ),
        (
            f'<td class="day-cell">首日：{_e(row.day1)}'
            f'<span class="sub">三日：{_e(row.day3)}</span></td>'
        ),
        f'<td><span class="status-pill {status_class}">{_e(row.review_status)}</span></td>',
    ]
    attrs = {
        "data-href": title_href,
        "data-search": row.search,
        "data-title": row.title,
        "data-link": row.link,
        "data-tags": tags_joined,
        "data-peer": row.peer,
        "data-day": f"{row.day1} {row.day3}",
        "data-plays": row.metrics_number["plays"],
        "data-likes": row.metrics_number["likes"],
        "data-collects": row.metrics_number["collects"],
        "data-shares": row.metrics_number["shares"],
        "data-comments": row.metrics_number["comments"],
        "data-ratio": row.ratio_number,
        "data-status": row.review_status,
    }
    attr_text = " ".join(f'{name}="{_e(value)}"' for name, value in attrs.items())
    return f'<tr class="row-link" tabindex="0" {attr_text}>{"".join(cells)}</tr>'


def render_fupan(home: Path) -> str:
    rows, _ = _load_ledger(home)
    head = '<div class="head"><h1>复盘台账</h1><span class="crumb">创作台</span></div>'
    if not rows:
        body = (
            f'<div class="wrap creation">{head}'
            '<div class="empty-state"><h2>还没有复盘台账</h2>'
            "<p>在对话里说「刷新复盘」，把账号里的作品数据一次读进来，这里就会出现台账。</p></div></div>"
        )
        return _shell("复盘台账 · MMB 工作台", body)
    headers = [
        '<th data-key="title" data-kind="text">视频标题<span class="arrow"></span></th>',
        '<th data-key="link" data-kind="text">链接<span class="arrow"></span></th>',
        '<th data-key="plays" data-kind="num">播放<span class="arrow"></span></th>',
        '<th data-key="likes" data-kind="num">点赞<span class="arrow"></span></th>',
        '<th data-key="collects" data-kind="num">收藏<span class="arrow"></span></th>',
        '<th data-key="shares" data-kind="num">转发<span class="arrow"></span></th>',
        '<th data-key="comments" data-kind="num">评论<span class="arrow"></span></th>',
        '<th data-key="ratio" data-kind="num">点赞收藏比<span class="arrow"></span></th>',
        '<th data-key="peer" data-kind="text">同类对比<span class="arrow"></span></th>',
        '<th data-key="tags" data-kind="text">标签<span class="arrow"></span></th>',
        '<th data-key="day" data-kind="text">首日/三日要点<span class="arrow"></span></th>',
        '<th data-key="status" data-kind="text">复盘状态<span class="arrow"></span></th>',
    ]
    metric_inputs: list[str] = []
    for key, label in LEDGER_METRICS:
        metric_inputs.append(
            f'<label>{_e(label)}'
            f'<input id="min-{key}" type="number" min="0" placeholder="最小" aria-label="{_e(label)}最小值">'
            "–"
            f'<input id="max-{key}" type="number" min="0" placeholder="最大" aria-label="{_e(label)}最大值">'
            "</label>"
        )
    table = (
        '<div class="table-wrap creation-table ledger-table"><table><thead><tr>'
        + "".join(headers)
        + '</tr></thead><tbody id="rows">'
        + "".join(_ledger_row_html(row) for row in rows)
        + "</tbody></table></div>"
    )
    body = (
        f'<div class="wrap creation">{head}'
        f'<p class="stats">共 <b>{len(rows)}</b> 条作品，当前显示 <b id="shown-count">{len(rows)}</b> 条。<span class="scroll-hint">左右滑动表格，可查看全部列。</span></p>'
        '<div class="tools creation-tools">'
        '<input id="q" type="search" placeholder="搜索标题、标签、同类对比或要点" aria-label="搜索复盘台账">'
        f'<div class="metric-filters">{"".join(metric_inputs)}</div>'
        "</div>"
        f"{table}"
        '<p class="empty" id="empty" style="display:none">没有符合条件的视频。</p>'
        "</div>"
    )
    return _shell("复盘台账 · MMB 工作台", body, VIDEO_SCRIPT + LEDGER_TAG_SCRIPT)
