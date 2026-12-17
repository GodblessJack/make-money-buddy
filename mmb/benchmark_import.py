"""扫描电脑里已经做完的对标拆解，接进创作台的对标视频与对标账号。

只认完整的杂志风拆解：同目录里既有 report-model-v1.json，也有能离线打开的 HTML。
一份拆解同时生成两类档案——对标视频，以及由视频作者归并、自动建立的对标账号。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping

from . import brain, chaijie, deliverable
from .links import show

MODEL_NAME = "report-model-v1.json"
HTML_NAMES = ("teardown-v1.html", "teardown.html", "index.html")
MARKDOWN_NAMES = ("teardown.md", "拆解报告.md", "report.md")
VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".mkv", ".webm", ".m4v"})
MAX_DEPTH = 12
DIR_BUDGET = 14000
FILE_BUDGET = 250000
SKIP_DIRS = frozenset(
    {
        "node_modules",
        "__pycache__",
        "venv",
        ".venv",
        "site-packages",
        "Library",
        "Applications",
        "Pictures",
        "Music",
        "Movies",
        "build",
        "dist",
        "vendor",
        "Pods",
        "DerivedData",
    }
)


class BenchmarkImportError(Exception):
    """已有对标拆解没导入成；消息是给会员看的中文。"""


@dataclass(frozen=True)
class Candidate:
    model_file: Path
    source_key: Path
    platform: str
    platform_label: str
    content_id: str
    title: str
    author: str
    source_url: str
    fingerprint: str
    work: chaijie.Work
    model: Mapping[str, object]
    html_text: str


@dataclass(frozen=True)
class ImportRecord:
    action: str
    title: str
    author: str
    platform: str
    content_id: str
    source: Path
    report: Path | None = None


@dataclass
class ImportReport:
    roots: list[str] = field(default_factory=list)
    scanned_dirs: int = 0
    candidates: int = 0
    duplicates: int = 0
    blind: list[str] = field(default_factory=list)
    truncated: bool = False
    dry_run: bool = False
    records: list[ImportRecord] = field(default_factory=list)

    @property
    def imported(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action in ("imported", "updated")]

    @property
    def unchanged(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action == "unchanged"]

    def summary(self) -> str:
        parts = [f"看过 {self.scanned_dirs} 个文件夹"]
        if self.dry_run:
            parts.append(f"找到 {self.candidates} 条完整拆解")
        else:
            parts.append(f"导入了 {len(self.imported)} 条拆解")
            if self.unchanged:
                parts.append(f"{len(self.unchanged)} 条原本就在")
        if self.duplicates:
            parts.append(f"{self.duplicates} 份重复副本")
        if self.truncated:
            parts.append("扫描量达到本次上限")
        return "，".join(parts)


def _skip(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS or name.endswith((".app", ".photoslibrary"))


def _meta_values(model: Mapping[str, object]) -> dict[str, str]:
    found: dict[str, str] = {}
    raw = model.get("meta")
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, Mapping):
                label = str(item.get("label") or "").strip()
                value = str(item.get("value") or "").strip()
                if label and value:
                    found[label] = value
    return found


def _duration(model: Mapping[str, object]) -> float:
    text = _meta_values(model).get("时长", "")
    match = re.search(r"(\d+)\s*分\s*(\d+(?:\.\d+)?)\s*秒", text)
    if match:
        return int(match.group(1)) * 60 + float(match.group(2))
    match = re.search(r"(\d+(?:\.\d+)?)\s*秒", text)
    if match:
        return float(match.group(1))
    match = re.search(r"(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        return int(match.group(1)) * 60 + float(match.group(2))
    latest = 0.0
    beats = model.get("beats")
    if isinstance(beats, list):
        for beat in beats:
            if not isinstance(beat, Mapping):
                continue
            time_text = str(beat.get("time") or "")
            numbers = re.findall(r"(\d+(?:\.\d+)?)", time_text)
            if numbers:
                latest = max(latest, float(numbers[-1]))
    return latest if latest > 0 else 1.0


def _table_value(markdown: str, names: tuple[str, ...]) -> str:
    for line in markdown.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [part.strip() for part in line.strip().strip("|").split("|")]
        if len(cells) >= 2 and cells[0] in names:
            value = cells[1]
            if value and value not in ("未获取", "—", "-"):
                return value
    return ""


def _tags(model: Mapping[str, object], markdown: str) -> tuple[str, ...]:
    raw = model.get("标签") or model.get("tags")
    if isinstance(raw, str):
        items = re.split(r"[,，、]+", raw)
    elif isinstance(raw, list):
        items = [str(item) for item in raw]
    else:
        items = re.split(r"[,，、]+", _table_value(markdown, ("标签主题", "标签")))
    return tuple(item.strip().lstrip("#") for item in items if item.strip())


def _html_in(folder: Path) -> tuple[Path, str] | None:
    for name in HTML_NAMES:
        path = folder / name
        if not path.is_file():
            continue
        try:
            html = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if not deliverable.self_contained(html):
            return path, html
    return None


def _output_root(folder: Path) -> Path:
    for parent in (folder, *folder.parents):
        if (parent / "reports").is_dir() and (parent / "evidence").is_dir():
            return parent
        if parent == parent.parent:
            break
    return folder


def _find_transcript(output_root: Path, content_id: str) -> Path | None:
    evidence = output_root / "evidence"
    if not evidence.is_dir():
        return None
    for folder in sorted(evidence.iterdir()):
        if folder.is_dir() and content_id in folder.name:
            transcript = folder / "transcript.json"
            if transcript.is_file():
                return transcript
            alternative = folder / "转写.json"
            if alternative.is_file():
                return alternative
    return None


def _find_video(output_root: Path, content_id: str, author: str) -> Path:
    media = output_root / "media"
    if media.is_dir():
        try:
            for path in sorted(media.iterdir()):
                if (
                    path.is_file()
                    and path.suffix.lower() in VIDEO_SUFFIXES
                    and (content_id in path.name or author in path.name)
                ):
                    return path
        except OSError:
            pass
    return media if media.exists() else output_root


def _candidate(model_file: Path) -> Candidate | None:
    try:
        model = json.loads(model_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(model, Mapping):
        return None
    title = str(model.get("title") or "").strip()
    platform = str(model.get("platform") or "").strip()
    platform_label = str(model.get("platform_label") or "").strip()
    content_id = str(model.get("content_id") or "").strip()
    source_url = str(model.get("source_url") or "").strip()
    author = _meta_values(model).get("作者", "").strip()
    if not all((title, platform, platform_label, content_id, author)):
        return None
    if not isinstance(model.get("hook"), Mapping) or not isinstance(model.get("beats"), list):
        return None
    found_html = _html_in(model_file.parent)
    if found_html is None:
        return None
    html_path, html_text = found_html
    markdown_path = next((model_file.parent / name for name in MARKDOWN_NAMES if (model_file.parent / name).is_file()), model_file)
    try:
        markdown = markdown_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        markdown = ""

    output_root = _output_root(model_file.parent)
    transcript = _find_transcript(output_root, content_id)
    duration = _duration(model)
    raw_metrics = model.get("metrics")
    metric_list: list[Any] = raw_metrics if isinstance(raw_metrics, list) else []
    metrics: dict[str, str] = {}
    for item in metric_list:
        if isinstance(item, Mapping):
            label = str(item.get("label") or "").strip()
            value = str(item.get("value") or "").strip()
            if label and value:
                metrics[label] = value
    published = _table_value(markdown, ("发布时间", "发布日期")) or _meta_values(model).get("发布时间", "")
    tags = _tags(model, markdown)
    augmented = dict(model)
    augmented["核心观点"] = str(model.get("verdict") or "").strip()
    augmented["原视频链接"] = source_url
    if published:
        augmented["发布日期"] = published
    if tags:
        augmented["标签"] = list(tags)

    metadata: dict[str, object] = {
        "title": title,
        "platform": platform,
        "platform_label": platform_label,
        "content_id": content_id,
        "source_url": source_url,
        "author": author,
        "metrics": metrics,
    }
    if published:
        metadata["published_at"] = published
    work = chaijie.Work(
        directory=model_file.parent,
        key=f"{platform}-{content_id}",
        video=_find_video(output_root, content_id, author),
        metadata=metadata,
        duration=duration,
        width=0,
        height=0,
        codec="",
        frames=(),
        contact="",
        transcript=transcript,
    )
    try:
        source_key = markdown_path if markdown_path.is_file() else model_file
    except OSError:
        source_key = model_file
    digest = hashlib.sha256()
    digest.update(json.dumps(dict(model), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    digest.update(html_text.encode("utf-8"))
    return Candidate(
        model_file=model_file,
        source_key=source_key,
        platform=platform,
        platform_label=platform_label,
        content_id=content_id,
        title=title,
        author=author,
        source_url=source_url,
        fingerprint=digest.hexdigest(),
        work=work,
        model=augmented,
        html_text=html_text,
    )


def scan_reports(home: Path, cwd: Path, repo: Path, explicit: list[Path] | None = None) -> tuple[list[Candidate], ImportReport]:
    """找完整拆解。额外看 .codex/visualizations，因为过去的成稿常在那里。"""
    real_repo = os.path.realpath(repo)
    roots: list[tuple[str, Path]] = []
    if explicit:
        roots = [(show(path), path.expanduser()) for path in explicit]
    else:
        if cwd.is_dir():
            real_cwd = os.path.realpath(cwd)
            if real_cwd != real_repo and not real_cwd.startswith(real_repo + os.sep):
                roots.append((f"当前项目（{show(cwd)}）", cwd))
        roots.append((f"整个用户目录（{show(home)}）", home))
        visual = home / ".codex" / "visualizations"
        if visual.is_dir():
            roots.append((f"Codex 历史产出（{show(visual)}）", visual))

    report = ImportReport(roots=[label for label, _ in roots])
    visited: set[str] = set()
    candidates: list[Candidate] = []
    seen_keys: set[tuple[str, str]] = set()
    inspected = 0

    for _, root in roots:
        if not root.exists():
            report.blind.append(show(root))
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            if report.scanned_dirs >= DIR_BUDGET or inspected >= FILE_BUDGET:
                report.truncated = True
                break
            folder, depth = stack.pop()
            try:
                real = os.path.realpath(folder)
            except OSError:
                continue
            if real in visited or real == real_repo or real.startswith(real_repo + os.sep):
                continue
            visited.add(real)
            report.scanned_dirs += 1
            try:
                entries = sorted(os.scandir(folder), key=lambda entry: entry.name.lower())
            except PermissionError as error:
                from . import scan

                report.blind.append(scan.blind_note(folder, error, sys.platform, not report.blind))
                continue
            except OSError:
                report.blind.append(show(folder))
                continue
            child_dirs: list[Path] = []
            for entry in entries:
                inspected += 1
                if entry.name.startswith(".") or entry.name in SKIP_DIRS:
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH and not _skip(entry.name):
                            child_dirs.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False) or entry.name != MODEL_NAME:
                        continue
                except OSError:
                    continue
                candidate = _candidate(Path(entry.path))
                if candidate is None:
                    continue
                key = (candidate.platform, candidate.content_id)
                if key in seen_keys:
                    report.duplicates += 1
                    continue
                seen_keys.add(key)
                candidates.append(candidate)
            stack.extend((child, depth + 1) for child in reversed(child_dirs))
        if report.truncated:
            break
    report.candidates = len(candidates)
    return candidates, report


def _video_page(home: Path, candidate: Candidate) -> Path:
    return brain.folder(home) / "duibiao" / f"视频-{candidate.platform}-{candidate.content_id}.md"


def _report_path(home: Path, link: str) -> Path:
    if link.startswith("deliverables/"):
        return home / ".mmb" / link
    if link.startswith("/d/"):
        return deliverable.folder(home) / link[len("/d/") :]
    return Path(link)


def _refresh_snapshot_fields(page: Path, candidate: Candidate) -> None:
    """旧版本导入留下的本地路径说明校正到真实来源；结论与时间线不动。"""
    transcript = candidate.work.transcript
    wanted = {
        "工程": show(candidate.work.directory),
        "转写": show(transcript) if transcript is not None and transcript.is_file() else "未获取",
    }
    try:
        text = page.read_text(encoding="utf-8-sig")
        changed = False
        for key, value in wanted.items():
            if (brain.read_field(page, key) or "") != value:
                text = brain.set_field(text, key, value)
                changed = True
        if changed:
            brain.write(page, text)
    except (OSError, brain.BrainError) as error:
        raise BenchmarkImportError(f"对标视频的本地来源说明没校正成：{error}") from error


def import_existing(
    home: Path,
    cwd: Path | None = None,
    repo: Path | None = None,
    *,
    explicit: list[Path] | None = None,
    dry_run: bool = False,
) -> ImportReport:
    current = Path.cwd() if cwd is None else cwd
    product = Path(__file__).resolve().parent.parent if repo is None else repo
    candidates, report = scan_reports(home, current, product, explicit)
    report.dry_run = dry_run
    for candidate in candidates:
        page = _video_page(home, candidate)
        old_fingerprint = brain.read_field(page, "来源指纹") or ""
        old_link = brain.read_field(page, "报告") or ""
        report_exists = bool(old_link) and _report_path(home, old_link).is_file()
        if page.is_file() and old_fingerprint == candidate.fingerprint and report_exists:
            if not dry_run:
                _refresh_snapshot_fields(page, candidate)
            report.records.append(
                ImportRecord("unchanged", candidate.title, candidate.author, candidate.platform_label, candidate.content_id, candidate.model_file)
            )
            continue
        action = "updated" if page.is_file() else "imported"
        if dry_run:
            report.records.append(
                ImportRecord(action, candidate.title, candidate.author, candidate.platform_label, candidate.content_id, candidate.model_file)
            )
            continue
        try:
            when = datetime.fromtimestamp(candidate.source_key.stat().st_mtime).strftime("%Y-%m-%d")
            saved = chaijie.import_editorial_snapshot(
                home,
                candidate.work,
                candidate.model,
                candidate.html_text,
                candidate.source_key,
                candidate.fingerprint,
                when=when,
            )
        except (chaijie.ChaijieError, OSError) as error:
            raise BenchmarkImportError(f"《{candidate.title}》没导入成：{error}") from error
        report.records.append(
            ImportRecord(
                action,
                candidate.title,
                candidate.author,
                candidate.platform_label,
                candidate.content_id,
                candidate.model_file,
                saved.report,
            )
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.benchmark_import", description="扫描已有对标拆解并接进 MMB 创作台。")
    parser.add_argument("--home", default=str(Path.home()), help="用户家目录（默认当前用户的 home）")
    parser.add_argument("--root", action="append", default=[], help="只扫描指定文件或目录；可重复")
    parser.add_argument("--dry-run", action="store_true", help="只看会找到什么，不改大脑")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser().resolve()
    explicit = [Path(value).expanduser() for value in args.root] or None
    try:
        report = import_existing(home, Path.cwd(), Path(__file__).resolve().parent.parent, explicit=explicit, dry_run=args.dry_run)
    except BenchmarkImportError as error:
        print(f"已有对标拆解没导入成：{error}")
        return 1
    print(f"扫描：{'；'.join(report.roots)}")
    print(report.summary())
    for row in report.records:
        if row.action == "unchanged":
            continue
        verb = {"imported": "已导入", "updated": "已更新"}.get(row.action, "可导入")
        print(f"  {verb}【{row.platform}】《{row.title}》 → 对标账号「{row.author}」 ← {show(row.source)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
