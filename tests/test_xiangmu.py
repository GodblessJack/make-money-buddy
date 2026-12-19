"""项目（mmb/xiangmu.py）与大脑统一 frontmatter 约定：新建、按选题建、挂产物、聚合、未归类、补账。

只测对外行为：在假的家目录里调模块，看到大脑页面、交付物清单和返回结果变成什么样。
绝不碰真实的 ~/.mmb，也不联网。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mmb import brain, brainview, deliverable, shipin, xiangmu


def topic_page(home: Path, serial: str, title: str, status: str = "待定") -> Path:
    """在假大脑里造一页选题。"""
    root = brain.folder(home) / "xuanti"
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{serial}.md"
    path.write_text(
        brain.page(
            {"页面": "选题", "编号": serial, "标题": title, "状态": status, "日期": "2026-12-14", "更新": "2026-12-14"},
            f"选题：{title}",
            "一条候选选题。",
            [("状态", [f"当前状态：{status}"])],
            [f"2026-12-14 选题：列入选题《{title}》，状态{status}。"],
        ),
        encoding="utf-8",
    )
    return path


def script_page(home: Path, name: str, title: str, *, linked_topic: str = "", topic: str = "") -> Path:
    """在假大脑里造一页逐字稿。"""
    root = brain.folder(home) / "zhuizigao"
    root.mkdir(parents=True, exist_ok=True)
    fields: dict[str, str] = {"页面": "逐字稿", "稿号": name.split("-")[0], "版本": "1", "标题": title, "更新": "2026-12-14"}
    if linked_topic:
        fields["关联选题"] = linked_topic
    if topic:
        fields["选题"] = topic
    path = root / f"{name}.md"
    path.write_text(
        brain.page(fields, f"逐字稿：{title}", "一版稿子。", [("正文", ["今天讲一件事。"])], ["2026-12-14 逐字稿：写了第 1 版。"]),
        encoding="utf-8",
    )
    return path


def deliverable_of(home: Path, skill: str, name: str, *, title: str, kind: str, serial: str, brain_pages: list[str] | None = None) -> Path:
    """在假家目录里造一份交付物（清单里不带项目字段），返回它的目录。"""
    manifest: dict[str, object] = {
        "标题": title,
        "类型": kind,
        "日期": "2026-12-14",
        "入口文件": "index.html",
        "skill": skill,
        "版本": 1,
        "编号": serial,
        "大脑页面": brain_pages or [],
    }
    html = '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>t</title></head><body>内容</body></html>\n'
    return deliverable.write(home, skill, name, manifest, html)


# ---- 新建、编号、查重、读页 ----


def test_新建项目_编号递增_页面字段与阶段清单(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    first = xiangmu.new(home, "早餐店用 AI 对账", platform="抖音")
    second = xiangmu.new(home, "小店主学拍视频")

    assert first.serial == "p001" and second.serial == "p002"
    page_path = brain.folder(home) / "xiangmu" / "p001.md"
    assert page_path.is_file()
    assert brain.read_field(page_path, "页面") == "项目"
    assert brain.read_field(page_path, "编号") == "p001"
    assert brain.read_field(page_path, "标题") == "早餐店用 AI 对账"
    assert brain.read_field(page_path, "阶段") == "选题"
    assert brain.read_field(page_path, "平台") == "抖音"
    assert brain.read_field(page_path, "创建") == brain.today()
    assert brain.read_field(page_path, "更新") == brain.today()
    assert brain.read_field(page_path, "选题") == ""
    assert brain.read_list(page_path, "标签") == []
    assert brain.read_list(page_path, "关联") == []

    said = page_path.read_text(encoding="utf-8")
    assert "## 阶段清单" in said and "## 时间线" in said
    for stage in shipin.STAGES:
        assert stage in said, f"项目页阶段清单缺了「{stage}」"
    assert brain.today() in said.split("## 时间线")[-1]

    found = xiangmu.find(home)
    assert [project.serial for project in found] == ["p001", "p002"]
    assert found[0]["标题"] == "早餐店用 AI 对账"
    assert found[0].编号 == "p001"
    loaded = xiangmu.page(home, "p001")
    assert loaded.title == "早餐店用 AI 对账" and loaded.stage == "选题"
    assert loaded["平台"] == "抖音"


def test_新建项目_查重与非法输入说清楚且不落盘(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    xiangmu.new(home, "早餐店用 AI 对账")

    with pytest.raises(xiangmu.XiangmuError) as dup:
        xiangmu.new(home, "早餐店用 AI 对账")
    assert "早餐店用 AI 对账" in str(dup.value)
    assert not (brain.folder(home) / "xiangmu" / "p002.md").exists()

    with pytest.raises(xiangmu.XiangmuError):
        xiangmu.new(home, "   ")
    with pytest.raises(xiangmu.XiangmuError) as bad_stage:
        xiangmu.new(home, "另一个项目", stage="不存在")
    assert "阶段" in str(bad_stage.value)
    with pytest.raises(xiangmu.XiangmuError):
        xiangmu.page(home, "p999")
    with pytest.raises(xiangmu.XiangmuError):
        xiangmu.page(home, "不是编号")


def test_新建项目_标签与关联写成数组并能读回(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    project = xiangmu.new(home, "带标签的项目", tags=["早餐", "小店主"], links=["brain/xuanti/001.md"])

    page_path = project.path
    assert '标签: ["早餐", "小店主"]' in page_path.read_text(encoding="utf-8")
    assert brain.read_list(page_path, "标签") == ["早餐", "小店主"]
    assert brain.read_list(page_path, "关联") == ["brain/xuanti/001.md"]


# ---- 按选题找/建 ----


def test_按选题找或建项目_同一条选题不重复建(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    topic = topic_page(home, "007", "早餐店用 AI 对账", status="采纳")

    created = xiangmu.ensure_for_topic(home, "007")
    again = xiangmu.ensure_for_topic(home, "007")

    assert created.serial == "p001" and again.serial == "p001"
    assert created.title == "早餐店用 AI 对账"
    assert created.topic == "007"
    assert created.links == ("brain/xuanti/007.md",)
    assert topic.read_text(encoding="utf-8").count("项目:") == 0  # 找/建项目本身不改选题页，挂靠由 attach 做
    assert len(xiangmu.find(home)) == 1

    # 传标题（也能认成大脑里的那条选题）与传新标题（没有选题页也能建）
    by_title = xiangmu.ensure_for_topic(home, "早餐店用 AI 对账")
    assert by_title.serial == "p001"
    other = xiangmu.ensure_for_topic(home, "先起个想法还没选题")
    assert other.serial == "p002" and other.title == "先起个想法还没选题" and other.topic == ""


# ---- 挂产物、聚合、未归类 ----


def test_挂大脑页与交付物清单_聚合按阶段归拢(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    xiangmu.new(home, "早餐店用 AI 对账")
    topic = topic_page(home, "001", "早餐店用 AI 对账", status="采纳")
    script = script_page(home, "001-v1", "早餐店用 AI 对账", linked_topic="brain/xuanti/001.md")
    placed = deliverable_of(
        home,
        "mmb-zhuizigao",
        "001-v1",
        title="早餐店用 AI 对账",
        kind="逐字稿",
        serial="001",
        brain_pages=["brain/zhuizigao/001-v1.md"],
    )
    review = deliverable_of(
        home,
        "mmb-jianji-koubo",
        "001-v1",
        title="早餐店用 AI 对账",
        kind="审查页",
        serial="001",
        brain_pages=[],
    )

    project = xiangmu.attach(home, "p001", brain_page="brain/xuanti/001.md")
    assert brain.read_field(topic, "项目") == "p001"
    project = xiangmu.attach(home, "p001", "brain/zhuizigao/001-v1.md")
    assert brain.read_field(script, "项目") == "p001"
    assert project.stage == "逐字稿"
    project = xiangmu.attach(home, "p001", deliverable="mmb-zhuizigao/001-v1")
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["项目"] == "p001"
    project = xiangmu.attach(home, "p001", manifest=review / "manifest.json")
    assert json.loads((review / "manifest.json").read_text(encoding="utf-8"))["项目"] == "p001"

    # 项目页跟着更新：阶段推进、关联记路径、阶段清单里能看到产物
    project_path = brain.folder(home) / "xiangmu" / "p001.md"
    said = project_path.read_text(encoding="utf-8")
    assert brain.read_field(project_path, "阶段") == "剪辑"
    assert "brain/xuanti/001.md" in brain.read_list(project_path, "关联")
    assert "brain/zhuizigao/001-v1.md" in brain.read_list(project_path, "关联")
    assert "brain/zhuizigao/001-v1.md" in said or "早餐店用 AI 对账" in said
    assert "## 时间线" in said and "挂到项目" in said
    assert project["阶段"] == "剪辑"

    grouped = xiangmu.聚合(home, "p001")
    assert set(grouped) == set(shipin.STAGES)
    assert [item.path for item in grouped["选题"]] == ["brain/xuanti/001.md"]
    assert [item.path for item in grouped["逐字稿"]] == [
        "brain/zhuizigao/001-v1.md",
        "deliverables/mmb-zhuizigao/001-v1/index.html",
    ]
    assert [item.path for item in grouped["剪辑"]] == ["deliverables/mmb-jianji-koubo/001-v1/index.html"]
    assert grouped["剪辑"][0]["标题"] == "早餐店用 AI 对账"
    assert grouped["剪辑"][0].来源 == "交付物"

    # 没挂项目的产物进「未归类」，挂上的不进
    loose_page = script_page(home, "002-v1", "还没归类的稿子")
    loose_delivery = deliverable_of(home, "mmb-fabuwenan", "002-v1", title="还没归类的文案", kind="文案页", serial="002")
    loose = xiangmu.未归类(home)
    loose_paths = {item.path for item in loose}
    assert "brain/zhuizigao/002-v1.md" in loose_paths
    assert "deliverables/mmb-fabuwenan/002-v1/index.html" in loose_paths
    assert loose_page.is_file() and loose_delivery.is_dir()
    assert "brain/zhuizigao/001-v1.md" not in loose_paths
    assert "deliverables/mmb-zhuizigao/001-v1/index.html" not in loose_paths


def test_挂项目_重复挂不重复写时间线_交付物编号也能按编号找(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    xiangmu.new(home, "早餐店用 AI 对账")
    page = script_page(home, "001-v1", "早餐店用 AI 对账")
    placed = deliverable_of(home, "mmb-zhuizigao", "001-v1", title="早餐店用 AI 对账", kind="逐字稿", serial="001")

    xiangmu.attach(home, "p001", brain_page="brain/zhuizigao/001-v1.md")
    before = page.read_text(encoding="utf-8")
    xiangmu.attach(home, "p001", brain_page=page)
    assert page.read_text(encoding="utf-8") == before  # 已经挂在这个项目下：不动

    # 只有一份交付物时，用编号或目录名都能认出它
    xiangmu.attach(home, "p001", deliverable="001-v1")
    assert json.loads((placed / "manifest.json").read_text(encoding="utf-8"))["项目"] == "p001"

    with pytest.raises(xiangmu.XiangmuError):
        xiangmu.attach(home, "p001")
    with pytest.raises(xiangmu.XiangmuError):
        xiangmu.attach(home, "p001", brain_page="brain/zhuizigao/没有这一页.md")


# ---- 补账 ----


def test_补账_按选题编号与标题挂上_对不上进未归类(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    topic = topic_page(home, "001", "早餐店用 AI 对账", status="采纳")
    script = script_page(home, "001-v1", "早餐店用 AI 对账", linked_topic="brain/xuanti/001.md")
    script_delivery = deliverable_of(
        home,
        "mmb-zhuizigao",
        "001-v1",
        title="早餐店用 AI 对账",
        kind="逐字稿",
        serial="001",
        brain_pages=["brain/zhuizigao/001-v1.md"],
    )
    topic_page(home, "002", "还没想好的选题", status="待定")
    loose_brain = script_page(home, "002-v1", "对不上任何项目的稿子", topic="对不上任何项目")
    loose_delivery = deliverable_of(
        home, "mmb-fabuwenan", "002-v1", title="对不上的文案", kind="文案页", serial="002", brain_pages=[]
    )

    result = xiangmu.补账(home)

    projects = xiangmu.find(home)
    assert len(projects) == 1
    project = projects[0]
    assert project.serial == "p001" and project.title == "早餐店用 AI 对账" and project.topic == "001"
    assert brain.read_field(topic, "项目") == "p001"
    assert brain.read_field(script, "项目") == "p001"
    assert json.loads((script_delivery / "manifest.json").read_text(encoding="utf-8"))["项目"] == "p001"
    assert project.stage == "逐字稿"

    assert brain.read_field(loose_brain, "项目") is None
    assert "项目" not in json.loads((loose_delivery / "manifest.json").read_text(encoding="utf-8"))
    loose_paths = {item.path for item in result.unclassified}
    assert "brain/zhuizigao/002-v1.md" in loose_paths
    assert "deliverables/mmb-fabuwenan/002-v1/index.html" in loose_paths
    assert "brain/zhuizigao/001-v1.md" not in loose_paths
    assert "deliverables/mmb-zhuizigao/001-v1/index.html" not in loose_paths

    # 再跑一次不重复建项目、不重复挂
    again = xiangmu.补账(home)
    assert len(xiangmu.find(home)) == 1
    assert again.created == ()
    assert topic.read_text(encoding="utf-8").count("项目:") == 1
    assert script.read_text(encoding="utf-8").count("项目:") == 1


def test_补账_已有项目按标题对得上也能挂(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    xiangmu.new(home, "手动建的项目")
    brain_page = script_page(home, "003-v1", "手动建的项目")
    placed = deliverable_of(home, "mmb-zhuizigao", "003-v1", title="手动建的项目", kind="逐字稿", serial="003")

    xiangmu.补账(home)

    assert brain.read_field(brain_page, "项目") == "p001"
    assert json.loads((placed / "manifest.json").read_text(encoding="utf-8"))["项目"] == "p001"


# ---- 交付物清单的可选「项目」字段 ----


def test_交付物清单接受可选项目字段_旧清单照常读(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    old = deliverable_of(home, "mmb-zhuizigao", "001-v1", title="旧稿", kind="逐字稿", serial="001")
    old_manifest = deliverable.read_manifest(old / "manifest.json")
    assert old_manifest["标题"] == "旧稿" and "项目" not in old_manifest
    assert deliverable.check_manifest(old_manifest, "001-v1", "mmb-zhuizigao") == []

    with_project: dict[str, object] = dict(old_manifest)
    with_project["项目"] = "p001"
    assert deliverable.check_manifest(with_project, "001-v1", "mmb-zhuizigao") == []
    new_dir = deliverable.write(
        home,
        "mmb-zhuizigao",
        "001-v1",
        with_project,
        '<!DOCTYPE html>\n<html><head><meta charset="utf-8"><title>t</title></head><body>新稿</body></html>\n',
    )
    assert deliverable.read_manifest(new_dir / "manifest.json")["项目"] == "p001"

    bad = dict(with_project)
    bad["项目"] = 123
    assert deliverable.check_manifest(bad, "001-v1", "mmb-zhuizigao")


# ---- 大脑域、显示名与工作台大脑列表 ----


def test_项目域注册_大脑骨架与浏览中文名与菜单(home: Path) -> None:
    assert "xiangmu" in brain.DOMAINS
    brain.make_skeleton(home)
    assert (brain.folder(home) / "xiangmu").is_dir()
    assert brainview.DOMAIN_NAMES["xiangmu"] == "项目"

    xiangmu.new(home, "早餐店用 AI 对账", platform="抖音")
    domains = brainview.menu_data(home)
    assert any(one["目录"] == "xiangmu" and one["名称"] == "项目" and one["条数"] == 1 for one in domains)

    listing = brainview.render_list(home, "xiangmu")
    assert "项目" in listing and "早餐店用 AI 对账" in listing
    detail = brainview.render_page(home, "xiangmu", "p001.md")
    assert "早餐店用 AI 对账" in detail and "选题" in detail


# ---- 大脑 frontmatter 数组约定 ----


def test_大脑frontmatter数组字段_读写不碰别的行(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    path = brain.folder(home) / "xuanti" / "001.md"
    path.parent.mkdir(parents=True)
    brain.write(
        path,
        brain.page(
            {"页面": "选题", "编号": "001", "标题": "标题", "标签": ["早餐", "小店"], "关联": [], "项目": ""},
            "选题：标题",
            "说明。",
            [],
            ["2026-12-14 选题：建档。"],
        ),
    )

    assert brain.read_field(path, "标题") == "标题"
    assert brain.read_list(path, "标签") == ["早餐", "小店"]
    assert brain.read_list(path, "关联") == []

    text = path.read_text(encoding="utf-8")
    updated = brain.set_list(text, "关联", ["brain/xuanti/001.md"])
    brain.write(path, updated)
    assert brain.read_list(path, "关联") == ["brain/xuanti/001.md"]
    assert brain.read_field(path, "标题") == "标题"  # 别的字段不动
    assert "## 时间线" in path.read_text(encoding="utf-8")
