"""把 Codex 里已经做过的自媒体作品收进工作台的项目库。

工作台的项目库只读 ``~/.mmb/brain/xiangmu/``。以前的成片、口播工程和动画工程
仍在原来的工作目录里，所以这里做的是“编目”，不是搬家：原文件一个都不移动，
每个主题建立一页项目，并把散在多个目录里的版本收在同一个项目的作品档案里。

可以反复运行。已经导入的项目按项目页里的 ``归档键`` 认回；新增文件只刷新档案，
不会重复建项目。扫描只看用户明确交给本命令的工作目录，不碰系统目录。
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

from . import atomic, brain, deliverable, theme, xiangmu
from .links import show

ARCHIVE_SKILL = "mmb-codex-archive"
ARCHIVE_KIND = "作品档案"
ARCHIVE_TAG = "Codex归档"
ARCHIVE_KEY_FIELD = "归档键"
ARCHIVE_VERSION = 1
SOURCE_INDEX = Path(".mmb") / "growth" / "codex_sources.json"

MEDIA = frozenset({".mp4", ".mov", ".m4v", ".mkv", ".webm"})
WRITING = frozenset({".md", ".markdown", ".txt", ".srt", ".vtt", ".docx"})
IMAGES = frozenset({".png", ".jpg", ".jpeg", ".webp"})
AUDIO = frozenset({".wav", ".mp3", ".m4a", ".aac", ".flac"})

# 这些是过程目录，不是另一个作品。隐藏目录也一律跳过。
SKIP_DIRS = frozenset(
    {
        "node_modules",
        "__pycache__",
        "venv",
        ".venv",
        "site-packages",
        "vendor",
        "dist",
        "build",
        "coverage",
        "assets",
        "source",
        "sources",
        "cache",
        "tmp",
        "verify",
        "verify_asr",
        "verify_asr_v2",
        "drafts",
        "draft",
        "renders",
        "work",
        "examples",
        "fixtures",
        "tests",
        "test",
    }
)
SCAN_SKIP_DIRS = SKIP_DIRS

# 只收做内容、剪口播、做动画和设计封面的 skill；经营诊断、报告等不属于作品项目。
CONTENT_SKILLS = frozenset(
    {
        "mmb-jianji-koubo",
        "mmb-zhuizigao",
        "mmb-donghua-cangshu",
        "mmb-donghua-hyperframes",
        "mmb-donghua-openfilm",
        "mmb-fengmian",
        # 读旧会话时仍能认出 deprecated 的平台封面入口，产出一律归到统一入口。
        "mmb-fengmian-douyin",
        "mmb-fengmian-xiaohongshu",
        "mmb-fengmian-shipinhao",
        "mmb-peiyin",
        "mmb-haibao",
        "mmb-tiepian",
    }
)

CONTENT_WORKSPACE = re.compile(
    r"koubo|makemoneybuddy|make-money-buddy|rednote|openfilm|openmotion|dramacut|"
    r"视频|口播|剪辑|动画|短片|自媒体",
    re.IGNORECASE,
)
SCRATCH_TOP = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PROJECT_HINT = re.compile(
    r"成片|终版|最终|final|完整|竖屏|横屏|视频号|抖音|openfilm|seedaudio|口播|精剪|"
    r"包装|工作台|工作流|动画|动效|短片|宣传片|演示|混剪|v\d",
    re.IGNORECASE,
)
NOT_FINAL = re.compile(
    r"(?:^|[_\-. ])(?:source|src|raw|cut|draft|preview|sample|temp|tmp|verify|qa|input|"
    r"contact|sheet|concat)(?:$|[_\-. ])",
    re.IGNORECASE,
)


class CodexImportError(Exception):
    """归档没有做成；消息直接告诉会员原因。"""


@dataclass(frozen=True)
class Rule:
    key: str
    title: str
    patterns: tuple[str, ...]
    tags: tuple[str, ...]
    stage: str = "制作"

    def matches(self, text: str) -> bool:
        folded = text.casefold()
        return any(pattern in folded for pattern in self.patterns)


def _rule(key: str, title: str, patterns: Sequence[str], tags: Sequence[str], stage: str = "制作") -> Rule:
    return Rule(key, title, tuple(item.casefold() for item in patterns), tuple(tags), stage)


# 同一主题会经过口播稿、配音、动画工程、成片和封面几个目录。这里按主题收拢，
# 而不是把每个工具目录误当成一个新作品。后加的、未被这些规则命中的作品会按目录各自归档。
RULES: tuple[Rule, ...] = (
    _rule(
        "jack-harness",
        "Jack 的个人 Harness 与 AI 工作系统",
        (
            "jack_harness",
            "jack-harness",
            "ai-system-jack",
            "jack harness",
            "jack seedaudio",
            "ai 时代真正能赚钱的是系统",
        ),
        ("AI", "个人系统", "口播", "动画"),
    ),
    _rule(
        "personal-compounding",
        "个人复利：一套能长期执行的方法",
        ("个人复利", "koubo_full_seed_audio", "openfilm_koubo", "koubo_dub", "koubo-naval", "seedaudio-brief", "naval"),
        ("个人成长", "口播", "配音", "动画"),
    ),
    _rule(
        "teleprompter-intro",
        "提词器 Skill 介绍短片",
        ("提词器skill介绍", "提词器 skill"),
        ("产品介绍", "提词器", "短视频"),
    ),
    _rule(
        "mmb-ai-workbench",
        "MakeMoneyBuddy AI 工作台介绍",
        ("03_13_34", "ai工作台", "workbuddy", "ai工作流口播", "jack-ai-codex-threads"),
        ("MakeMoneyBuddy", "AI", "产品介绍", "口播"),
    ),
    _rule(
        "openfilm-ai-workflow",
        "OpenFilm AI 工作流",
        ("openfilm_ai工作流",),
        ("OpenFilm", "AI", "工作流", "竖屏"),
    ),
    _rule(
        "ai-shut-up",
        "AI 干沉默：三轮复审",
        ("ai干沉默",),
        ("AI", "信息图", "口播"),
    ),
    _rule(
        "ai-media-cover",
        "AI 自媒体封面设计与优化",
        ("openfilm_cover_ai_media",),
        ("封面", "视觉设计"),
    ),
    _rule(
        "dramacut-demo",
        "DramaCut 演示宣传片",
        ("openfilm-dramacut", "04-dramacut"),
        ("DramaCut", "演示", "宣传片"),
    ),
    _rule(
        "mba-writing-series",
        "MBA 论文写作短视频",
        ("mba_thesis", "mba_bank_thesis", "mba_word", "mba写作", "论文写作", "银行人写 mba"),
        ("MBA", "论文写作", "短视频", "动效"),
    ),
    _rule(
        "burnout-motion",
        "倦怠选题动效短片",
        ("倦怠选题",),
        ("倦怠", "选题", "动效短片"),
    ),
    _rule(
        "teacher-ai-vlogs",
        "AI 教师日常 vlog 系列",
        (
            "教授的一天",
            "改论文的下午",
            "上课路上聊聊",
            "备课vlog",
            "改完100篇",
            "和文科教授吃饭",
            "教研室的周五",
            "答辩季vlog",
            "写课题的一周",
            "期末vlog",
        ),
        ("教师", "AI", "vlog", "口播", "系列"),
        stage="逐字稿",
    ),
    _rule(
        "cost-efficiency-series",
        "降本增效口播系列",
        ("降本增效",),
        ("降本增效", "口播", "系列"),
        stage="逐字稿",
    ),
    _rule(
        "microcourse-series",
        "思政微课短视频系列",
        ("思政微课", "我们的长征"),
        ("微课", "短视频", "系列"),
        stage="逐字稿",
    ),
    _rule(
        "virtual-consumer",
        "虚拟消费者产品发布",
        ("virtual-consumer-launch",),
        ("产品发布", "口播"),
        stage="逐字稿",
    ),
    _rule(
        "cost-efficiency-production",
        "降本增效：完整口播与动画成片",
        ("make-money-buddy-1-https-github", "降本增效_知识口播"),
        ("降本增效", "口播", "动画", "成片"),
    ),
    _rule(
        "ai-opening-course",
        "AI 开场提示词课程",
        ("ai-opening-prompt-lesson",),
        ("AI", "课程", "动画"),
    ),
    _rule(
        "video-is-a-system",
        "视频本身就是系统",
        ("01-video-is-a-system",),
        ("AI", "讲解短片", "动画"),
    ),
)


@dataclass(frozen=True)
class Candidate:
    """一个原目录或一份已交付内容；最后会归到同一个主题下。"""

    key: str
    title: str
    tags: tuple[str, ...]
    stage: str
    source: Path | None = None
    files: tuple[Path, ...] | None = None
    manifest: Path | None = None
    modified: str = ""

    def match_text(self) -> str:
        values = [self.title]
        if self.source is not None:
            values.append(self.source.as_posix())
        if self.manifest is not None:
            values.append(self.manifest.as_posix())
        return " ".join(values).casefold()


@dataclass
class Cluster:
    key: str
    title: str
    tags: list[str] = field(default_factory=list)
    stage: str = "制作"
    sources: dict[Path, set[Path] | None] = field(default_factory=dict)
    manifests: set[Path] = field(default_factory=set)
    modified: str = ""

    def add(self, candidate: Candidate) -> None:
        if candidate.source is not None:
            current = self.sources.get(candidate.source)
            if candidate.files is None:
                self.sources[candidate.source] = None
            elif current is None and candidate.source not in self.sources:
                self.sources[candidate.source] = set(candidate.files)
            elif current is not None:
                current.update(candidate.files)
        if candidate.manifest is not None:
            self.manifests.add(candidate.manifest)
        for tag in candidate.tags:
            if tag and tag not in self.tags:
                self.tags.append(tag)
        if candidate.stage in xiangmu.STAGES and (
            self.stage not in xiangmu.STAGES or xiangmu.STAGES.index(candidate.stage) > xiangmu.STAGES.index(self.stage)
        ):
            self.stage = candidate.stage
        self.modified = max(self.modified, candidate.modified)


@dataclass(frozen=True)
class ImportRecord:
    action: str
    serial: str
    title: str
    sources: int
    deliverables: int


@dataclass
class ImportReport:
    roots: tuple[Path, ...]
    dry_run: bool = False
    records: list[ImportRecord] = field(default_factory=list)
    skipped: int = 0

    @property
    def imported(self) -> list[ImportRecord]:
        return [row for row in self.records if row.action in ("created", "updated")]

    def summary(self) -> str:
        if self.dry_run:
            return f"找到 {len(self.records)} 个作品项目，可归入 {sum(row.sources for row in self.records)} 个原目录和 {sum(row.deliverables for row in self.records)} 份交付物。"
        created = sum(1 for row in self.records if row.action == "created")
        updated = sum(1 for row in self.records if row.action == "updated")
        return f"项目库现有 {len(self.records)} 个作品项目：新建 {created} 个，刷新 {updated} 个。"


def _date(path: Path) -> str:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d")
    except OSError:
        return brain.today()


def _clean_title(text: str) -> str:
    value = re.sub(r"[_\-]+", " ", text)
    value = re.sub(r"\b20\d{6}\b", "", value)
    value = re.sub(r"\b(?:v|version)\s*\d+\b", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\s+", " ", value).strip(" ·-_—")
    aliases = {
        "koubo full seed audio": "个人复利口播",
        "openfilm koubo": "个人复利 OpenFilm 版",
        "openfilm jack harness": "Jack 个人 Harness 动画版",
        "seedaudio jack harness": "Jack 个人 Harness 配音",
        "voice jack harness": "Jack 个人 Harness 口播稿",
    }
    return aliases.get(value.casefold(), value or text)


def _classify(title: str, text: str, *, stage: str = "制作") -> tuple[str, str, tuple[str, ...], str]:
    folded = text.casefold()
    # 这组目录里同时放着成片、逐字稿、配音和审片文件；整组是一件作品的制作现场。
    if "make-money-buddy-1-https-github" in folded:
        return (
            "cost-efficiency-production",
            "降本增效：完整口播与动画成片",
            ("降本增效", "口播", "动画", "成片"),
            "制作",
        )
    for rule in RULES:
        if rule.matches(folded):
            return rule.key, rule.title, rule.tags, rule.stage
    # 同一支 DJI 原片的口播剪辑会留下多个版本，它们是同一个项目，不同原片则各自独立。
    dji = re.search(r"dji[_\s-](\d{14})[_\s-](\d{3,4})", folded, re.IGNORECASE)
    if dji:
        ident = f"{dji.group(1)}_{dji.group(2)}"
        return f"dji-{ident}", f"口播剪辑 · DJI {ident}", ("口播剪辑", "已有素材"), "剪辑"
    normalized = re.sub(r"[\W_]+", "-", title.casefold()).strip("-") or "untitled"
    return f"title-{normalized}", title, ("口播",), stage


def _manifest_candidates(home: Path) -> list[Candidate]:
    found: list[Candidate] = []
    root = deliverable.folder(home)
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*/*/manifest.json")):
        try:
            data = deliverable.read_manifest(path)
        except deliverable.DeliverableError:
            continue
        skill = str(data.get("skill") or path.parent.parent.name)
        if skill not in CONTENT_SKILLS:
            continue
        title = str(data.get("标题") or path.parent.name).strip()
        if not title:
            continue
        # 剪口播审查内部用的是原片文件名，但它的项目应当与人能认出的内容归在一起；
        # 对不上内容标题时仍按 DJI 编号单独成为一件作品。
        key, canonical, tags, stage = _classify(title, f"{title} {path.as_posix()}", stage="制作")
        if skill == "mmb-jianji-koubo" and stage == "制作":
            stage = "剪辑"
        if skill == "mmb-zhuizigao" and key.startswith("title-"):
            stage = "逐字稿"
        found.append(
            Candidate(
                key=key,
                title=canonical,
                tags=tags,
                stage=stage,
                manifest=path.resolve(),
                modified=str(data.get("日期") or _date(path)),
            )
        )
    return found


def _scope_root(path: Path) -> bool:
    return bool(CONTENT_WORKSPACE.search(path.name)) or bool(SCRATCH_TOP.match(path.name))


def _final_files(folder: Path) -> list[Path]:
    try:
        children = list(folder.iterdir())
    except OSError:
        return []
    finals: list[Path] = []
    for path in children:
        if not path.is_file() or path.suffix.lower() not in MEDIA:
            continue
        name = path.name.casefold()
        if NOT_FINAL.search(name):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size >= 1_000_000 and PROJECT_HINT.search(name):
            finals.append(path)
    return finals


def _in_content_scope(path: Path, relative: str) -> bool:
    if CONTENT_WORKSPACE.search(relative):
        return True
    # Codex 的临时工作目录不继承项目名，用明确的成片工程信号认内容作品。
    return any(token in relative.casefold() for token in ("koubo", "口播", "成片", "视频号", "抖音", "openfilm", "seedaudio"))


def _source_candidates(roots: Sequence[Path]) -> list[Candidate]:
    candidates: list[Candidate] = []
    seen: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(
                name for name in dirs if not name.startswith(".") and name not in SCAN_SKIP_DIRS
            )
            folder = Path(current)
            try:
                relative = folder.relative_to(root).as_posix()
            except ValueError:
                continue
            if folder == root or not _in_content_scope(folder, relative):
                continue
            has_film = "film.html" in files
            has_index = "index.html" in files and any(Path(name).suffix.lower() in MEDIA for name in files)
            finals = _final_files(folder)
            # 这些目录本身是“混合托盘”：里面放着多个主题的最终文件。不能把整个托盘
            # 当成一个项目；逐个文件认主题，并继续往下走，收它里面的独立工程。
            if folder.name.casefold() in {"rednote", "outputs"} and not has_film and not has_index:
                for path in sorted(folder.iterdir()):
                    if not path.is_file() or path.suffix.lower() not in MEDIA | WRITING | AUDIO | IMAGES:
                        continue
                    if "make-money-buddy-1-https-github" in folder.as_posix() and "降本增效" not in path.name:
                        # 同一托盘里还混着 0071/0072 审片；它们已经有自己的口播剪辑项目。
                        continue
                    title = _clean_title(path.stem)
                    key, canonical, tags, stage = _classify(
                        title, f"{title} {path.name} {folder.as_posix()}"
                    )
                    if key.startswith("title-"):
                        continue
                    candidates.append(
                        Candidate(
                            key=key,
                            title=canonical,
                            tags=tags,
                            stage=stage,
                            source=folder.resolve(),
                            files=(path.resolve(),),
                            modified=_date(path),
                        )
                    )
                continue
            if not (has_film or has_index or finals):
                continue
            # 有工程的目录收整个目录；下面都是它的素材、脚本或工程版本，不再各自成项目。
            resolved = folder.resolve()
            if resolved not in seen:
                seen.add(resolved)
                title = _clean_title(folder.name)
                key, canonical, tags, stage = _classify(title, f"{title} {resolved.as_posix()}")
                candidates.append(
                    Candidate(
                        key=key,
                        title=canonical,
                        tags=tags,
                        stage=stage,
                        source=resolved,
                        modified=_date(finals[0] if finals else folder),
                    )
                )
            dirs[:] = []
    return candidates


def _cluster(candidates: Iterable[Candidate]) -> list[Cluster]:
    grouped: dict[str, Cluster] = {}
    for candidate in candidates:
        key = candidate.key
        current = grouped.get(key)
        if current is None:
            current = Cluster(key=key, title=candidate.title, stage=candidate.stage)
            grouped[key] = current
        current.add(candidate)
    return sorted(grouped.values(), key=lambda item: (item.modified, item.title), reverse=True)


def _project_by_archive_key(home: Path) -> dict[str, xiangmu.Project]:
    found: dict[str, xiangmu.Project] = {}
    for project in xiangmu.find(home):
        try:
            key = brain.read_field(project.path, ARCHIVE_KEY_FIELD) or ""
        except (OSError, brain.BrainError):
            key = ""
        if key:
            found[key] = project
    return found


def _content_files(source: Path, limit: int = 40) -> list[Path]:
    rows: list[Path] = []
    for current, dirs, files in os.walk(source):
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name not in SKIP_DIRS)
        for name in sorted(files):
            path = Path(current) / name
            if path.suffix.lower() in MEDIA | WRITING | IMAGES | AUDIO:
                rows.append(path)
                if len(rows) >= limit:
                    return rows
    return rows


def _kind(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in MEDIA:
        return "视频版本"
    if suffix in WRITING:
        return "文稿与字幕"
    if suffix in AUDIO:
        return "配音与音频"
    if suffix in IMAGES:
        return "封面与图片"
    return "文件"


def _relative_home(path: Path, home: Path) -> str:
    try:
        return path.resolve().relative_to(home.resolve()).as_posix()
    except (OSError, ValueError):
        return str(path.resolve())


def _html_for(home: Path, project: xiangmu.Project, cluster: Cluster) -> str:
    esc = html.escape
    sections: list[str] = []
    all_files: list[tuple[Path, Path]] = []
    for source, selected in sorted(cluster.sources.items()):
        rows_all = _content_files(source)
        rows = rows_all if selected is None else sorted(selected)
        for path in rows:
            all_files.append((source, path))
        source_items = "".join(
            f"<li><span>{esc(_kind(path))}</span><code>{esc(_relative_home(path, home))}</code>"
            f"<small>{esc(_date(path))}</small></li>"
            for path in rows
        )
        sections.append(
            "<section>"
            f"<h2>{'原工程目录' if selected is None else '原目录里的这件作品'}</h2>"
            f"<p><code>{esc(_relative_home(source, home))}</code></p>"
            + (f'<ul class="files">{source_items}</ul>' if source_items else '<p class="none">这个目录里没有可列出的成片或文稿。</p>')
            + "</section>"
        )
    linked = []
    for manifest_path in sorted(cluster.manifests):
        try:
            data = deliverable.read_manifest(manifest_path)
        except deliverable.DeliverableError:
            continue
        linked.append(
            f"<li><strong>{esc(str(data.get('标题') or manifest_path.parent.name))}</strong>"
            f"<small>{esc(str(data.get('类型') or ''))} · {esc(str(data.get('日期') or ''))} · "
            f"{esc(manifest_path.parent.parent.name)}/{esc(manifest_path.parent.name)}</small></li>"
        )
    linked_section = (
        '<section><h2>工作台里已有的交付物</h2><ul class="files">' + "".join(linked) + "</ul></section>"
        if linked
        else ""
    )
    counts: dict[str, int] = defaultdict(int)
    for _, path in all_files:
        counts[_kind(path)] += 1
    facts = "".join(f'<div><b>{count}</b><span>{esc(name)}</span></div>' for name, count in counts.items())
    if not facts:
        facts = "<div><b>0</b><span>工作台原交付物</span></div>"
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(project.title)} · 作品档案</title>
<link rel="icon" href="{theme.logo_data_uri()}">
<style>
:root{{--ink:#1d2922;--muted:#68756d;--line:#dce4dd;--paper:#fbfcfa;--green:#1f684d;--soft:#eaf4ee}}
*{{box-sizing:border-box}} body{{margin:0;background:var(--paper);color:var(--ink);font:16px/1.65 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
main{{max-width:980px;margin:0 auto;padding:54px 28px 90px}} .eyebrow{{color:var(--green);font-weight:700;letter-spacing:.08em}}
h1{{font-size:clamp(30px,5vw,52px);line-height:1.15;margin:12px 0 18px}} h2{{font-size:20px;margin:0 0 10px}}
.lead{{color:var(--muted);max-width:720px;font-size:18px}} .facts{{display:flex;gap:12px;flex-wrap:wrap;margin:28px 0 38px}}
.facts div{{background:white;border:1px solid var(--line);border-radius:14px;padding:12px 18px;min-width:120px}} .facts b{{font-size:23px;display:block;color:var(--green)}}
section{{background:#fff;border:1px solid var(--line);border-radius:18px;padding:22px;margin:16px 0}} code{{font:13px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;overflow-wrap:anywhere;color:#35453b}}
.files{{list-style:none;padding:0;margin:14px 0 0}} .files li{{display:grid;grid-template-columns:110px minmax(0,1fr) auto;gap:12px;padding:11px 0;border-top:1px solid var(--line);align-items:baseline}}
.files span,.files small{{color:var(--muted);font-size:13px}} .none{{color:var(--muted)}} @media(max-width:680px){{main{{padding:30px 16px 60px}}.files li{{grid-template-columns:1fr;gap:3px}}}}
</style>
</head>
<body><main>
<div class="eyebrow">作品档案 · {esc(project.serial)}</div>
<h1>{esc(project.title)}</h1>
<p class="lead">这里把同一主题的口播稿、配音、动画工程、成片和封面归到一起。材料继续留在原来的目录，工作台只建立索引，不复制大文件。</p>
<div class="facts">{facts}</div>
{''.join(sections)}
{linked_section}
<section><h2>归档说明</h2><p>项目阶段：{esc(project.stage)}。标签：{esc('、'.join(cluster.tags) or '作品')}。这份档案可重复刷新；原目录里的文件移动后，重新归档会按原目录更新索引。</p></section>
</main></body></html>
"""


def _write_archive(home: Path, project: xiangmu.Project, cluster: Cluster) -> Path:
    name = f"{project.serial}-v{ARCHIVE_VERSION}"
    manifest: dict[str, object] = {
        "标题": f"《{project.title}》作品档案",
        "类型": ARCHIVE_KIND,
        "阶段": cluster.stage,
        "日期": brain.today(),
        "入口文件": "index.html",
        "skill": ARCHIVE_SKILL,
        "版本": ARCHIVE_VERSION,
        "编号": project.serial,
        "大脑页面": [f"brain/xiangmu/{project.serial}.md"],
        "项目": project.serial,
        "摘要": f"收录 {len(cluster.sources)} 个原目录和 {len(cluster.manifests)} 份工作台交付物。",
    }
    try:
        return deliverable.write(home, ARCHIVE_SKILL, name, manifest, _html_for(home, project, cluster)) / deliverable.MANIFEST
    except deliverable.DeliverableError as error:
        raise CodexImportError(str(error)) from error


def _remember_sources(home: Path, project: xiangmu.Project, cluster: Cluster) -> None:
    """留下「哪些原目录属于哪个项目」的机器索引，给对话和后续增长动作对上号。

    这是内部索引，不替代会员可读的项目页；只记目录，不复制、不移动任何作品文件。
    """
    path = home / SOURCE_INDEX
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    project_index = data.get("项目")
    projects: dict[str, Any] = project_index if isinstance(project_index, dict) else {}
    previous_project = projects.get(project.serial)
    old: dict[str, Any] = previous_project if isinstance(previous_project, dict) else {}
    previous_dirs = old.get("目录")
    old_dirs: list[Any] = previous_dirs if isinstance(previous_dirs, list) else []
    directories = {str(item) for item in old_dirs if isinstance(item, str)}
    for source in cluster.sources:
        try:
            directories.add(str(source.resolve()))
        except OSError:
            directories.add(str(source))
    projects[project.serial] = {
        "标题": project.title,
        "归档键": cluster.key,
        "目录": sorted(directories),
        "更新": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"版本": 1, "更新时间": datetime.now().strftime("%Y-%m-%d %H:%M"), "项目": projects}
        atomic.write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    except OSError:
        # 索引只是给后续补齐用的线索，没记住不能挡住已经把项目页和作品档案做好。
        return


def _set_key(home: Path, project: xiangmu.Project, key: str) -> None:
    try:
        text = project.path.read_text(encoding="utf-8-sig", errors="replace")
        updated = brain.set_field(text, ARCHIVE_KEY_FIELD, key)
        brain.write(project.path, updated)
    except (OSError, brain.BrainError) as error:
        raise CodexImportError(f"项目 {project.serial} 的归档标记没写进去：{error}") from error


def import_codex(
    home: Path,
    roots: Sequence[Path] | None = None,
    *,
    dry_run: bool = False,
) -> ImportReport:
    """扫描给定工作目录，把相关内容稳定地归成一个主题一个项目。"""
    home = home.resolve()
    supplied = roots or (
        Path.home() / "Documents" / "ChatGPT",
        Path.home() / "Documents" / "Codex",
    )
    clean_roots = tuple(Path(root).expanduser().resolve() for root in supplied if Path(root).expanduser().is_dir())
    report = ImportReport(roots=clean_roots, dry_run=dry_run)
    candidates = [*_manifest_candidates(home), *_source_candidates(clean_roots)]
    clusters = _cluster(candidates)
    if not clusters:
        return report
    existing = _project_by_archive_key(home)
    by_title = {project.title: project for project in xiangmu.find(home)}

    for cluster in clusters:
        project = existing.get(cluster.key) or by_title.get(cluster.title)
        action = "unchanged"
        if project is None:
            action = "created"
            if not dry_run:
                project = xiangmu.new(
                    home,
                    cluster.title,
                    stage=cluster.stage if cluster.stage in xiangmu.STAGES else "制作",
                    tags=[*cluster.tags, ARCHIVE_TAG],
                )
                _set_key(home, project, cluster.key)
                by_title[project.title] = project
        elif not dry_run:
            action = "updated"
            _set_key(home, project, cluster.key)
            # 不重写用户手工改过的标题；阶段只前进，由项目自己的工具维护。
        if dry_run:
            report.records.append(
                ImportRecord(action="created" if project is None else "unchanged", serial=project.serial if project else "待分配", title=cluster.title, sources=len(cluster.sources), deliverables=len(cluster.manifests))
            )
            continue
        assert project is not None
        try:
            archive = _write_archive(home, project, cluster)
            _remember_sources(home, project, cluster)
            # 先挂上原有交付物，再挂作品档案；这样时间线和阶段都从项目自己的聚合逻辑来。
            for manifest_path in sorted(cluster.manifests):
                xiangmu.attach(home, project, manifest=manifest_path)
            xiangmu.attach(home, project, manifest=archive)
            project = xiangmu.page(home, project)
        except (xiangmu.XiangmuError, deliverable.DeliverableError, OSError) as error:
            raise CodexImportError(f"《{cluster.title}》没归进项目库：{error}") from error
        report.records.append(
            ImportRecord(
                action=action,
                serial=project.serial,
                title=project.title,
                sources=len(cluster.sources),
                deliverables=len(cluster.manifests) + 1,
            )
        )
    return report


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把 Codex 里做过的自媒体作品归入工作台项目库")
    parser.add_argument("--root", action="append", dest="roots", help="要扫描的工作目录，可重复；默认扫描 Documents/ChatGPT 和 Documents/Codex")
    parser.add_argument("--dry-run", action="store_true", help="只盘点，不写项目")
    parser.add_argument("--json", action="store_true", help="用 JSON 输出清单")
    args = parser.parse_args(argv)
    try:
        report = import_codex(Path.home(), [Path(item) for item in args.roots] if args.roots else None, dry_run=args.dry_run)
    except CodexImportError as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.json:
        import json

        print(json.dumps([{"动作": row.action, "编号": row.serial, "标题": row.title, "原目录": row.sources, "交付物": row.deliverables} for row in report.records], ensure_ascii=False, indent=2))
    else:
        print(report.summary())
        for row in report.records:
            print(f"  {row.serial}  {row.title}  （{row.sources} 个原目录，{row.deliverables} 份交付物）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
