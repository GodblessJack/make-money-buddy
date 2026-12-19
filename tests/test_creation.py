"""创作台（票 72）：对标账号、对标视频表从真实大脑页渲染，菜单、筛选数据、报告链接与空态。"""

from __future__ import annotations

import http.client
import json
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT

from mmb import brain, brainview, creation, deliverable, workbench

VIDEO_HEADERS = [
    "对标视频链接",
    "作者",
    "点赞",
    "收藏",
    "转发",
    "评论",
    "发布日期",
    "赛道",
    "核心观点",
    "开头第一句话",
    "金句",
    "使用案例",
    "名人名言",
    "标签",
]


def write_duibiao(
    home: Path, filename: str, fields: dict[str, str | Sequence[str]], body: str = "当前结论。"
) -> Path:
    path = home / ".mmb" / "brain" / "duibiao" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    text = brain.page(
        fields,
        str(fields.get("标题") or fields.get("作者") or filename),
        "当前结论（编译态真相），底部时间线只追加。",
        [("当前结论", [body])] if body else [],
        [],
    )
    path.write_text(text, encoding="utf-8")
    return path


def seed_creation_home(home: Path) -> None:
    write_duibiao(
        home,
        "视频-douyin-1001.md",
        {
            "页面": "对标视频",
            "平台": "douyin",
            "平台名": "抖音",
            "作者": "小美",
            "标题": "早餐店用 AI 理账",
            "原视频链接": "https://www.douyin.com/video/1001",
            "来源链接": "https://www.douyin.com/video/1001",
            "发布日期": "2025-01-15",
            "播放量": "120000",
            "点赞": "12000",
            "收藏": "8800",
            "转发": "320",
            "评论": "145",
            "赛道": "AI 工具",
            "核心观点": "用一张进货单讲清 AI 怎么替小店主理账",
            "开头第一句话": "先别急着做内容，先看这一步。",
            "金句": ["先把结论放第一句"],
            "使用案例": ["早餐店老板用进货单理账"],
            "名人名言": ["不测量就无法改进 —— 德鲁克"],
            "标签": ["AI", "早餐"],
            "报告": "deliverables/mmb-baogao/001-v1/index.html",
            "拆解日期": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    write_duibiao(
        home,
        "视频-douyin-1002.md",
        {
            "页面": "对标视频",
            "平台": "douyin",
            "平台名": "抖音",
            "作者": "小美",
            "标题": "还没有数据的视频",
            "原视频链接": "未获取",
            "发布日期": "未获取",
            "播放量": "未获取",
            "点赞": "未获取",
            "收藏": "未获取",
            "转发": "未获取",
            "评论": "未获取",
            "赛道": "未获取",
            "核心观点": "未获取",
            "开头第一句话": "未获取",
            "标签": [],
            "报告": "deliverables/mmb-baogao/002-v1/index.html",
            "拆解日期": "2026-12-13",
            "更新": "2026-12-13",
        },
    )
    write_duibiao(
        home,
        "视频-xhs-3001.md",
        {
            "页面": "对标视频",
            "平台": "xiaohongshu",
            "平台名": "小红书",
            "作者": "阿豆",
            "标题": "三分钟学会手冲",
            "原视频链接": "https://www.xiaohongshu.com/explore/3001",
            "发布日期": "2026-11-01",
            "播放量": "50000",
            "点赞": "2000",
            "收藏": "1500",
            "转发": "40",
            "评论": "30",
            "赛道": "咖啡",
            "核心观点": "三步把在家手冲讲清楚",
            "开头第一句话": "先看水温，再看粉水比。",
            "金句": ["水温决定一半口感"],
            "使用案例": ["上班族三分钟手冲"],
            "名人名言": [],
            "标签": ["咖啡", "手冲"],
            "报告": "deliverables/mmb-baogao/003-v1/index.html",
            "拆解日期": "2026-12-12",
            "更新": "2026-12-12",
        },
    )
    write_duibiao(
        home,
        "账号-douyin-小美.md",
        {
            "页面": "对标账号",
            "平台": "douyin",
            "平台名": "抖音",
            "作者": "小美",
            "拆解视频数": "2",
            "最近拆解": "早餐店用 AI 理账（2026-12-14）",
            "定位": "帮小店主用 AI 省时间",
            "内容主线": "一条视频教一个动作",
            "钩子习惯": "结论前置 + 痛点",
            "结构习惯": "结论 → 方法 → 行动",
            "更新": "2026-12-14",
        },
    )
    old_account = home / ".mmb" / "brain" / "duibiao" / "账号-xhs-阿豆.md"
    old_account.write_text(
        brain.frontmatter(
            {
                "页面": "对标账号",
                "平台": "xiaohongshu",
                "平台名": "小红书",
                "作者": "阿豆",
                "拆解视频数": "1",
                "最近拆解": "三分钟学会手冲（2026-12-12）",
                "更新": "2026-12-12",
            }
        )
        + "\n\n# 阿豆\n\n## 当前结论\n\n"
        "- 定位：教上班族在家手冲\n"
        "- 内容主线：三分钟一个动作\n"
        "- 钩子习惯：结果前置\n"
        "- 结构习惯：结果 → 步骤 → 提醒\n",
        encoding="utf-8",
    )


class Running:
    def __init__(self, httpd: workbench.WorkbenchServer) -> None:
        self.httpd = httpd
        self.port = httpd.server_address[1]

    def get(self, path: str) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        headers = {name.lower(): value for name, value in response.getheaders()}
        conn.close()
        return response.status, headers, body

    def json(self, path: str) -> dict[str, Any]:
        status, _, body = self.get(path)
        assert status == 200, body
        data: dict[str, Any] = json.loads(body.decode("utf-8"))
        return data


def serve(home: Path) -> Running:
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return Running(httpd)


def test_对标账号表_真实大脑数据_列齐_可进账号页_文案守卫(home: Path) -> None:
    seed_creation_home(home)

    page = creation.render_accounts(home)

    assert deliverable.self_contained(page) == []
    for label in ("账号档案", "账号定位", "内容主线", "钩子习惯", "最近拆解"):
        assert label in page, label
    assert '<article class="desk-item">' in page
    assert "小美" in page and "阿豆" in page
    assert "帮小店主用 AI 省时间" in page and "一条视频教一个动作" in page
    assert "结论前置 + 痛点" in page
    assert "教上班族在家手冲" in page and "结果前置" in page
    encoded = brainview.encode_path("账号-douyin-小美.md")
    assert f'href="/brain/page/duibiao/{encoded}"' in page
    assert "IN THIS LIBRARY" in visible_text(page)
    assert "2 条视频" in page
    assert "http://" not in page and "https://" not in page
    assert_copy_clean(visible_text(page), "创作台·对标账号")


def test_对标视频表_14数据列_字段完整_缺失未获取_报告链接与筛选排序数据(home: Path) -> None:
    seed_creation_home(home)

    page = creation.render_videos(home)

    assert deliverable.self_contained(page) == []
    assert len(VIDEO_HEADERS) == 14
    assert creation.VIDEO_COLUMNS == tuple(VIDEO_HEADERS)
    assert 'class="desk-item desk-video"' in page

    for wanted in (
        "早餐店用 AI 理账",
        "https://www.douyin.com/video/1001",
        "12000",
        "8800",
        "320",
        "145",
        "2025-01-15",
        "用一张进货单讲清 AI 怎么替小店主理账",
        "先别急着做内容，先看这一步。",
        "先把结论放第一句",
        "早餐店老板用进货单理账",
        "不测量就无法改进 —— 德鲁克",
        "2026-11-01",
        "三分钟学会手冲",
    ):
        assert wanted in page, wanted
    assert 'data-likes="12000"' in page and 'data-plays="120000"' in page
    assert 'data-likes=""' in page  # 缺失指标不参与数值命中
    assert 'href="/d/mmb-baogao/001-v1/index.html"' in page
    assert 'href="/d/mmb-baogao/003-v1/index.html"' in page
    assert 'data-href="/d/mmb-baogao/001-v1/index.html"' in page
    assert page.count("未获取") >= 8
    for marker in (
        'id="desk-q"',
        'id="desk-shown"',
        "function apply()",
            "data-desk-metric",
        "data-search=",
    ):
        assert marker in page, marker
    assert_copy_clean(visible_text(page), "创作台·对标视频")


def test_对标视频的旧PDF报告链接_详情仍打开同目录网页(home: Path) -> None:
    seed_creation_home(home)
    video = home / ".mmb" / "brain" / "duibiao" / "视频-douyin-1001.md"
    text = video.read_text(encoding="utf-8")
    brain.write(
        video,
        brain.set_field(text, "报告", "deliverables/mmb-baogao/001-v1/早餐店用AI理账-内容拆解.pdf"),
    )

    page = creation.render_videos(home)

    assert 'href="/d/mmb-baogao/001-v1/index.html"' in page
    assert 'data-href="/d/mmb-baogao/001-v1/index.html"' in page
    assert "/d/mmb-baogao/001-v1/早餐店用AI理账-内容拆解.pdf" not in page
    assert creation._artifact_href("/d/mmb-baogao/001-v1/%E6%8B%86%E8%A7%A3.pdf") == "/d/mmb-baogao/001-v1/index.html"


def test_创作台页面_空状态_不摆空表_文案守卫(home: Path) -> None:
    videos = creation.render_videos(home)
    accounts = creation.render_accounts(home)

    for page in (videos, accounts):
        assert deliverable.self_contained(page) == []
        assert "<table" not in page
        assert "还没有" in page
        assert_copy_clean(visible_text(page), "创作台空态")
    assert "拆解" in videos and "搜索" not in videos


def test_创作台菜单_有数据才出现两项_地址与条数正确(home: Path) -> None:
    empty = creation.menu_items(home)
    assert [item["标题"] for item in empty] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    assert all(item["条数"] == 0 for item in empty)

    seed_creation_home(home)
    items = creation.menu_items(home)

    assert [item["标题"] for item in items] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    assert items[0]["地址"] == "/chuangzuotai/duibiao-zhanghao"
    assert items[1]["地址"] == "/chuangzuotai/duibiao-shipin"
    assert items[0]["条数"] == 2 and items[1]["条数"] == 3


def test_创作台路由_真实工作台_两页与空态(home: Path) -> None:
    seed_creation_home(home)
    server = serve(home)
    try:
        status, headers, body = server.get("/chuangzuotai/duibiao-zhanghao?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        accounts = body.decode("utf-8")
        assert "小美" in accounts and "定位" in accounts
        assert_copy_clean(visible_text(accounts), "/chuangzuotai/duibiao-zhanghao")

        status, headers, body = server.get("/chuangzuotai/duibiao-shipin?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        videos = body.decode("utf-8")
        assert "早餐店用 AI 理账" in videos and "三分钟学会手冲" in videos
        assert 'href="/d/mmb-baogao/001-v1/index.html"' in videos
        assert_copy_clean(visible_text(videos), "/chuangzuotai/duibiao-shipin")

        menu = server.json("/menu.json")
        creation_block = next(block for block in menu["块"] if block["名称"] == "创作台")
        assert [item["标题"] for item in creation_block["项"]] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
        assert all("条数" in item for item in creation_block["项"])
        assert next(block for block in menu["块"] if block["名称"] == "大脑")["项"][0]["标题"] == "长脑子"
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()
