"""选题：结合账号、对标档案与历史产出出选题，写进大脑、渲染成工作台的「选题页」。

只测对外行为——运行启动脚本看到什么、大脑里的选题页面变成什么样、交付物目录里出现了什么、
页面里能不能筛选排序搜索与导出指令。一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude。
启动脚本开头会顺手查一次更新，测试里先把「今天查过了」的记录写好，再封住 git 的网络传输——
测试不发网络请求。
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, deliverable

SCRIPT = REPO_ROOT / "skills" / "xuanti" / "mmb-xuanti" / "scripts" / "xuanti.py"
WENWEN_SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "scripts" / "wenwen.py"
SKILL = "mmb-xuanti"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables" / SKILL
VIDEO_PAGE = "brain/duibiao/视频-douyin-7123456789012345678.md"
REPORT = "deliverables/mmb-baogao/001-v1/index.html"


@pytest.fixture
def xuanti(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的选题启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def initialized(home: Path) -> Path:
    """造一个已经初始化过的大脑：账号档案、一条对标视频、一条内容记录。"""
    root = home / BRAIN
    brain.make_skeleton(home)
    user = root / "USER.md"
    brain.write(user, brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"))
    (root / "zhanghao").mkdir(exist_ok=True)
    (root / "zhanghao" / "main.md").write_text(
        '---\n页面: "账号档案"\n平台: "抖音"\n品牌名: "阿珍"\n定位: "帮小店主用 AI 省时间"\n更新: "2026-12-12"\n---\n\n'
        "# 账号档案\n\n## 档案\n\n- 主做小店主能用上的 AI 工具。\n\n## 时间线\n\n- 2026-12-12 初始化。\n",
        encoding="utf-8",
    )
    (root / "duibiao").mkdir(exist_ok=True)
    (root / "duibiao" / "视频-douyin-7123456789012345678.md").write_text(
        '---\n页面: "对标视频"\n平台: "douyin"\n平台名: "抖音"\n作者: "小美"\n'
        '标题: "小店主用 AI 理账"\n作品ID: "7123456789012345678"\n钩子类型: "结论前置 + 痛点"\n'
        f'报告: "{REPORT}"\n更新: "2026-12-12"\n---\n\n'
        "# 对标视频：小店主用 AI 理账\n\n## 当前结论\n\n- 第一句先拦住动作，再给具体一步。\n\n"
        "## 时间线\n\n- 2026-12-12 拆解：拆了这条视频。\n",
        encoding="utf-8",
    )
    (root / "shipin").mkdir(exist_ok=True)
    (root / "shipin" / "001.md").write_text(
        '---\n页面: "内容记录"\n标题: "上周那条记账视频"\n平台: "抖音"\n阶段: "剪辑"\n更新: "2026-12-12"\n---\n\n'
        "# 内容记录：上周那条记账视频\n\n## 时间线\n\n- 2026-12-12 剪辑：剪完了。\n",
        encoding="utf-8",
    )
    return root


def draft(path: Path, topics: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"选题": topics}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def topic(title: str = "小店主用 AI 对进货账", status: str = "待定", reference: object = None) -> dict[str, object]:
    return {
        "标题": title,
        "角度": "用小店的进货单演示：拍一张，AI 把账算好念出来。",
        "理由": "对标里「结论前置 + 痛点」的结构已经验证过；账号定位也是帮小店主省时间。",
        "赛道": "小店主用 AI",
        "对标": [reference if reference is not None else "视频-douyin-7123456789012345678.md"],
        "状态": status,
    }


# ---- 不带参数：把材料摆出来 ----


def test_大脑还没初始化_如实说_请会员先运行采访_且不写任何东西(
    home: Path, xuanti: Callable[..., RunResult]
) -> None:
    result = xuanti()

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert not (home / BRAIN / "xuanti").exists(), "选题不替会员建大脑——初始化是采访的事"
    assert not (home / DELIVERABLES).exists(), "还没初始化就不该生成选题页"


def test_已初始化_摆出账号定位_对标档案_内容记录与做法(
    home: Path, xuanti: Callable[..., RunResult]
) -> None:
    initialized(home)

    result = xuanti()

    assert result.code == 0, result.output
    assert "帮小店主用 AI 省时间" in result.output, result.output  # 账号定位
    assert "小店主用 AI 理账" in result.output and "视频-douyin-7123456789012345678.md" in result.output, result.output
    assert "上周那条记账视频" in result.output and "剪辑" in result.output, result.output  # 历史内容与阶段
    assert "--check" in result.output and "--save" in result.output, result.output
    assert "--set-status" in result.output, result.output  # 告诉 agent 怎么回写状态
    assert "topic-rules.md" in result.output, result.output  # 照参考资料想选题


def test_已有选题也摆出来_同一选题更新不另起页的依据(
    home: Path, xuanti: Callable[..., RunResult]
) -> None:
    initialized(home)
    root = home / BRAIN / "xuanti"
    root.mkdir(exist_ok=True)
    (root / "001.md").write_text(
        '---\n页面: "选题"\n编号: "001"\n标题: "更早的一条选题"\n状态: "已拍"\n更新: "2026-12-12"\n---\n\n'
        "# 选题：更早的一条选题\n\n## 时间线\n\n- 2026-12-12 选题：列入选题。\n",
        encoding="utf-8",
    )

    result = xuanti()

    assert result.code == 0, result.output
    assert "更早的一条选题" in result.output and "已拍" in result.output, result.output


# ---- 校验与保存 ----


def test_保存_写选题到大脑_渲染选题页_关联拆解报告(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic(), topic(title="教小店主用 AI 写朋友圈")])

    result = xuanti("--save", str(source))

    assert result.code == 0, result.output
    first = home / BRAIN / "xuanti" / "001.md"
    second = home / BRAIN / "xuanti" / "002.md"
    assert first.is_file() and second.is_file()
    assert brain.read_field(first, "页面") == "选题"
    assert brain.read_field(first, "编号") == "001"
    assert brain.read_field(first, "标题") == "小店主用 AI 对进货账"
    assert brain.read_field(first, "角度") == "用小店的进货单演示：拍一张，AI 把账算好念出来。"
    assert "结论前置" in (brain.read_field(first, "理由") or "")
    assert brain.read_field(first, "状态") == "待定"
    assert brain.read_field(first, "赛道") == "小店主用 AI"
    assert brain.read_field(first, "参考对标") == VIDEO_PAGE
    assert brain.read_field(first, "关联报告") == REPORT
    assert brain.read_field(first, "日期") == brain.today()
    body = first.read_text(encoding="utf-8")
    for wanted in ("## 角度", "## 理由", "## 参考对标", "## 状态", "当前状态：待定", "## 时间线"):
        assert wanted in body, wanted

    manifest_path = home / DELIVERABLES / "001-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["类型"] == "选题页"
    assert manifest["skill"] == SKILL
    assert manifest["编号"] == "001"
    assert manifest["版本"] == 1
    assert set(manifest["大脑页面"]) == {"brain/xuanti/001.md", "brain/xuanti/002.md"}

    page = home / DELIVERABLES / "001-v1" / "index.html"
    html = page.read_text(encoding="utf-8")
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)
    for wanted in (
        "小店主用 AI 对进货账",
        "教小店主用 AI 写朋友圈",
        "拍一张，AI 把账算好念出来",
        "结论前置",
        "待定",
        "视频-douyin-7123456789012345678.md",
        "小店主用 AI 理账",
        f'data-report="/d/{REPORT.removeprefix("deliverables/")}"',
        'id="search"',
        'id="status-filter"',
        'id="topics"',
        "设为已拍",
        "设为否决",
        "复制指令",
    ):
        assert wanted in html, wanted
    assert any("选题" in entry for entry in brain.recent_log_entries(home))


def test_选题页新视觉_共享设计系统自包含_可见文字通过文案守卫(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic(), topic(title="教小店主用 AI 写朋友圈")])

    result = xuanti("--save", str(source))

    assert result.code == 0, result.output
    html = (home / DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert_copy_clean(visible_text(html), "选题页")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "选题列表"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html
    assert "视频-douyin-7123456789012345678.md" in html  # 来源对标仍可在搜索里命中
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)


def test_对标可以写作品ID或整条大脑路径(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(
        tmp_path / "选题.json",
        [
            topic(title="按作品ID找", reference="7123456789012345678"),
            topic(title="按整条路径找", reference=VIDEO_PAGE),
        ],
    )

    result = xuanti("--save", str(source))

    assert result.code == 0, result.output
    for serial in ("001", "002"):
        page = home / BRAIN / "xuanti" / f"{serial}.md"
        assert brain.read_field(page, "参考对标") == VIDEO_PAGE


def test_同一选题再保存_更新同一页_不另起页_旧的手写内容不动(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    first = draft(tmp_path / "第一版.json", [topic()])
    assert xuanti("--save", str(first)).code == 0
    page = home / BRAIN / "xuanti" / "001.md"
    text = page.read_text(encoding="utf-8")
    text = text.replace("## 时间线", "## 我的备注\n\n- 这句是会员自己写的。\n\n## 时间线")
    page.write_text(text, encoding="utf-8")
    second = draft(tmp_path / "第二版.json", [topic()])
    data = json.loads(second.read_text(encoding="utf-8"))
    data["选题"][0]["角度"] = "换成一个更具体的角度：只演示对一张进货单。"
    second.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    result = xuanti("--save", str(second))

    assert result.code == 0, result.output
    assert sorted(path.name for path in (home / BRAIN / "xuanti").glob("*.md")) == ["001.md"]
    updated = page.read_text(encoding="utf-8")
    assert "只演示对一张进货单" in updated
    assert "这句是会员自己写的" in updated
    assert updated.count("## 时间线") == 1
    assert updated.count("- ") >= 2  # 第一次保存一条时间线，第二次更新再追加一条


def test_保存不改已有选题的状态_要改用_set_status(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    """状态变化的唯一入口是选题页导出的指令；重复保存只改内容，不悄悄把状态改掉。"""
    initialized(home)
    assert xuanti("--save", str(draft(tmp_path / "第一版.json", [topic()]))).code == 0
    changed = draft(tmp_path / "改状态.json", [topic(status="已拍")])

    result = xuanti("--save", str(changed))

    assert result.code == 1, result.output
    assert "--set-status 001=已拍" in result.output, result.output
    assert brain.read_field(home / BRAIN / "xuanti" / "001.md", "状态") == "待定"


def test_校验_缺字段_状态不对_找不到对标_都说清楚(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    missing = topic()
    del missing["理由"]
    no_state = topic(status="再看看")
    unknown = topic(reference="视频-douyin-404.md")

    for data, wanted in (
        (missing, "理由"),
        (no_state, "待定、采纳、已拍、否决"),
        (unknown, "找不到"),
    ):
        source = draft(tmp_path / "选题.json", [data])
        result = xuanti("--save", str(source))
        assert result.code == 1, result.output
        assert wanted in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert list((home / BRAIN / "xuanti").glob("*.md")) == []
    assert not (home / DELIVERABLES).exists()


def test_check_只核对不写_说清几条_每条状态与报告(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic(), topic(title="第二条", status="采纳")])

    result = xuanti("--check", str(source))

    assert result.code == 0, result.output
    assert "2 条选题" in result.output, result.output
    assert "待定" in result.output and "采纳" in result.output, result.output
    assert "小店主用 AI 理账" in result.output, result.output  # 参考的对标
    assert REPORT in result.output, result.output  # 关联报告
    assert list((home / BRAIN / "xuanti").glob("*.md")) == []
    assert not (home / DELIVERABLES).exists()


# ---- 回写状态 ----


def test_回写状态_改同一页的_frontmatter_追加时间线_重新生成下一页(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic(), topic(title="第二条")])
    assert xuanti("--save", str(source)).code == 0

    result = xuanti("--set-status", "001=已拍", "--set-status", "002=否决")

    assert result.code == 0, result.output
    assert brain.read_field(home / BRAIN / "xuanti" / "001.md", "状态") == "已拍"
    assert brain.read_field(home / BRAIN / "xuanti" / "002.md", "状态") == "否决"
    assert "当前状态：已拍" in (home / BRAIN / "xuanti" / "001.md").read_text(encoding="utf-8")
    assert "当前状态：否决" in (home / BRAIN / "xuanti" / "002.md").read_text(encoding="utf-8")
    assert "把 001 的状态改为已拍" in (home / BRAIN / "xuanti" / "001.md").read_text(encoding="utf-8")
    assert (home / DELIVERABLES / "001-v1").is_dir()
    assert (home / DELIVERABLES / "001-v2").is_dir()
    html = (home / DELIVERABLES / "001-v2" / "index.html").read_text(encoding="utf-8")
    assert "已拍" in html and "否决" in html
    assert "状态已经回写" in result.output, result.output


def test_选题页面带_BOM_照样回写状态_存回去不带_BOM(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic()])
    assert xuanti("--save", str(source)).code == 0
    page = home / BRAIN / "xuanti" / "001.md"
    page.write_bytes(b"\xef\xbb\xbf" + page.read_bytes())

    result = xuanti("--set-status", "001=已拍")

    assert result.code == 0, result.output
    assert brain.read_field(page, "状态") == "已拍"
    assert not page.read_bytes().startswith(b"\xef\xbb\xbf"), "MMB 写出来的页面不带 BOM"


def test_选题页提示按平台写_Windows_上是_py(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from mmb import xuanti as engine

    initialized(home)
    source = draft(tmp_path / "选题.json", [topic()])
    monkeypatch.setattr(sys, "platform", "win32")

    code = engine.run(REPO_ROOT, REPO_ROOT / "skills" / "xuanti" / "mmb-xuanti", home, ["--save", str(source)])

    out = capsys.readouterr().out
    assert code == 0, out
    assert "py install.py workbench" in out and "python3 install.py workbench" not in out, out


def test_回写状态_编号不存在或状态不对_说清楚且不改任何东西(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic()])
    assert xuanti("--save", str(source)).code == 0
    before = (home / BRAIN / "xuanti" / "001.md").read_text(encoding="utf-8")

    bad_number = xuanti("--set-status", "999=已拍")
    bad_state = xuanti("--set-status", "001=再看看")
    bad_format = xuanti("--set-status", "001")

    assert bad_number.code == 1 and "999" in bad_number.output, bad_number.output
    assert bad_state.code == 1 and "待定、采纳、已拍、否决" in bad_state.output, bad_state.output
    assert bad_format.code == 1 and "编号=状态" in bad_format.output, bad_format.output
    assert (home / BRAIN / "xuanti" / "001.md").read_text(encoding="utf-8") == before
    assert sorted(path.name for path in (home / DELIVERABLES).glob("*")) == ["001-v1"]


# ---- 形状与入口 ----


def test_问问读得到选题与状态_关联字段留在页面上(
    home: Path, xuanti: Callable[..., RunResult], tmp_path: Path
) -> None:
    """选题页是给工作台看的渲染结果；问问读大脑页面，能看到标题、状态与参考的对标。"""
    initialized(home)
    source = draft(tmp_path / "选题.json", [topic()])
    assert xuanti("--save", str(source)).code == 0

    result = run_python(WENWEN_SCRIPT, cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "xuanti/001.md《小店主用 AI 对进货账》" in result.output, result.output
    assert "状态「待定」" in result.output, result.output
    assert VIDEO_PAGE in result.output, result.output  # 参考对标
    assert REPORT in result.output, result.output  # 关联报告
    page = home / BRAIN / "xuanti" / "001.md"
    assert brain.read_field(page, "参考对标") == VIDEO_PAGE
    assert brain.read_field(page, "关联报告") == REPORT


def test_写错参数_提示是中文的_不甩_traceback(home: Path, xuanti: Callable[..., RunResult]) -> None:
    result = xuanti("--乱来")

    assert result.code == 2, result.output
    assert "不认识" in result.output or "参数" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_链接进宿主之后_它的启动脚本找得到这份仓库(
    home: Path, xuanti: Callable[..., RunResult]
) -> None:
    initialized(home)
    entry = home / ".claude" / "skills" / "mmb-xuanti"
    entry.parent.mkdir(parents=True)
    from helpers import make_link

    make_link(REPO_ROOT / "skills" / "xuanti" / "mmb-xuanti", entry)

    result = run_python(entry / "scripts" / "xuanti.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "帮小店主用 AI 省时间" in result.output, result.output
