"""把电脑里已经写好的逐字稿导入大脑，供工作台「创作台 → 逐字稿」直接看到。

第一次初始化扫描时，先看当前项目，再看用户家目录里所有可读的项目和文稿目录。
只收真正像口播稿的 Markdown、纯文本和 Word 文档；系统、缓存、隐藏目录、代码、
转写稿和提示词文件不看。导入不改写原稿，重复扫描按内容和来源去重。
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from xml.etree import ElementTree

from . import brain, deliverable, intake, scan, theme, zhuizigao
from .links import show
from .text import flatten

SKILL = zhuizigao.SKILL
SCRIPT_SUFFIXES = frozenset({".md", ".markdown", ".txt", ".docx"})
SCRIPT_HINT = re.compile(r"逐字稿|口播.{0,3}稿|口播文案|口播文字|script|voiceover|voice[_-]?over|seedaudio", re.IGNORECASE)
STRONG_HINT = re.compile(r"逐字稿|口播.{0,3}稿|口播文案|口播文字|voiceover[_-]?script|adapted[_-]?script|seedaudio", re.IGNORECASE)
NOT_A_SCRIPT = re.compile(
    r"readme|changelog|prompt|transcript|response|delivery|direction|analysis|report|research|"
    r"checklist|guide|rules?|skill|spec|test|asr|subtitle|caption|cleanup|failure|architecture|migration|"
    r"implementation|maintenance|说明|方法|调研|复核|提示词|拆解|报告|清单|模板|规则|教程|架构|实现|排错",
    re.IGNORECASE,
)
NOT_A_SCRIPT_PATH = re.compile(
    r"(?:^|/)(?:docs?/reference|references?|skills?|skill-catalog|examples?|templates?|evidence|logs?|"
    r"node_modules|dist|build)(?:/|$)",
    re.IGNORECASE,
)
# 比素材扫描更彻底，但把明显不是用户作品的地方排除掉。点开头的一律不看。
EXTRA_SKIP_DIRS = frozenset(
    {
        "Applications",
        "Library",
        "Pictures",
        "Music",
        "Movies",
        "Public",
        "build",
        "dist",
        "coverage",
        "vendor",
        "Pods",
        "DerivedData",
        "test",
        "tests",
        "__tests__",
    }
)
SKIP_DIRS = scan.SKIP_DIRS | EXTRA_SKIP_DIRS
MAX_DEPTH = 12
DIR_BUDGET = 12000
FILE_BUDGET = 250000
CANDIDATE_BUDGET = 300
READ_BUDGET = 2000
MAX_TEXT_BYTES = 2_000_000
MAX_DOCX_BYTES = 10_000_000

CHINESE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
LATIN_WORDS = re.compile(r"[A-Za-z]{2,}")
SENTENCE_END = re.compile(r"[。！？!?]")
CODE_LINE = re.compile(r"^\s*(?:import\s|from\s+\S+\s+import\s|def\s|class\s|function\s|const\s|let\s|var\s|return\s|#include\s)")
PART_NAME = re.compile(r"(?:^|[_-])part[_-]?\d+$|(?:^|[_-])\d+of\d+$", re.IGNORECASE)


class ScriptImportError(Exception):
    """已有逐字稿导入没做成；消息是给会员看的中文。"""


@dataclass(frozen=True)
class Candidate:
    path: Path
    title: str
    text: str
    digest: str
    modified: str
    score: int


@dataclass(frozen=True)
class ImportRecord:
    action: str
    serial: str
    version: int
    title: str
    source: Path


@dataclass
class ImportReport:
    roots: list[str] = field(default_factory=list)
    scanned_dirs: int = 0
    candidates: int = 0
    blind: list[str] = field(default_factory=list)
    truncated: bool = False
    records: list[ImportRecord] = field(default_factory=list)
    dry_run: bool = False

    @property
    def imported(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action in ("imported", "updated")]

    @property
    def unchanged(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action == "unchanged"]

    @property
    def duplicates(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action == "duplicate"]

    def summary(self) -> str:
        verb = "找到" if self.dry_run else "导入"
        parts = [f"看过 {self.scanned_dirs} 个文件夹"]
        if self.dry_run:
            parts.append(f"找到 {self.candidates} 份可导入的逐字稿")
        else:
            parts.append(f"{verb}了 {len(self.imported)} 份")
            if self.unchanged:
                parts.append(f"{len(self.unchanged)} 份原本就在")
            if self.duplicates:
                parts.append(f"{len(self.duplicates)} 份内容重复")
        if self.truncated:
            parts.append("扫描量太大，后面的文件夹这次没看")
        if self.blind:
            parts.append(f"{len(self.blind)} 个地方没权限看")
        return "，".join(parts)


def _walk_skip(name: str) -> bool:
    return name.startswith(".") or name in SKIP_DIRS or name.startswith("dist-before-") or name.endswith((".app", ".photoslibrary"))


def _candidate_name(path: Path) -> bool:
    name = path.name
    stem = path.stem
    if path.suffix.lower() not in SCRIPT_SUFFIXES:
        return False
    if NOT_A_SCRIPT_PATH.search(path.as_posix()):
        return False
    if not SCRIPT_HINT.search(name) or NOT_A_SCRIPT.search(name) or PART_NAME.search(stem):
        return False
    return True


def _decode_text(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as archive:
        data = archive.read("word/document.xml")
    root = ElementTree.fromstring(data)
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in root.iter(namespace + "p"):
        text = "".join(node.text or "" for node in paragraph.iter(namespace + "t")).strip()
        if text:
            paragraphs.append(text)
    return "\n".join(paragraphs)


def _extract_text(path: Path) -> str | None:
    try:
        size = path.stat().st_size
        if path.suffix.lower() == ".docx":
            if size > MAX_DOCX_BYTES:
                return None
            return _docx_text(path).strip()
        if size > MAX_TEXT_BYTES:
            return None
        return _decode_text(path.read_bytes()).replace("\r\n", "\n").replace("\r", "\n").strip()
    except (OSError, KeyError, zipfile.BadZipFile, ElementTree.ParseError):
        return None


def _title(path: Path, text: str) -> str:
    for line in text.splitlines()[:20]:
        clean = line.strip()
        if clean.startswith("# ") and not clean.startswith("## "):
            candidate = clean[2:].strip()
            candidate = re.sub(r"^(?:.{0,12})?逐字稿[:：]\s*", "", candidate).strip()
            if candidate:
                return flatten(candidate, zhuizigao.TITLE_LIMIT)
    stem = re.sub(r"[_-]+", " ", path.stem)
    stem = re.sub(r"^(?:adapted|final|rewrite)\s+", "", stem, flags=re.IGNORECASE)
    title = " ".join(stem.split()).strip() or path.stem or path.parent.name
    if re.fullmatch(r"(?:script|voiceover|seedaudio)(?: v\d+)?", title, flags=re.IGNORECASE):
        parent = " ".join(re.sub(r"[_-]+", " ", path.parent.name).split())
        if parent:
            title = parent
    return flatten(title, zhuizigao.TITLE_LIMIT)


def _quality(path: Path, text: str) -> int | None:
    """像不像一份真正能念的稿子；不像返回 None，像就返回可信度分数。"""
    if len(text) < 120:
        return None
    lines = text.splitlines()
    code_lines = sum(1 for line in lines if CODE_LINE.search(line))
    code_blocks = text.count("```")
    if code_lines >= max(4, int(len(lines) * 0.2)) or (code_blocks >= 2 and code_lines >= 3):
        return None
    spoken = zhuizigao.spoken_length(text)
    chinese = len(CHINESE.findall(text))
    latin = len(LATIN_WORDS.findall(text))
    endings = len(SENTENCE_END.findall(text))
    if spoken < 180 or endings < 3 or (chinese < 60 and latin < 80):
        return None
    strong = bool(STRONG_HINT.search(path.name) or STRONG_HINT.search(str(path.parent)))
    if not strong and spoken < 400:
        return None
    return spoken + endings * 10 + (300 if strong else 0)


def _describe_blind(folder: Path) -> str:
    return show(folder)


def scan_scripts(home: Path, cwd: Path, repo: Path, explicit: list[Path] | None = None) -> tuple[list[Candidate], ImportReport]:
    """找已有逐字稿。默认先看当前项目，再看整个用户家目录；显式给路径时只看这些路径。"""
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

    report = ImportReport(roots=[label for label, _ in roots])
    visited: set[str] = set()
    candidates: list[Candidate] = []
    candidate_files = 0
    inspected = 0

    for label, root in roots:
        if not root.exists():
            report.blind.append(label)
            continue
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            if report.scanned_dirs >= DIR_BUDGET or inspected >= FILE_BUDGET or candidate_files >= READ_BUDGET or len(candidates) >= CANDIDATE_BUDGET:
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
                report.blind.append(scan.blind_note(folder, error, sys.platform, not report.blind))
                continue
            except OSError:
                report.blind.append(_describe_blind(folder))
                continue
            child_dirs: list[Path] = []
            for entry in entries:
                inspected += 1
                if inspected >= FILE_BUDGET:
                    report.truncated = True
                    break
                if entry.name.startswith(".") or entry.name in SKIP_DIRS:
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if depth < MAX_DEPTH and not _walk_skip(entry.name):
                            child_dirs.append(Path(entry.path))
                        continue
                    if not entry.is_file(follow_symlinks=False):
                        continue
                except OSError:
                    continue
                path = Path(entry.path)
                if not _candidate_name(path):
                    continue
                candidate_files += 1
                text = _extract_text(path)
                if not text:
                    continue
                score = _quality(path, text)
                if score is None:
                    continue
                try:
                    modified = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
                    resolved = path.resolve()
                except OSError:
                    continue
                normalized = re.sub(r"\s+", "", text)
                digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
                candidates.append(
                    Candidate(
                        path=resolved,
                        title=_title(path, text),
                        text=text,
                        digest=digest,
                        modified=modified,
                        score=score,
                    )
                )
                if candidate_files >= READ_BUDGET or len(candidates) >= CANDIDATE_BUDGET:
                    report.truncated = True
                    break
            stack.extend((child, depth + 1) for child in reversed(child_dirs))
        if report.truncated:
            break
    report.candidates = len(candidates)
    return candidates, report


def _existing(root: Path) -> tuple[dict[str, tuple[str, int, str]], dict[str, tuple[str, int]], int]:
    """已经导入过的页面：来源 → 最新稿号/版本/指纹；内容指纹 → 来源；当前最大稿号。"""
    by_source: dict[str, tuple[str, int, str]] = {}
    by_digest: dict[str, tuple[str, int]] = {}
    max_serial = 0
    found = zhuizigao.versions(root)
    for serial, versions in found.items():
        if serial.isdigit():
            max_serial = max(max_serial, int(serial))
        for version, path in versions:
            fingerprint = brain.read_field(path, "来源指纹") or ""
            source = brain.read_field(path, "来源") or ""
            if source and fingerprint:
                old = by_source.get(source)
                if old is None or version >= old[1]:
                    by_source[source] = (serial, version, fingerprint)
                by_digest.setdefault(fingerprint, (serial, version))
    return by_source, by_digest, max_serial


def _imported_page(candidate: Candidate, serial: str, version: int, action: str, today: str) -> str:
    clean_text = intake.redact_for_storage(candidate.text)
    count = zhuizigao.spoken_length(clean_text)
    fields: dict[str, str] = {
        "页面": "逐字稿",
        "稿号": serial,
        "版本": str(version),
        "标题": candidate.title,
        "选题": "已有原稿导入",
        "阶段": "已导入",
        "日期": candidate.modified,
        "更新": candidate.modified,
        "导入": today,
        "字数": str(count),
        "来源": str(candidate.path),
        "来源指纹": candidate.digest,
    }
    verb = "检测到原稿更新，导入" if action == "updated" else "从已有原稿导入"
    lines = [
        brain.frontmatter(fields),
        "",
        f"# 逐字稿：{candidate.title}",
        "",
        f"这份稿子是{verb}的第 {version} 版。正文照原稿保留，没有让 AI 重写。",
        f"来源：{show(candidate.path)}",
        f"口播字数：{count}",
        "",
        "## 正文",
        "",
        clean_text,
        "",
        brain.TIMELINE_HEADING,
        "",
        f"- {today} 逐字稿：{verb}第 {version} 版（已导入）。",
        "",
    ]
    return "\n".join(lines)


def _render_imported(candidate: Candidate, serial: str, version: int, count: int) -> str:
    body = escape(intake.redact_for_storage(candidate.text))
    title = escape(candidate.title)
    source = escape(show(candidate.path))
    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="zh-CN">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>逐字稿：{title}</title>",
            f'<link rel="icon" href="{theme.logo_data_uri()}">',
            f"<style>{theme.css(True)}{zhuizigao.STYLE}</style>",
            "</head>",
            "<body>",
            '<header class="dlv-bar"><div class="dlv-brand"><img src="' + theme.logo_data_uri() + '" alt="">'
            "<b>Make Money Buddy</b><em>逐字稿</em></div><div class=\"spacer\"></div>"
            f'<span class="meta">已有原稿 · 第 {version} 版</span></header>',
            '<main class="sheet">',
            f'<p class="eyebrow">逐字稿 · 已有原稿导入 · 第 {version} 版 · 编号 {escape(serial)}</p>',
            f"<h1>{title}</h1>",
            f'<p class="topic">来源：{source}</p>',
            '<dl class="facts">',
            f"<div><dt>口播字数</dt><dd>{count} 个字</dd></div>",
            f"<div><dt>原稿日期</dt><dd>{escape(candidate.modified)}</dd></div>",
            "<div><dt>导入方式</dt><dd>正文原样保留</dd></div>",
            "</dl>",
            '<h2>原稿全文</h2>',
            '<pre style="white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;line-height:1.9;margin:0">'
            + body
            + "</pre>",
            "</main>",
            "</body>",
            "</html>",
        ]
    )


def import_existing(
    home: Path,
    cwd: Path | None = None,
    repo: Path | None = None,
    *,
    explicit: list[Path] | None = None,
    dry_run: bool = False,
) -> ImportReport:
    """扫描并导入已有逐字稿；dry_run 只看会找到什么，不写大脑也不写交付物。"""
    current = Path.cwd() if cwd is None else cwd
    product = Path(__file__).resolve().parent.parent if repo is None else repo
    candidates, report = scan_scripts(home, current, product, explicit)
    report.dry_run = dry_run
    root = brain.folder(home)
    by_source, by_digest, max_serial = _existing(root)
    today = brain.today()
    next_serial = max_serial + 1
    actual = 0

    def fresh_serial() -> str:
        nonlocal next_serial
        while True:
            serial = f"{next_serial:03d}"
            next_serial += 1
            page = root / brain.SCRIPT_DOMAIN / f"{serial}-v1.md"
            room = deliverable.folder(home) / SKILL / f"{serial}-v1"
            if not page.exists() and not room.exists():
                return serial

    for candidate in candidates:
        source = str(candidate.path)
        prior = by_source.get(source)
        if prior and prior[2] == candidate.digest:
            report.records.append(ImportRecord("unchanged", prior[0], prior[1], candidate.title, candidate.path))
            continue
        if candidate.digest in by_digest:
            serial, version = by_digest[candidate.digest]
            report.records.append(ImportRecord("duplicate", serial, version, candidate.title, candidate.path))
            continue
        if prior:
            serial, version = prior[0], prior[1] + 1
            action = "updated"
        else:
            serial, version = fresh_serial(), 1
            action = "imported"
        if dry_run:
            report.records.append(ImportRecord(action, serial, version, candidate.title, candidate.path))
            by_digest[candidate.digest] = (serial, version)
            by_source[source] = (serial, version, candidate.digest)
            continue

        count = zhuizigao.spoken_length(intake.redact_for_storage(candidate.text))
        html_text = _render_imported(candidate, serial, version, count)
        problems = deliverable.self_contained(html_text)
        if problems:
            raise ScriptImportError("已有逐字稿的预览页没生成好：" + "；".join(problems))
        page_path = root / brain.SCRIPT_DOMAIN / f"{serial}-v{version}.md"
        manifest: dict[str, object] = {
            "标题": candidate.title,
            "类型": "逐字稿",
            "日期": candidate.modified,
            "入口文件": "index.html",
            "skill": SKILL,
            "版本": version,
            "编号": serial,
            "大脑页面": [f"brain/{brain.SCRIPT_DOMAIN}/{page_path.name}"],
            "来源": source,
        }
        try:
            brain.write(page_path, _imported_page(candidate, serial, version, action, today))
        except brain.BrainError as error:
            raise ScriptImportError(f"已有逐字稿写不进大脑（{error}）。") from error
        try:
            deliverable.write(home, SKILL, f"{serial}-v{version}", manifest, html_text)
        except (deliverable.DeliverableError, OSError) as error:
            try:
                page_path.unlink()
            except OSError:
                pass
            raise ScriptImportError(f"《{candidate.title}》的工作台页面没写成（{error}）。") from error
        report.records.append(ImportRecord(action, serial, version, candidate.title, candidate.path))
        by_digest[candidate.digest] = (serial, version)
        by_source[source] = (serial, version, candidate.digest)
        actual += 1

    if actual:
        try:
            brain.log(home, "逐字稿", f"从电脑已有文件里导入了 {actual} 份逐字稿")
        except brain.BrainError:
            pass
    return report


def _print_report(report: ImportReport) -> None:
    print(f"扫描：{'；'.join(report.roots)}")
    print(report.summary())
    for row in report.records:
        if row.action == "unchanged":
            continue
        if row.action == "duplicate":
            print(f"  重复，跳过：{show(row.source)}（与 {row.serial}-v{row.version} 内容相同）")
            continue
        verb = {"imported": "已导入", "updated": "已更新"}.get(row.action, "可导入")
        print(f"  {verb} {row.serial}-v{row.version}《{row.title}》 ← {show(row.source)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m mmb.scriptimport", description="扫描已有逐字稿并放进 MMB 工作台。")
    parser.add_argument("--home", default=str(Path.home()), help="用户家目录（默认当前用户的 home）")
    parser.add_argument("--root", action="append", default=[], help="只扫描指定文件或目录；可重复")
    parser.add_argument("--dry-run", action="store_true", help="只看会找到什么，不改大脑")
    args = parser.parse_args(argv)
    home = Path(args.home).expanduser().resolve()
    explicit = [Path(value).expanduser() for value in args.root] or None
    try:
        report = import_existing(home, Path.cwd(), Path(__file__).resolve().parent.parent, explicit=explicit, dry_run=args.dry_run)
    except ScriptImportError as error:
        print(f"已有逐字稿没导入成：{error}")
        return 1
    _print_report(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
