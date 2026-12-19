"""报告：把 Markdown 主稿渲染成一页自包含的报告，写成交付物。只测对外行为——命令的输出、交付物目录里出现了什么。

一律在假的家目录里跑，测试不发网络请求（启动脚本开头的「顺手查更新」照老规矩封住）。
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT, RunResult, run_python
from mmb import baogao as baogao_engine
from mmb import deliverable

SCRIPT = REPO_ROOT / "skills" / "fupan" / "mmb-baogao" / "scripts" / "baogao.py"
DELIVERABLES = Path(".mmb") / "deliverables" / "mmb-baogao"

SAMPLE = """# 十一月复盘

先说结论：首发数据一般，三日回暖。

## 数据

<!-- report:metrics -->
| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 首日播放 | 1,204 | 发布 24 小时 |
| 三日播放 | 5,630 | |

<!-- report:table daily -->
| 日期 | 播放 | 点赞 |
| --- | ---: | ---: |
| 第一天 | 1204 | 88 |
| 第二天 | 2310 | 140 |
| 第三天 | 2116 | 96 |

```report-chart
{"type":"bar","title":"三日播放","table":"daily","label":"日期","values":["播放"],"unit":"次"}
```

```report-chart
{"type":"line","title":"点赞走势","table":"daily","label":"日期","values":["点赞"]}
```

> [!IMPORTANT]
> **主要结论：** 开头的钩子留住了人。

## 细节

- 第一条
- 第二条
  - 里层的一条
- 第三条

1. 先做
2. 再做

行里有点 `code`、**加粗**、*倾斜*、~~删掉~~，和一个[链接](https://example.com)。

```
代码块 <不会被转义的东西也转义>
```

---

| 没起名的表 | 也能渲染 |
| --- | --- |
| 1 | 2 |
"""


@pytest.fixture
def baogao(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的报告启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def write_md(folder: Path, text: str = SAMPLE, name: str = "复盘.md") -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def html_of(home: Path, name: str) -> str:
    return (home / DELIVERABLES / name / "index.html").read_text(encoding="utf-8")


def test_把主稿渲染成一页自包含的报告_写成交付物(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path)))

    assert result.code == 0, result.output
    placed = home / DELIVERABLES / "001-v1"
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        "标题": "十一月复盘",
        "类型": "报告",
        "日期": manifest["日期"],
        "入口文件": "index.html",
        "skill": "mmb-baogao",
        "版本": 1,
        "编号": "001",
        "大脑页面": [],
        "来源": str(tmp_path / "复盘.md"),  # 照它认出「同一份报告」：再渲染是下一版
    }, manifest
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)
    for wanted in (
        "十一月复盘",  # 标题
        "首发数据一般",  # 正文
        "报告目录",  # 目录
        "首日播放",  # 指标卡片
        "1,204",
        "<svg",  # 两张图
        "三日播放",
        "<polyline",  # 折线
        "主要结论",  # 提示引用
        "里层的一条",  # 嵌套列表
        "<code>code</code>",
        "<strong>加粗</strong>",
        "<em>倾斜</em>",
        "<del>删掉</del>",
        'href="https://example.com"',  # 链接：会员点了才跳走，可以指出去
        "代码块 &lt;不会被转义的东西也转义&gt;",
        "没起名的表",
    ):
        assert wanted in html, wanted
    assert "install.py workbench" in result.output, result.output  # 告诉会员去工作台看


def test_同一份报告再渲染_是下一版_旧的不动(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    source = write_md(tmp_path)
    assert baogao(str(source)).code == 0
    before = html_of(home, "001-v1")

    result = baogao(str(source))

    assert result.code == 0, result.output
    assert html_of(home, "001-v1") == before
    assert (home / DELIVERABLES / "001-v2" / "index.html").is_file()


def test_新的一份报告_编号接着往下排(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    assert baogao(str(write_md(tmp_path, name="一.md"))).code == 0

    result = baogao(str(write_md(tmp_path, name="二.md")))

    assert result.code == 0, result.output
    assert (home / DELIVERABLES / "002-v1" / "index.html").is_file()


def test_用编号改一份旧报告_存成它的下一版(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    assert baogao(str(write_md(tmp_path, name="一.md"))).code == 0

    result = baogao(str(write_md(tmp_path, "# 改过的复盘\n\n新结论。\n", name="二.md")), "--编号", "1")

    assert result.code == 0, result.output
    assert (home / DELIVERABLES / "001-v2" / "index.html").is_file()


def test_关联的大脑页面写进清单(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path)), "--大脑页面", "brain/shipin/2026-11-30-复盘.md")

    assert result.code == 0, result.output
    manifest = json.loads((home / DELIVERABLES / "001-v1" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["大脑页面"] == ["brain/shipin/2026-11-30-复盘.md"], manifest


def test_主稿里藏的网页代码_显示成文字_不会被执行(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path, "# 复盘\n\n<script>alert(1)</script>\n\n正文。\n")))

    assert result.code == 0, result.output
    html = html_of(home, "001-v1")
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html, html
    assert deliverable.self_contained(html) == []


def test_图表的配置不对_如实说_什么都不写(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    bad = """# 复盘

<!-- report:table t -->
| 日 | 量 |
| --- | --- |
| 一 | 72.1 GB |

```report-chart
{"type":"bar","title":"图","table":"t","label":"日","values":["量"],"单位":"次"}
```
"""
    result = baogao(str(write_md(tmp_path, bad)))

    assert result.code == 1, result.output
    assert "单位" in result.output and "不认识" in result.output, result.output  # 配置里有不认识的键
    assert "Traceback" not in result.output
    assert not (home / DELIVERABLES).exists()


def test_图表引用的表格不存在_如实说(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    bad = '# 复盘\n\n```report-chart\n{"type":"bar","title":"图","table":"没有这张表","label":"日","values":["量"]}\n```\n'
    result = baogao(str(write_md(tmp_path, bad)))

    assert result.code == 1 and "没有这张表" in result.output, result.output
    assert not (home / DELIVERABLES).exists()


def test_图表的数字格里混着单位_报错_不许静默省略图表(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    bad = """# 复盘

<!-- report:table t -->
| 日 | 量 |
| --- | --- |
| 一 | 72.1 GB |

```report-chart
{"type":"bar","title":"图","table":"t","label":"日","values":["量"]}
```
"""
    result = baogao(str(write_md(tmp_path, bad)))

    assert result.code == 1 and "72.1 GB" in result.output, result.output
    assert not (home / DELIVERABLES).exists()


def test_一张图里百分数与普通的数混用_报错(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    bad = """# 复盘

<!-- report:table t -->
| 日 | 转化 | 播放 |
| --- | --- | --- |
| 一 | 23.46% | 100 |

```report-chart
{"type":"bar","title":"图","table":"t","label":"日","values":["转化","播放"]}
```
"""
    result = baogao(str(write_md(tmp_path, bad)))

    assert result.code == 1 and "%" in result.output, result.output


def test_标记后面没有紧跟着表格_如实说(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path, "# 复盘\n\n<!-- report:metrics -->\n\n一段话。\n")))

    assert result.code == 1 and "表格" in result.output, result.output


def test_找不到主稿_如实说(home: Path, baogao: Callable[..., RunResult]) -> None:
    result = baogao("没有这份稿.md")

    assert result.code == 1 and "没有这份稿.md" in result.output, result.output
    assert "Traceback" not in result.output


def test_主稿里连一级标题都没有_拿文件名当标题(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path, "没有标题的一份。\n", name="十一月.md")))

    assert result.code == 0, result.output
    manifest = json.loads((home / DELIVERABLES / "001-v1" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["标题"] == "十一月", manifest


def test_同目录图片_随_files_复制进交付物_页面用文件名引用(home: Path, tmp_path: Path) -> None:
    """拆解报告的关键帧走这一条：图片由 write(…, files=…) 带进目录，页面不内联也不外链。"""
    image = tmp_path / "开场.jpg"
    image.write_bytes(b"\xff\xd8\xff\xd9")  # 内容不重要：判定看的是文件名与目录
    source = write_md(tmp_path, "# 带图报告\n\n![开场](开场.jpg)\n", name="带图.md")

    placed, title, version = baogao_engine.write(home, source, None, [], files={"开场.jpg": image})

    assert title == "带图报告" and version == 1
    assert (placed / "开场.jpg").is_file()
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert 'src="开场.jpg"' in html
    siblings = [item.name for item in placed.iterdir()]
    assert deliverable.self_contained(html, siblings) == [], deliverable.self_contained(html, siblings)


def test_报告顶部有导出PDF打印按钮_内联脚本绑定_addEventListener(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path)))

    assert result.code == 0, result.output
    html = html_of(home, "001-v1")
    assert "导出 PDF" in html or "打印" in html
    assert "addEventListener" in html
    assert "window.print" in html
    assert "onclick" not in html
    assert "@media print" in html
    # 严格过自包含检查：脚本不向外发请求、不加载别的脚本
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)


def test_主稿路径带波浪号也读得到(home: Path, baogao: Callable[..., RunResult]) -> None:
    """会员把提示里的 ~/… 原样贴上来，也要找得到文件。"""
    write_md(home)

    result = baogao("~/复盘.md")

    assert result.code == 0, result.output
    assert (home / DELIVERABLES / "001-v1" / "index.html").is_file()


def test_报告新视觉_共享设计系统自包含_可见文字通过文案守卫(home: Path, baogao: Callable[..., RunResult], tmp_path: Path) -> None:
    result = baogao(str(write_md(tmp_path)))

    assert result.code == 0, result.output
    html = html_of(home, "001-v1")
    text = visible_text(html)
    assert_copy_clean(text, "报告")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "Make Money Buddy", "报告"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html  # 旧主题的蓝色与灰底没有残留
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)
    assert "http://" not in html and "https://example.com" in html  # 外链只在会员自己写的链接里
