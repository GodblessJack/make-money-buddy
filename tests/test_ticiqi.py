"""提词器：把大脑里的一版逐字稿导入工作台里的「提词器页」。

只测对外行为——运行启动脚本后看到什么、大脑与交付物目录里出现了什么。一律在假的家目录里跑；
启动脚本开头会顺手查一次更新，测试里先把「今天查过了」的记录写好，再封住 git 的网络传输。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, run_python
from copy_guard import assert_copy_clean, visible_text

SCRIPT = REPO_ROOT / "skills" / "zhizuo" / "mmb-ticiqi" / "scripts" / "ticiqi.py"
BRAIN = Path(".mmb") / "brain"
PAGES = BRAIN / "zhuizigao"
DELIVERABLES = Path(".mmb") / "deliverables" / "mmb-ticiqi"


@pytest.fixture
def ticiqi(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的提词器启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def initialize(home: Path) -> None:
    root = home / BRAIN
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        '---\n页面: "画像"\n初始化: "已完成"\n更新: "2026-12-12"\n---\n\n# 画像\n\n口吻随意。\n',
        encoding="utf-8",
    )


def write_script(home: Path, serial: str, version: int, *, title: str, body: str, stage: str = "草稿") -> Path:
    """造一页逐字稿（照 mmb-zhuizigao 存出来的样子）。"""
    folder = home / PAGES
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{serial}-v{version}.md"
    path.write_text(
        f'---\n页面: "逐字稿"\n稿号: "{serial}"\n版本: "{version}"\n标题: "{title}"\n阶段: "{stage}"\n日期: "2026-12-12"\n---\n\n'
        f"# 逐字稿：{title}\n\n## 正文\n\n{body}\n\n## 推荐标题\n\n1. {title}\n\n## 时间线\n\n- 2026-12-12 写了这一版。\n",
        encoding="utf-8",
    )
    return path


def test_不带参数_摆出大脑里的稿子与运行资产(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="进货账还在手工记？")
    write_script(home, "001", 2, title="小店主用 AI 理账", body="进货账还在手工记？", stage="已定稿")

    result = ticiqi()

    assert result.code == 0, result.output
    assert "001《小店主用 AI 理账》第 2 版（已定稿）" in result.output, result.output
    assert "有定稿" in result.output, result.output
    assert "Vosk" in result.output and "MediaPipe" not in result.output, result.output
    assert "82" in result.output or "MB" in result.output, result.output
    assert "--import" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not (home / DELIVERABLES).exists(), "只是摆出来看看，不写任何东西"


def test_默认优先已定稿_哪怕最新存的是草稿(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="定稿的这一版。", stage="已定稿")
    write_script(home, "001", 2, title="小店主用 AI 理账", body="后来随手存的新草稿。", stage="草稿")

    result = ticiqi("--import")

    assert result.code == 0, result.output
    page = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "定稿的这一版。" in page and "后来随手存的新草稿。" not in page, page
    manifest = json.loads((home / DELIVERABLES / "001-v1" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["大脑页面"] == ["brain/zhuizigao/001-v1.md"], manifest


def test_没有定稿时_取最新的一版(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="旧稿", body="旧的那一版。")
    write_script(home, "002", 1, title="新稿", body="新的那一版。")

    result = ticiqi("--import")

    assert result.code == 0, result.output
    page = (home / DELIVERABLES / "002-v1" / "index.html").read_text(encoding="utf-8")
    assert "新的那一版。" in page and "旧的那一版。" not in page, page


def test_指定稿号_导入那一稿最新的一版(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="甲稿", body="甲的正文。")
    write_script(home, "002", 1, title="乙稿", body="乙的正文。")

    result = ticiqi("--import", "001")

    assert result.code == 0, result.output
    assert (home / DELIVERABLES / "001-v1" / "index.html").is_file()
    assert not (home / DELIVERABLES / "002-v1").exists()


def test_指定稿号也优先已定稿_哪怕最新存的是草稿(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="甲稿", body="甲定稿的正文。", stage="已定稿")
    write_script(home, "001", 2, title="甲稿", body="甲后来存的新草稿。", stage="草稿")

    result = ticiqi("--import", "001")

    assert result.code == 0, result.output
    page = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "甲定稿的正文。" in page and "甲后来存的新草稿。" not in page, page


def test_提词器页_自包含_带运行资产_并记进工作日志(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 3, title="小店主用 AI 理账", body="### 钩子\n进货账还在手工记？\n\n### 办法\n让 AI 念给你听。", stage="已定稿")

    result = ticiqi("--import")

    assert result.code == 0, result.output
    folder = home / DELIVERABLES / "001-v1"
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "提词器页", manifest
    assert manifest["skill"] == "mmb-ticiqi" and manifest["编号"] == "001" and manifest["版本"] == 1, manifest
    assert manifest["大脑页面"] == ["brain/zhuizigao/001-v3.md"], manifest
    assert any(url.endswith("/vosk-model.tar.gz") for url in manifest["运行资产"]), manifest
    page = (folder / "index.html").read_text(encoding="utf-8")
    assert page.lower().startswith("<!doctype html>") and 'charset="utf-8"' in page.lower()
    assert "进货账还在手工记？" in page and "让 AI 念给你听。" in page
    assert "钩子" in page and "### 钩子" not in page, "小节名保留成一行标题，不留 Markdown 记号"
    assert "/assets/mmb-ticiqi/netguard.js" in page and "/assets/mmb-ticiqi/vosk.js" in page
    assert "window.MMB_TELEPROMPTER" in page
    log = (home / BRAIN / "log" / "2026-12.md")
    assert log.is_file() and "提词器" in log.read_text(encoding="utf-8")


def test_再导入一次_版本加一_旧的一版不动(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="第一版的正文。", stage="已定稿")
    assert ticiqi("--import").code == 0
    old = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")

    write_script(home, "001", 2, title="小店主用 AI 理账", body="第二版的正文。", stage="已定稿")
    result = ticiqi("--import")

    assert result.code == 0, result.output
    assert (home / DELIVERABLES / "001-v2" / "index.html").is_file()
    assert (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8") == old


def test_没有逐字稿_如实说先去写稿(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)

    result = ticiqi("--import")

    assert result.code == 1, result.output
    assert "还没有逐字稿" in result.output and "/mmb-zhuizigao" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_大脑没初始化_如实说先去采访(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    result = ticiqi("--import")

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert not (home / DELIVERABLES).exists()


def test_稿号不是数字_说清怎么写(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="正文。")

    result = ticiqi("--import", "第一稿")

    assert result.code == 1, result.output
    assert "稿号应该是数字" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_资产命令只检查不写页面(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    result = ticiqi("--assets")

    assert result.code == 0, result.output
    assert "运行资产" in result.output and "Vosk" in result.output, result.output
    assert not (home / DELIVERABLES).exists()


def test_提示里的工作台命令按平台写_Windows_上是_py(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from mmb import ticiqi

    monkeypatch.setattr(sys, "platform", "win32")

    text = ticiqi.brief(home, REPO_ROOT / "skills" / "zhizuo" / "mmb-ticiqi")

    assert "py install.py workbench" in text and "python3 install.py workbench" not in text


def test_逐字稿页面带_BOM_照样导入(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    """会员用记事本存过的逐字稿页面可能带 UTF-8 BOM：不能因此读不出正文。"""
    initialize(home)
    page = write_script(home, "001", 1, title="带 BOM 的稿", body="第一句。", stage="已定稿")
    page.write_bytes(b"\xef\xbb\xbf" + page.read_bytes())

    result = ticiqi("--import", "001")

    assert result.code == 0, result.output
    assert "已生成提词器页" in result.output, result.output


def test_提词器页新视觉_共享设计系统_运行资产仍同源(home: Path, ticiqi: Callable[..., RunResult]) -> None:
    initialize(home)
    write_script(home, "001", 1, title="小店主用 AI 理账", body="进货账还在手工记？", stage="已定稿")

    result = ticiqi("--import")

    assert result.code == 0, result.output
    page = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert 'class="dlv-bar topbar"' in page and "data:font/woff2;base64," in page
    for color in ("#E8B02E", "#F4EFDF", "#17220F"):
        assert color in page
    for old in ("#d9ff63", "#0b0d0d", "-apple-system"):
        assert old not in page
    assert "/assets/mmb-ticiqi/netguard.js" in page and "/assets/mmb-ticiqi/vosk.js" in page
    text = visible_text(page)
    assert "提词器" in text and "本机" not in text
    assert_copy_clean(text, "提词器页")
    assert "sourcePath" not in page and "001-v1.md" not in page
