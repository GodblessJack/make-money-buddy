"""提示词：三级检索（精选模板 → 分类索引 → 五段结构组装）、五段组装与音频驱动删台词。

只测对外行为：运行启动脚本看到什么、检索结果来自哪个文件、组装出来的 prompt 长什么样。
全部离线——脚本不联网，测试也不发网络请求；启动脚本顺手查更新的那一步在假家目录里先记成「今天查过了」。
"""

from __future__ import annotations

import json
import re
import shutil
import socket
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest
from helpers import REPO_ROOT, RunResult, run_python

from mmb import tishici

SKILL_DIR = REPO_ROOT / "skills" / "zhizuo" / "mmb-tishici"
SCRIPT = SKILL_DIR / "scripts" / "tishici.py"
INDEX = SKILL_DIR / "references" / "index.json"
TEMPLATE_FILES = (
    "template-talking-head.md",
    "template-interview.md",
    "template-walking-vlog.md",
)


@pytest.fixture
def tishici_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的提示词启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def load_index() -> dict[str, object]:
    return cast(dict[str, object], json.loads(INDEX.read_text(encoding="utf-8")))


def numeric_headings(path: Path) -> list[str]:
    """模板文件里「## 1. …」这样的条目名（去掉开头的 ## ）。"""
    return [
        line[3:]
        for line in path.read_text(encoding="utf-8").splitlines()
        if re.match(r"^## \d+\. ", line)
    ]


# ---- 第一级：精选模板 ----


def test_带货口播_命中精选层_UGC六段结构(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("带货口播")

    assert result.code == 0, result.output
    assert "第一级" in result.output and "精选模板" in result.output, result.output
    assert "UGC creator review 六段结构" in result.output, result.output
    assert "references/template-talking-head.md" in result.output, result.output


def test_街头访谈_命中精选层_问题阶梯(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("街头访谈")

    assert result.code == 0, result.output
    assert "第一级" in result.output and "问题阶梯" in result.output, result.output
    assert "references/template-interview.md" in result.output, result.output


def test_走路跟拍_vlog_命中精选层(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("走路跟拍vlog")

    assert result.code == 0, result.output
    assert "第一级" in result.output and "前后摄翻转" in result.output, result.output
    assert "references/template-walking-vlog.md" in result.output, result.output


# ---- 第二级：分类索引 ----


def test_纪录片访谈_精选没有_落到分类索引(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("纪录片访谈")

    assert result.code == 0, result.output
    assert "第二级" in result.output and "分类索引" in result.output, result.output
    assert "90 年代纪录片访谈" in result.output, result.output


def test_分类索引能模糊匹配_纪录片式访谈(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("纪录片式访谈")

    assert result.code == 0, result.output
    assert "第二级" in result.output, result.output
    assert "90 年代纪录片访谈" in result.output, result.output


# ---- 第三级：五段结构组装 ----


def test_精选与索引都没有_用五段结构组装(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("方言教学小剧场")

    assert result.code == 0, result.output
    assert "第三级" in result.output and "五段结构组装" in result.output, result.output
    for heading in ("① 人物锁定段", "② 场景光线", "③ 镜头语言", "④ 动作节拍", "⑤ 约束尾"):
        assert heading in result.output, result.output


def test_显式指定类型_空查询也能给精选模板(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("--type", "访谈")

    assert result.code == 0, result.output
    assert "第一级" in result.output and "播客主持" in result.output, result.output


def test_只说类型词加提示词_也按类型摆模板(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("访谈提示词")

    assert result.code == 0, result.output
    assert "第一级" in result.output and "播客主持" in result.output, result.output


def test_精选层只摆命中的那一节_不把整份模板文件重复三遍(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("UGC creator review 墨镜")

    assert result.code == 0, result.output
    assert "## 1. UGC creator review 六段结构" in result.output, result.output
    assert "## 2. 数字人口播 persona 模板" not in result.output, result.output


def test_音频驱动检索_精选模板里的整行台词被删掉(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("街头访谈", "--audio-driven")

    assert result.code == 0, result.output
    assert 'Interviewer: "' not in result.output, result.output
    assert 'Interviewee: "' not in result.output, result.output
    assert "Beat 1 (0-5s)" in result.output, result.output


# ---- 五段结构组装：顺序与音频驱动 ----


def test_五段结构顺序固定() -> None:
    prompt = tishici.assemble_prompt("口播", skill_dir=SKILL_DIR)

    labels = ("① 人物锁定段", "② 场景光线", "③ 镜头语言", "④ 动作节拍与台词", "⑤ 约束尾")
    positions = [prompt.index(label) for label in labels]
    assert positions == sorted(positions), prompt


def test_场景预设_走路会换掉镜头与光线() -> None:
    prompt = tishici.assemble_prompt("跟拍", scene="走路", skill_dir=SKILL_DIR)

    assert "camera pace matches walking pace" in prompt
    assert "auto exposure visibly re-adjusting" in prompt


def test_普通模式_台词内嵌动作节拍() -> None:
    prompt = tishici.assemble_prompt(
        "口播",
        beats=("0-2s: 人物对镜头微笑，举起产品", "2-6s: 镜头切近，手指产品细节"),
        lines=("大家好，这是我用了两周的东西", "最让我意外的是这个部分"),
        skill_dir=SKILL_DIR,
    )

    assert "④ 动作节拍与台词" in prompt
    assert "大家好，这是我用了两周的东西" in prompt
    assert "最让我意外的是这个部分" in prompt


def test_音频驱动模式_台词段整段删掉_动作保留() -> None:
    prompt = tishici.assemble_prompt(
        "口播",
        beats=("0-2s: 人物对镜头微笑，举起产品", "2-6s: 镜头切近，手指产品细节"),
        lines=("大家好，这是我用了两周的东西", "最让我意外的是这个部分"),
        audio_driven=True,
        skill_dir=SKILL_DIR,
    )

    assert "大家好，这是我用了两周的东西" not in prompt
    assert "最让我意外的是这个部分" not in prompt
    assert "④ 动作节拍" in prompt and "台词交给音频链路" in prompt
    assert "0-2s: 人物对镜头微笑，举起产品" in prompt
    assert "2-6s: 镜头切近，手指产品细节" in prompt


def test_命令行组装_音频驱动不写台词(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("--assemble", "--type", "口播", "--line", "第一句台词", "--audio-driven")

    assert result.code == 0, result.output
    assert "第一句台词" not in result.output, result.output
    assert "台词交给音频链路" in result.output, result.output


def test_删台词行_只删一眼能认出的台词与说话人标签() -> None:
    text = "\n".join(
        [
            "人物站在窗边，对着镜头微笑。",
            'Interviewer: "你昨天吃蔬菜了吗？"',
            'Interviewee: "呃……好像没有。"',
            '"Okay, these are way nicer than I expected."',
            '"欢迎大家来尝试我们家新出的音响"，',
            'She says: "And they are ridiculously light."',
            "镜头保持不动，手放低。",
        ]
    )

    cleaned = tishici.remove_dialogue(text)

    assert "你昨天吃蔬菜了吗" not in cleaned
    assert "好像没有" not in cleaned
    assert "way nicer" not in cleaned
    assert "欢迎大家来尝试" not in cleaned
    assert "ridiculously light" not in cleaned
    assert "人物站在窗边，对着镜头微笑。" in cleaned
    assert "镜头保持不动，手放低。" in cleaned


# ---- 索引与随包内容的完整性 ----


def test_每一条精选模板索引都指向包里真的文件与章节() -> None:
    index = load_index()
    entries = index["精选模板"]
    assert isinstance(entries, list) and len(entries) == 14

    for entry in entries:
        assert isinstance(entry, dict)
        path = SKILL_DIR / str(entry["文件"])
        assert path.is_file(), f"{entry['编号']} 指向的文件不在包里：{path}"
        text = path.read_text(encoding="utf-8")
        assert f"## {entry['小节']}" in text, f"{entry['编号']} 的章节在文件里找不到：{entry['小节']}"


def test_模板文件里的每一条全文都进了索引_没有漏收() -> None:
    index = load_index()
    raw = index["精选模板"]
    assert isinstance(raw, list)
    indexed = {str(entry["小节"]) for entry in raw if isinstance(entry, dict)}

    found: set[str] = set()
    for name in TEMPLATE_FILES:
        path = SKILL_DIR / "references" / name
        assert path.is_file(), f"随包的模板文件不见了：{name}"
        found.update(numeric_headings(path))

    assert found == indexed, f"模板文件里有、索引里没有：{sorted(found - indexed)}；反过来：{sorted(indexed - found)}"


def test_分类索引的四列条目数没有丢() -> None:
    index = load_index()
    section = index["分类索引"]
    assert isinstance(section, dict)
    expected = section["条目数"]
    entries = tishici.catalog_entries(SKILL_DIR, index)

    assert expected == 41 and len(entries) == expected, f"索引写着 {expected} 条，实际读到 {len(entries)} 条"


def test_分类索引与结构参考都在包里() -> None:
    index = load_index()
    for item in ("分类索引", "五段结构", "模型差异", "踩坑"):
        section = index[item]
        assert isinstance(section, dict)
        assert (SKILL_DIR / str(section["文件"])).is_file(), f"{item} 指向的文件不在包里"

    catalog_section = index["分类索引"]
    assert isinstance(catalog_section, dict)
    catalog = (SKILL_DIR / str(catalog_section["文件"])).read_text(encoding="utf-8")
    categories = catalog_section["分类"]
    assert isinstance(categories, list)
    for category in categories:
        assert f"## {category}" in catalog or str(category) in catalog, f"分类索引里缺少分类：{category}"


def test_索引自检命令_真身仓库全绿(tishici_cli: Callable[..., RunResult]) -> None:
    result = tishici_cli("--check")

    assert result.code == 0, result.output
    assert "14 条精选模板" in result.output and "索引完整" in result.output, result.output


def test_自检能发现坏掉的索引(tmp_path: Path) -> None:
    broken = tmp_path / "skill"
    (broken / "references").mkdir(parents=True)
    (broken / "references" / "index.json").write_text(
        json.dumps(
            {
                "精选模板": [
                    {
                        "编号": "x-01",
                        "标题": "不存在的模板",
                        "文件": "references/template-missing.md",
                        "小节": "1. 不存在的模板",
                        "类型": "口播",
                        "模型": [],
                        "关键词": [],
                        "摘要": "",
                    }
                ],
                "分类索引": {"文件": "references/catalog.md", "分类": []},
                "五段结构": {"文件": "references/structure.md"},
                "模型差异": {"文件": "references/by-model.md"},
                "踩坑": {"文件": "references/failure-modes.md"},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    problems = tishici.check_index(broken)

    assert problems, "索引指向不存在的文件，自检却没说有问题"


def test_自检能发现混进来的二进制文件(tmp_path: Path) -> None:
    broken = tmp_path / "skill"
    shutil.copytree(SKILL_DIR, broken)
    (broken / "references" / "封面.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    problems = tishici.check_index(broken)

    assert any("二进制" in problem for problem in problems), problems


def test_自检能发现超过体积预算(tmp_path: Path) -> None:
    broken = tmp_path / "skill"
    shutil.copytree(SKILL_DIR, broken)
    (broken / "references" / "撑大的说明.md").write_bytes(b"x" * (tishici.MAX_BYTES + 1))

    problems = tishici.check_index(broken)

    assert any("体积预算" in problem for problem in problems), problems


# ---- 不联网、提示是中文 ----


def test_检索不打开任何网络连接(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("提示词检索不该联网")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)

    result = tishici.search(SKILL_DIR, "带货口播")

    assert result.featured, "带货口播应当命中精选模板"
