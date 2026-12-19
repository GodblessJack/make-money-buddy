"""素材库 skill（mmb-sucai）的启动脚本：端到端离线测试。

只测对外行为——在假的家目录里运行启动脚本，看中文输出与大脑 `sucai/` 里出现了什么。
绝不碰真实的 ~/.mmb、~/.claude、~/.codex；启动脚本开头会顺手查一次更新，测试里先把
「今天查过了」的记录写好，再封住 git 的网络传输——测试不发网络请求。
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, make_link, run_python

SCRIPT = REPO_ROOT / "skills" / "zhizuo" / "mmb-sucai" / "scripts" / "sucai.py"
BRAIN = Path(".mmb") / "brain"
SUCAI = BRAIN / "sucai"


@pytest.fixture
def sucai_skill(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的素材库启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def library(home: Path, name: str = "素材") -> Path:
    folder = home / name
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def assets(home: Path) -> list[Path]:
    return sorted((home / SUCAI).glob("*/main.md"))


def identifier_from(home: Path) -> str:
    found = assets(home)
    assert found, "素材库里应该有建档的资产页"
    return found[0].parent.name


# ---- 文档（PDF/Word）：扫描、坏文件提示、写内容与搜索 ----


def make_pdf(path: Path) -> Path:
    path.write_bytes(b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<<>>\n%%EOF\n")
    return path


def make_docx(path: Path) -> Path:
    xml = '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body/></w:document>'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("word/document.xml", xml)
    return path


def test_扫描文档_按文档类汇报_坏文件说清(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    make_pdf(folder / "品牌手册.pdf")
    make_docx(folder / "口播提纲.docx")
    (folder / "坏文件.pdf").write_bytes(b"bad pdf")

    result = sucai_skill("import", str(folder), "--first", "10")

    assert result.code == 0, result.output
    assert "扫描结果：共 3 条素材" in result.output, result.output
    assert "文档 3 条（docx、pdf）" in result.output, result.output
    assert "坏文件.pdf" in result.output and "PDF" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert len(assets(home)) == 2, "坏文件不建档，好文档照常建档"

    listing = sucai_skill("list")
    assert listing.code == 0 and "文档 2 条" in listing.output, listing.output


def test_文档_写完摘要正文后按内容搜到(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    pdf = make_pdf(folder / "品牌手册.pdf")
    assert sucai_skill("import", str(pdf)).code == 0
    identifier = identifier_from(home)

    described = sucai_skill(
        "describe",
        identifier,
        "--摘要",
        "品牌手册的一句话摘要",
        "--正文",
        "正文里写着早餐店的定价策略。",
        "--标签",
        "品牌,早餐",
    )
    assert described.code == 0, described.output
    assert "摘要" in described.output and "正文" in described.output, described.output

    found = sucai_skill("search", "定价策略")
    assert found.code == 0 and identifier in found.output, found.output
    assert str(pdf.resolve()) in found.output, found.output

    by_summary = sucai_skill("search", "一句话摘要")
    assert by_summary.code == 0 and identifier in by_summary.output, by_summary.output


def test_帮助提到文档与摘要正文(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    result = sucai_skill("--help")
    assert result.code == 0, result.output
    for word in ("文档", "PDF", "Word", "--摘要", "--正文"):
        assert word in result.output, (word, result.output)


# ---- 空库、帮助与参数 ----


def test_不带参数_空库说清楚下一步_不改会员的东西(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    result = sucai_skill()

    assert result.code == 0, result.output
    assert "素材库里还没有素材" in result.output, result.output
    assert "问会员素材放在哪个文件夹" in result.output, result.output
    assert "import" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not (home / SUCAI).exists(), "看一眼素材库不该建目录、改东西"


def test_帮助与乱写子命令_说中文不甩traceback(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    result = sucai_skill("--help")
    assert result.code == 0, result.output
    assert "用法" in result.output and "import" in result.output and "search" in result.output, result.output
    assert "Traceback" not in result.output, result.output

    result = sucai_skill("不认识")
    assert result.code == 1, result.output
    assert "问题" in result.output, result.output
    assert "Traceback" not in result.output, result.output


# ---- 扫描、建档、汇报、排队 ----


def test_扫描文件夹_逐条建档_汇报条数与类型格式(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    (folder / "早餐.txt").write_text("早餐店门口排队的客人很多，蒸笼冒着热气。", encoding="utf-8")
    (folder / "运动.md").write_text("# 晨跑\n\n五公里配速记录。", encoding="utf-8")
    (folder / "照片.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9")

    result = sucai_skill("import", str(folder))

    assert result.code == 0, result.output
    assert "素材库：先处理了 3 条" in result.output, result.output
    assert "扫描结果：共 3 条素材" in result.output, result.output
    assert "文本 2 条（md、txt）" in result.output, result.output
    assert "图片 1 条（jpg）" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert len(assets(home)) == 3, "三类文件都该逐条建档"

    listing = sucai_skill("list")
    assert listing.code == 0, listing.output
    assert "素材库里现在有 3 条素材" in listing.output, listing.output
    assert "文本 2 条" in listing.output and "图片 1 条" in listing.output, listing.output


def test_素材多时先处理最近几条_其余排队_队列接着处理(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    (folder / "甲.txt").write_text("第一条素材。", encoding="utf-8")
    (folder / "乙.txt").write_text("第二条素材。", encoding="utf-8")

    result = sucai_skill("import", str(folder), "--first", "1")

    assert result.code == 0, result.output
    assert "队列里还排着 1 条" in result.output, result.output
    assert "扫描结果：共 2 条素材：文本 2 条（txt）。" in result.output, result.output
    assert len(assets(home)) == 1, "默认一次只处理先给的几条"

    processed = sucai_skill("queue")
    assert processed.code == 0, processed.output
    assert "队列处理完：成了 1 条" in processed.output, processed.output
    assert len(assets(home)) == 2, "队列里的素材接着建档"
    assert not (home / SUCAI / "queue.json").exists(), "队列空了就该清掉"


def test_重复扫描同一文件不重复建档(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    (folder / "重复.txt").write_text("重复扫描看看。", encoding="utf-8")

    first = sucai_skill("import", str(folder))
    second = sucai_skill("import", str(folder))

    assert first.code == 0, first.output
    assert second.code == 0, second.output
    assert len(assets(home)) == 1, "同一条素材只占一个档案"


def test_空文件夹与不存在的路径_说人话不甩traceback(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    empty = library(home, "空文件夹")
    missing = home / "根本没有这个文件夹"

    result = sucai_skill("import", str(empty))
    assert result.code == 1, result.output
    assert "没找到素材" in result.output, result.output
    assert "Traceback" not in result.output, result.output

    result = sucai_skill("import", str(missing))
    assert result.code == 1, result.output
    assert "找不到" in result.output and "路径" in result.output, result.output
    assert "Traceback" not in result.output, result.output


# ---- 描述、标签、列出来、搜索 ----


def test_扫描后写描述标签_列出来并按词搜索(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    folder = library(home)
    source = folder / "早餐.txt"
    source.write_text("早餐店门口排队的客人很多，蒸笼冒着热气。", encoding="utf-8")
    assert sucai_skill("import", str(folder)).code == 0

    identifier = identifier_from(home)
    described = sucai_skill(
        "describe", identifier, "--描述", "早餐店门口排队与蒸笼冒热气", "--标签", "早餐,美食,小店"
    )

    assert described.code == 0, described.output
    assert identifier in described.output and "描述" in described.output and "标签" in described.output, described.output
    page = (home / SUCAI / identifier / "main.md").read_text(encoding="utf-8")
    assert "早餐店门口排队与蒸笼冒热气" in page and "早餐" in page and "美食" in page, page

    listing = sucai_skill("list")
    assert listing.code == 0, listing.output
    assert identifier in listing.output, listing.output
    assert "文本 1 条（txt）" in listing.output, listing.output

    found = sucai_skill("search", "早餐")
    assert found.code == 0, found.output
    assert identifier in found.output, found.output
    assert str(source.resolve()) in found.output, found.output
    assert "标签" in found.output and "描述" in found.output, found.output

    missing = sucai_skill("search", "不存在的词")
    assert missing.code == 0, missing.output
    assert "没找到" in missing.output, missing.output


def test_指定home参数_读写那个家目录(home: Path, sucai_skill: Callable[..., RunResult]) -> None:
    other = home / "另一个家"
    other.mkdir()
    folder = library(home)
    (folder / "素材.txt").write_text("另一条文本。", encoding="utf-8")

    result = sucai_skill("import", str(folder), "--home", str(other))

    assert result.code == 0, result.output
    assert list((other / SUCAI).glob("*/main.md")), "素材该建在指定的家目录里"
    assert not (home / SUCAI).exists(), "不该碰默认家目录里的素材库"


# ---- 穿过链接调用 ----


def test_通过链接调用启动脚本_也找得到仓库并出中文(home: Path) -> None:
    entry = home / ".claude" / "skills" / "mmb-sucai"
    entry.parent.mkdir(parents=True)
    make_link(REPO_ROOT / "skills" / "zhizuo" / "mmb-sucai", entry)
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    result = run_python(entry / "scripts" / "sucai.py", cwd=home)

    assert result.code == 0, result.output
    assert "素材库里还没有素材" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert re.search(r"素材库", result.output), result.output
