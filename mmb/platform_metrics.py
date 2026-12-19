"""补采视频的公开互动数据与发布日期，并同步进拆解报告模型。

下载器优先保证拿到媒体；这里在拆解工程建立时做一轮独立的公开页面补采：

- 抖音：移动分享页内含点赞、评论、转发、收藏和创建时间；
- 视频号：公开预览页渲染后显示发布日期与四项互动数字；
- 小红书：优先读取 xhs-downloader 的本地采集记录；缺失日期可由笔记 ID
  前 8 位十六进制时间戳还原（该编码规则已经在独立笔记上核对）。

所有采集都是 best effort：拿不到就保留缺失，不估算，也不阻止拆解继续。
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any


MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 "
    "Mobile/15E148 Safari/604.1"
)

METRIC_LABELS = {
    "likes": "点赞",
    "collects": "收藏",
    "shares": "转发",
    "comments": "评论",
}

_METRIC_ALIASES = {
    "likes": ("likes", "like", "like_count", "digg_count", "点赞", "点赞数", "赞"),
    "collects": ("collects", "collect", "collect_count", "favorite_count", "favorites", "收藏", "收藏数"),
    "shares": ("shares", "share", "share_count", "repost_count", "转发", "转发数", "分享"),
    "comments": ("comments", "comment", "comment_count", "评论", "评论数"),
}


class EnrichmentError(RuntimeError):
    """公开数据补采没有成功；调用方可以保留原始缺失状态。"""


@dataclass(frozen=True)
class Snapshot:
    published_at: str = ""
    metrics: Mapping[str, object] | None = None
    source: str = ""
    captured_at: str = ""


def _today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _normal_key(value: object) -> str:
    return re.sub(r"[\s_\-]+", "", str(value).strip().lower())


def _metric_map(raw: object) -> dict[str, object]:
    if not isinstance(raw, Mapping):
        return {}
    lookup = {_normal_key(alias): canonical for canonical, aliases in _METRIC_ALIASES.items() for alias in aliases}
    found: dict[str, object] = {}
    for key, value in raw.items():
        canonical = lookup.get(_normal_key(key))
        if canonical is None or value is None or isinstance(value, bool):
            continue
        if isinstance(value, str) and not value.strip().strip("-—未获取未知暂无"):
            continue
        found[canonical] = value
    return found


def _is_missing(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str):
        return False
    return value.strip() in ("", "未获取", "未知", "-", "—", "暂无")


def _date_from_timestamp(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def parse_douyin_share_html(text: str, content_id: str = "") -> Snapshot:
    """解析抖音移动分享页中公开的作品字段。"""
    if content_id and content_id not in text:
        raise EnrichmentError("抖音公开分享页没有包含目标作品 ID，可能被验证页拦截。")
    fields = {
        "digg_count": "likes",
        "comment_count": "comments",
        "share_count": "shares",
        "collect_count": "collects",
    }
    values: dict[str, object] = {}
    for raw_name, canonical in fields.items():
        match = re.search(rf'"{raw_name}"\s*:\s*(\d+)', text)
        if not match:
            raise EnrichmentError(f"抖音公开分享页缺少 {raw_name}。")
        values[canonical] = int(match.group(1))
    created = re.search(r'"create_time"\s*:\s*(\d+)', text)
    if not created:
        raise EnrichmentError("抖音公开分享页缺少 create_time。")
    return Snapshot(
        published_at=_date_from_timestamp(int(created.group(1))),
        metrics=values,
        source="抖音公开分享页",
        captured_at=_today(),
    )


def fetch_douyin(content_id: str, *, timeout: int = 25) -> Snapshot:
    url = f"https://www.iesdouyin.com/share/video/{content_id}/"
    request = urllib.request.Request(url, headers={"User-Agent": MOBILE_UA})
    try:
        text = urllib.request.urlopen(request, timeout=timeout).read().decode("utf-8", "ignore")
    except Exception as exc:  # noqa: BLE001
        raise EnrichmentError(f"抖音公开分享页读取失败：{exc}") from exc
    return parse_douyin_share_html(text, content_id)


class _VisibleText(HTMLParser):
    """只收页面正文；脚本、样式、隐藏模板不进入指标解析。"""

    skip_tags = {"script", "style", "noscript", "template", "svg"}

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.skip_tags:
            self.depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in self.skip_tags and self.depth:
            self.depth -= 1

    def handle_data(self, data: str) -> None:
        if not self.depth:
            cleaned = " ".join(data.split())
            if cleaned:
                self.parts.append(cleaned)


def parse_wechat_preview_dom(html: str) -> Snapshot:
    """从视频号公开预览页的渲染 DOM 读取日期和四项互动。

    页面图标顺序稳定为：点赞、转发、收藏、评论。这里依赖渲染后的可见文本，
    不读取登录态、不操作微信客户端。
    """
    parser = _VisibleText()
    parser.feed(html)
    lines = [line.strip() for line in parser.parts if line.strip()]
    date_index = -1
    published = ""
    for index, line in enumerate(lines):
        match = re.search(r"(\d{4})年(\d{1,2})月(\d{1,2})日", line)
        if match:
            date_index = index
            published = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
            break
    if not published:
        raise EnrichmentError("视频号公开预览页没有发布日期。")
    stop = len(lines)
    for index in range(date_index + 1, len(lines)):
        if "可前往微信" in lines[index] or "前往微信" == lines[index]:
            stop = index
            break
    numbers: list[str] = []
    number_pattern = re.compile(r"\d[\d,]*(?:\.\d+)?(?:万|亿)?\+?")
    for line in lines[date_index + 1 : stop]:
        if number_pattern.fullmatch(line):
            numbers.append(line)
    if len(numbers) < 4:
        raise EnrichmentError("视频号公开预览页没有读到四个互动数字。")
    likes, shares, collects, comments = numbers[-4:]
    return Snapshot(
        published_at=published,
        metrics={
            "likes": likes,
            "shares": shares,
            "collects": collects,
            "comments": comments,
        },
        source="视频号公开预览页",
        captured_at=_today(),
    )


def _chrome_candidates(explicit: str | None = None) -> list[str]:
    raw = [
        explicit,
        os.environ.get("CHROME_BIN"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
        shutil.which("chrome"),
    ]
    return [item for item in raw if item and Path(item).is_file()]


def fetch_wechat(content_id: str, *, chrome: str | None = None, timeout: int = 35) -> Snapshot:
    chrome_path = next(iter(_chrome_candidates(chrome)), "")
    if not chrome_path:
        raise EnrichmentError("本机没有可用的 Chrome/Chromium，无法渲染视频号公开预览页。")
    with tempfile.TemporaryDirectory(prefix="mmb-chaijie-chrome-") as profile:
        process = subprocess.run(
            [
                chrome_path,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={profile}",
                "--virtual-time-budget=9000",
                "--dump-dom",
                f"https://weixin.qq.com/sph/{content_id}",
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    if process.returncode != 0 or not process.stdout.strip():
        raise EnrichmentError("视频号公开预览页没有成功渲染。")
    return parse_wechat_preview_dom(process.stdout)


def xhs_date_from_note_id(content_id: str) -> str:
    """小红书 ObjectId 前 8 位十六进制是创建时间戳；不合理时返回空。"""
    if not re.fullmatch(r"[0-9a-fA-F]{24}", content_id):
        return ""
    timestamp = int(content_id[:8], 16)
    moment = datetime.fromtimestamp(timestamp, timezone.utc)
    now = datetime.now(timezone.utc)
    if moment < datetime(2018, 1, 1, tzinfo=timezone.utc) or moment > now + timedelta(days=366):
        return ""
    return datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8))).strftime("%Y-%m-%d")


def _xhs_database(home: Path | None) -> Path | None:
    if home is None:
        return None
    candidates = (
        home / ".codex/skills/xhs-downloader/XHS-Downloader/Volume/Download/ExploreData.db",
        home / ".agents/skills/xhs-downloader/XHS-Downloader/Volume/Download/ExploreData.db",
    )
    return next((path for path in candidates if path.is_file()), None)


def fetch_xhs(content_id: str, *, home: Path | None = None) -> Snapshot:
    metrics: dict[str, object] = {}
    published = ""
    source = ""
    captured = ""
    database = _xhs_database(home)
    if database is not None:
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
            row = connection.execute(
                "select 采集时间,发布时间,收藏数量,评论数量,分享数量,点赞数量 "
                "from explore_data where 作品ID = ?",
                (content_id,),
            ).fetchone()
            connection.close()
        except sqlite3.Error:
            row = None
        if row:
            captured, raw_published, collects, comments, shares, likes = row
            date_match = re.match(r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", str(raw_published or ""))
            if date_match:
                published = date_match.group(1).replace("/", "-")
            for key, value in (
                ("collects", collects),
                ("comments", comments),
                ("shares", shares),
                ("likes", likes),
            ):
                if not _is_missing(value):
                    metrics[key] = value
            source = "小红书本地采集记录"
    if not published:
        published = xhs_date_from_note_id(content_id)
        if published:
            source = "；".join(part for part in (source, "笔记ID创建时间") if part)
    if not published and not metrics:
        raise EnrichmentError("小红书没有本地采集记录，公开页也需要登录。")
    return Snapshot(
        published_at=published,
        metrics=metrics,
        source=source or "小红书本地采集记录",
        captured_at=str(captured or "")[:10] or _today(),
    )


def collect_platform_snapshot(
    platform: str,
    content_id: str,
    *,
    home: Path | None = None,
    chrome: str | None = None,
    timeout: int = 35,
) -> Snapshot:
    normalized = platform.strip().lower()
    if normalized == "douyin":
        return fetch_douyin(content_id, timeout=min(timeout, 30))
    if normalized in ("shipinhao", "wechat_channels"):
        return fetch_wechat(content_id, chrome=chrome, timeout=timeout)
    if normalized == "xiaohongshu":
        return fetch_xhs(content_id, home=home)
    raise EnrichmentError(f"平台 {platform} 暂不支持公开数据补采。")


def enrich_metadata(
    metadata: Mapping[str, object],
    *,
    home: Path | None = None,
    chrome: str | None = None,
    timeout: int = 35,
    best_effort: bool = True,
    collector: Callable[..., Snapshot] | None = None,
) -> dict[str, object]:
    """给统一元数据补齐发布日期和四项互动数据，已有值不覆盖。"""
    result = dict(metadata)
    platform = str(result.get("platform") or "").strip().lower()
    content_id = str(result.get("content_id") or "").strip()
    existing_metrics = _metric_map(result.get("metrics"))
    missing_metrics = any(key not in existing_metrics for key in METRIC_LABELS)
    missing_published = _is_missing(result.get("published_at"))
    if not content_id or (not missing_metrics and not missing_published):
        return result
    try:
        collect = collector or collect_platform_snapshot
        snapshot = collect(platform, content_id, home=home, chrome=chrome, timeout=timeout)
    except Exception:
        if best_effort:
            return result
        raise
    merged_metrics = dict(existing_metrics)
    for key, value in (snapshot.metrics or {}).items():
        if key in METRIC_LABELS and key not in merged_metrics and not _is_missing(value):
            merged_metrics[key] = value
    if merged_metrics:
        result["metrics"] = merged_metrics
        result["metrics_source"] = snapshot.source
        result["metrics_snapshot_at"] = snapshot.captured_at
    if missing_published and snapshot.published_at:
        result["published_at"] = snapshot.published_at
        result.setdefault("published_source", snapshot.source)
    return result


def _format_value(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:,}"
    if isinstance(value, float) and value.is_integer():
        return f"{int(value):,}"
    return str(value).strip() or "未获取"


def merge_report_model(
    model: Mapping[str, object],
    metadata: Mapping[str, object],
) -> dict[str, Any]:
    """把元数据里的平台数据合并进杂志风报告模型，不覆盖已有非平台指标。"""
    merged: dict[str, Any] = copy.deepcopy(dict(model))
    metrics = _metric_map(metadata.get("metrics"))
    published = str(metadata.get("published_at") or "").strip()
    snapshot = str(metadata.get("metrics_snapshot_at") or "").strip()
    note = f"{snapshot} 公开页面快照" if snapshot else "公开页面数据"

    if metrics:
        cards = merged.get("metrics") if isinstance(merged.get("metrics"), list) else []
        by_label: dict[str, dict[str, Any]] = {}
        others: list[dict[str, Any]] = []
        for card in cards:
            if isinstance(card, Mapping) and card.get("label") in METRIC_LABELS.values():
                by_label[str(card["label"])] = copy.deepcopy(dict(card))
            elif isinstance(card, Mapping):
                others.append(copy.deepcopy(dict(card)))
        for key, label in METRIC_LABELS.items():
            if key in metrics:
                by_label[label] = {
                    "label": label,
                    "value": _format_value(metrics[key]),
                    "note": note,
                }
        merged["metrics"] = others + [by_label[label] for label in METRIC_LABELS.values() if label in by_label]

    if published and not _is_missing(published):
        meta = merged.get("meta") if isinstance(merged.get("meta"), list) else []
        found = False
        for item in meta:
            if isinstance(item, dict) and item.get("label") == "发布日期":
                item["value"] = published
                found = True
        if not found:
            meta.append({"label": "发布日期", "value": published})
        merged["meta"] = meta
        merged["发布日期"] = published

    if metrics:
        merged["互动数据"] = {
            "播放量": "未获取",
            "点赞": _format_value(metrics.get("likes", "未获取")),
            "收藏": _format_value(metrics.get("collects", "未获取")),
            "转发": _format_value(metrics.get("shares", "未获取")),
            "评论": _format_value(metrics.get("comments", "未获取")),
            "采集时间": snapshot or "未获取",
            "采集来源": str(metadata.get("metrics_source") or "公开页面数据"),
        }
    return merged
