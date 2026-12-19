"""创作台（票 73）：选题与逐字稿总表从真实大脑渲染，状态筛选、链接、版本数与空态。"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from copy_guard import assert_copy_clean, visible_text

from mmb import brain, brainview, creation, deliverable, xiangmu

PAGE = (
    '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
    '<link rel="icon" href="data:,"><title>清单</title></head>'
    "<body><p>内容</p></body></html>\n"
)


def write_page(
    home: Path, relative: str, fields: dict[str, str | Sequence[str]], body: str = "当前结论。"
) -> Path:
    path = home / ".mmb" / "brain" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    text = brain.page(
        fields,
        str(fields.get("标题") or fields.get("稿号") or relative),
        "当前结论（编译态真相），底部时间线只追加。",
        [("当前结论", [body])],
        [],
    )
    path.write_text(text, encoding="utf-8")
    return path


def put_deliverable(home: Path, skill: str, serial: str, version: int, kind: str, title: str, project: str = "") -> Path:
    manifest: dict[str, object] = {
        "标题": title,
        "类型": kind,
        "日期": "2026-12-15",
        "入口文件": "index.html",
        "skill": skill,
        "版本": version,
        "编号": serial,
        "大脑页面": [],
    }
    if project:
        manifest["项目"] = project
    return deliverable.write(home, skill, f"{serial}-v{version}", manifest, PAGE)


def seed_lists_home(home: Path) -> None:
    write_page(
        home,
        "duibiao/视频-douyin-1001.md",
        {"页面": "对标视频", "标题": "早餐店用 AI 理账", "作者": "小美", "平台": "douyin", "平台名": "抖音"},
    )
    write_page(
        home,
        "xuanti/001.md",
        {
            "页面": "选题",
            "编号": "001",
            "标题": "早餐店对账",
            "角度": "用一张进货单讲清 AI 怎么替小店主理账。",
            "理由": "定位对得上。",
            "状态": "采纳",
            "赛道": "AI 工具",
            "参考对标": "brain/duibiao/视频-douyin-1001.md",
            "关联报告": "deliverables/mmb-baogao/001-v1/index.html",
            "日期": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    write_page(
        home,
        "xuanti/002.md",
        {
            "页面": "选题",
            "编号": "002",
            "标题": "手冲咖啡入门",
            "角度": "三步讲清在家手冲。",
            "理由": "受众常问。",
            "状态": "待定",
            "赛道": "咖啡",
            "日期": "2026-12-13",
            "更新": "2026-12-13",
        },
    )
    write_page(
        home,
        "xuanti/003.md",
        {
            "页面": "选题",
            "编号": "003",
            "标题": "转行前算三笔账",
            "角度": "先算清现金流再谈转行。",
            "理由": "评论区问得多。",
            "状态": "已拍",
            "赛道": "职场",
            "日期": "2026-12-12",
            "更新": "2026-12-12",
        },
    )
    xiangmu.new(home, "早餐店的一天", platform="抖音", topic="001", stage="逐字稿")
    put_deliverable(home, "mmb-xuanti", "001", 1, "选题页", "选题列表（3 条）")
    put_deliverable(home, "mmb-xuanti", "001", 2, "选题页", "选题列表（3 条）")

    write_page(
        home,
        "zhuizigao/001-v1.md",
        {
            "页面": "逐字稿",
            "稿号": "001",
            "版本": "1",
            "标题": "早餐店对账脚本",
            "关联选题": "xuanti/001.md",
            "阶段": "草稿",
            "日期": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    write_page(
        home,
        "zhuizigao/001-v2.md",
        {
            "页面": "逐字稿",
            "稿号": "001",
            "版本": "2",
            "标题": "早餐店对账脚本（改）",
            "关联选题": "xuanti/001.md",
            "项目": "p001",
            "阶段": "草稿",
            "日期": "2026-12-15",
            "更新": "2026-12-15",
        },
    )
    write_page(
        home,
        "zhuizigao/002-v1.md",
        {
            "页面": "逐字稿",
            "稿号": "002",
            "版本": "1",
            "标题": "手冲咖啡入门稿",
            "阶段": "草稿",
            "日期": "2026-12-13",
            "更新": "2026-12-13",
        },
    )
    put_deliverable(home, "mmb-zhuizigao", "001", 1, "逐字稿", "早餐店对账脚本")
    put_deliverable(home, "mmb-zhuizigao", "001", 2, "逐字稿", "早餐店对账脚本（改）", project="p001")


def test_创作台选题_真实大脑数据_状态筛选与链接(home: Path) -> None:
    seed_lists_home(home)

    page = creation.render_topics(home)

    assert deliverable.self_contained(page) == []
    for label in ("候选选题", "角度", "为什么", "参考对标", "打开选题清单"):
        assert label in page, label
    assert 'class="desk-item desk-topic"' in page
    assert "早餐店对账" in page and "手冲咖啡入门" in page and "转行前算三笔账" in page
    assert "采纳" in page and "待定" in page and "已拍" in page
    assert "用一张进货单讲清 AI 怎么替小店主理账。" in page
    assert 'href="/d/mmb-xuanti/001-v2/index.html"' in page
    assert "早餐店的一天" in page and 'href="/projects/p001"' in page
    assert "p001" not in visible_text(page)
    assert "打开选题清单" in page
    for marker in (
        'id="desk-q"',
        'data-desk-select',
        'data-status="采纳"',
        'data-status="待定"',
        "data-search=",
        "function apply()",
        'id="rows"',
    ):
        assert marker in page, marker
    assert_copy_clean(visible_text(page), "创作台·选题")


def test_创作台逐字稿_版本数正确_各版本链接可点(home: Path) -> None:
    seed_lists_home(home)

    page = creation.render_scripts(home)

    assert deliverable.self_contained(page) == []
    assert 'class="desk-item desk-script"' in page
    assert "早餐店对账脚本（改）" in page and "手冲咖啡入门稿" in page
    assert "2026-12-15" in page and "2026-12-13" in page
    assert "早餐店的一天" in page
    assert "p001" not in visible_text(page)
    assert 'href="/d/mmb-zhuizigao/001-v1/index.html"' in page
    assert 'href="/d/mmb-zhuizigao/001-v2/index.html"' in page
    assert 'href="/brain/page/zhuizigao/002-v1.md"' in page
    assert "第 1 版" in page and "第 2 版" in page
    assert "<b>2</b> 个版本" in page and "<b>1</b> 个版本" in page
    for marker in ('id="desk-q"', "data-search=", "function apply()", 'id="rows"'):
        assert marker in page, marker
    assert_copy_clean(visible_text(page), "创作台·逐字稿")


def test_创作台列表_空状态_不摆空表_文案守卫(home: Path) -> None:
    topics = creation.render_topics(home)
    scripts = creation.render_scripts(home)

    for page in (topics, scripts):
        assert deliverable.self_contained(page) == []
        assert "<table" not in page
        assert "还没有" in page
        assert_copy_clean(visible_text(page), "创作台列表空态")


def test_创作台菜单_四类按数据出现且顺序正确(home: Path) -> None:
    empty = creation.menu_items(home)
    assert [item["标题"] for item in empty] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    assert all(item["条数"] == 0 for item in empty)
    seed_lists_home(home)
    items = creation.menu_items(home)
    assert [item["标题"] for item in items] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    by_title = {str(item["标题"]): item for item in items}
    assert by_title["选题"]["地址"] == "/chuangzuotai/xuanti"
    assert by_title["逐字稿"]["地址"] == "/chuangzuotai/zhuizigao"
    assert by_title["选题"]["条数"] == 3 and by_title["逐字稿"]["条数"] == 2
    assert by_title["对标视频"]["条数"] == 1

    from test_creation import seed_creation_home

    seed_creation_home(home)
    both = creation.menu_items(home)
    assert [item["标题"] for item in both] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]


def test_创作台列表路由_真实工作台_页面与空态(home: Path) -> None:
    from test_creation import serve

    seed_lists_home(home)
    server = serve(home)
    try:
        status, headers, body = server.get("/chuangzuotai/xuanti?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        topics = body.decode("utf-8")
        assert "早餐店对账" in topics and "采纳" in topics
        assert_copy_clean(visible_text(topics), "/chuangzuotai/xuanti")

        status, headers, body = server.get("/chuangzuotai/zhuizigao?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        scripts = body.decode("utf-8")
        assert "早餐店对账脚本（改）" in scripts and "/d/mmb-zhuizigao/001-v2/index.html" in scripts
        assert_copy_clean(visible_text(scripts), "/chuangzuotai/zhuizigao")

        menu = server.json("/menu.json")
        creation_block = next(block for block in menu["块"] if block["名称"] == "创作台")
        assert [item["标题"] for item in creation_block["项"]] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()
