"""复盘台账（票 74）：一次读账号作品列表，结构化写进内容记录并算赞藏比与同类对比。"""

from __future__ import annotations

import http.client
import json
import re
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean, visible_text

from mmb import brain, creation, deliverable, fupan, shipin, shouquan, workbench

TODAY = "2026-12-15"

DOUYIN_HTML = """<!DOCTYPE html>
<html><body>
<div class="creator-work-card-a1">
  <a href="https://www.douyin.com/video/1001">
    <h3 class="creator-work-card__title-x1">小店主用 AI 对进货账</h3>
  </a>
  <span class="creator-work-card__publish-x1">2026年12月10日 09:00</span>
  <div class="creator-work-card__metrics-x1">
    <span class="metric-label-a">播放</span><span class="metric-value-a">1.2万</span>
    <span class="metric-label-b">点赞</span><span class="metric-value-b">1200</span>
    <span class="metric-label-c">收藏</span><span class="metric-value-c">800</span>
    <span class="metric-label-d">分享</span><span class="metric-value-d">40</span>
    <span class="metric-label-e">评论</span><span class="metric-value-e">25</span>
  </div>
</div>
<div class="creator-work-card-a2">
  <a href="https://www.douyin.com/video/1002">
    <h3 class="creator-work-card__title-x2">三分钟学会手冲</h3>
  </a>
  <span class="creator-work-card__publish-x2">2026年12月11日 10:00</span>
  <div class="creator-work-card__metrics-x2">
    <span class="metric-label-a">播放</span><span class="metric-value-a">8000</span>
    <span class="metric-label-b">点赞</span><span class="metric-value-b">240</span>
    <span class="metric-label-c">收藏</span><span class="metric-value-c">480</span>
    <span class="metric-label-d">分享</span><span class="metric-value-d">10</span>
    <span class="metric-label-e">评论</span><span class="metric-value-e">6</span>
  </div>
</div>
</body></html>
"""


def initialized_home(home: Path) -> None:
    brain.make_skeleton(home)
    user = home / ".mmb" / "brain" / "USER.md"
    brain.write(user, brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"))


def seed_record(
    home: Path,
    serial: str,
    title: str,
    *,
    stage: str = "已发布",
    link: str = "https://www.douyin.com/video/1001",
    timeline: str = "2026-12-10 剪辑：剪完了。",
) -> Path:
    return shipin.create(
        home,
        serial=serial,
        title=title,
        platform="抖音",
        stage=stage,
        video="",
        link=link,
        timeline=timeline,
    )


def write_duibiao(
    home: Path,
    filename: str,
    fields: dict[str, str | Sequence[str]],
) -> Path:
    path = home / ".mmb" / "brain" / "duibiao" / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    text = brain.page(fields, str(fields.get("标题") or filename), "当前结论。", [("当前结论", ["拆解完成。"])], [])
    path.write_text(text, encoding="utf-8")
    return path


def write_ledger_record(
    home: Path,
    serial: str,
    title: str,
    *,
    tags: Sequence[str],
    likes: str,
    collects: str,
) -> Path:
    path = seed_record(home, serial, title, timeline="2026-12-10 剪辑：剪完了。")
    shipin.update(
        path,
        {
            "阶段": "复盘",
            "点赞量": likes,
            "收藏量": collects,
            "标签": list(tags),
            "取数日期": TODAY,
        },
        [],
    )
    return path


def extract_works() -> tuple[shouquan.LedgerWork, ...]:
    return shouquan.extract_ledger_from_html(DOUYIN_HTML, "抖音", TODAY)


def test_台账_浏览器只读_一次多条_写入已有与新建_时间线只追加(home: Path) -> None:
    initialized_home(home)
    old = seed_record(home, "001", "小店主用 AI 对进货账")
    works = extract_works()
    assert [work.title for work in works] == ["小店主用 AI 对进货账", "三分钟学会手冲"]
    assert works[0].plays == "12000" and works[0].likes == "1200" and works[0].collects == "800"
    assert works[0].shares == "40" and works[0].comments == "25"
    assert works[0].published == "2026-12-10"
    assert works[0].link == "https://www.douyin.com/video/1001"
    assert works[0].work_id == "1001"

    saved = fupan.save_ledger(home, works, source="浏览器只读", fetched_on=TODAY, platform="抖音")

    assert len(saved.items) == 2
    assert saved.items[0].created is False and saved.items[1].created is True
    text = old.read_text(encoding="utf-8")
    assert brain.read_field(old, "阶段") == "复盘"
    assert brain.read_field(old, "标题") == "小店主用 AI 对进货账"
    assert brain.read_field(old, "作品ID") == "1001"
    assert brain.read_field(old, "发布链接") == "https://www.douyin.com/video/1001"
    assert brain.read_field(old, "发布日期") == "2026-12-10"
    assert brain.read_field(old, "播放量") == "12000"
    assert brain.read_field(old, "点赞量") == "1200"
    assert brain.read_field(old, "收藏量") == "800"
    assert brain.read_field(old, "转发量") == "40"
    assert brain.read_field(old, "评论量") == "25"
    assert brain.read_field(old, "点赞收藏比") == "1.50"
    assert brain.read_field(old, "数据来源") == "浏览器只读"
    assert brain.read_field(old, "取数日期") == TODAY
    assert brain.read_list(old, "标签") == ["AI", "开店"]
    assert "2026-12-10 剪辑：剪完了。" in text
    assert "阶段从「已发布」推进到「复盘」" in text
    assert text.count("账号台账（浏览器只读）更新作品数据") == 1
    assert "取数日期 2026-12-15" in text

    new_page = home / ".mmb" / "brain" / "shipin" / "002.md"
    assert new_page.is_file()
    assert brain.read_field(new_page, "阶段") == "复盘"
    assert brain.read_field(new_page, "标题") == "三分钟学会手冲"
    assert brain.read_field(new_page, "播放量") == "8000"
    assert brain.read_field(new_page, "点赞收藏比") == "0.50"
    assert brain.read_list(new_page, "标签") == ["咖啡", "教程"]
    assert brain.read_field(new_page, "作品ID") == "1002"

    again = fupan.save_ledger(home, works, source="浏览器只读", fetched_on=TODAY, platform="抖音")
    assert all(not item.created for item in again.items)
    assert old.read_text(encoding="utf-8").count("账号台账（浏览器只读）更新作品数据") == 1
    assert len(list((home / ".mmb" / "brain" / "shipin").glob("*.md"))) == 2


def test_台账_按作品ID匹配_标题改了也不串_歧义不写(home: Path) -> None:
    initialized_home(home)
    old = seed_record(home, "001", "旧标题")
    shipin.update(old, {"作品ID": "1001"}, [])
    work = shouquan.LedgerWork(
        title="改了的新标题",
        platform="抖音",
        work_id="1001",
        link="https://www.douyin.com/video/1001",
        published="2026-12-12",
        plays="900",
        likes="90",
        collects="45",
        shares="3",
        comments="2",
    )

    saved = fupan.save_ledger(home, (work,), source="浏览器只读", fetched_on=TODAY, platform="抖音")

    assert saved.items[0].record.serial == "001"
    assert brain.read_field(old, "标题") == "改了的新标题"
    assert len(list((home / ".mmb" / "brain" / "shipin").glob("*.md"))) == 1

    duplicate_home = home.parent / "duplicate-home"
    duplicate_home.mkdir()
    initialized_home(duplicate_home)
    first = seed_record(duplicate_home, "001", "同名视频")
    second = seed_record(duplicate_home, "002", "同名视频", link="")
    before_first = first.read_text(encoding="utf-8")
    before_second = second.read_text(encoding="utf-8")
    ambiguous = shouquan.LedgerWork(title="同名视频", platform="抖音", plays="10", likes="2", collects="1")
    with pytest.raises(fupan.FupanError):
        fupan.save_ledger(duplicate_home, (ambiguous,), source="浏览器只读", fetched_on=TODAY, platform="抖音")
    assert first.read_text(encoding="utf-8") == before_first
    assert second.read_text(encoding="utf-8") == before_second


def test_赞藏比_缺失或收藏为0写未获取() -> None:
    assert fupan.like_collect_ratio("1200", "800") == "1.50"
    assert fupan.like_collect_ratio("5", "10") == "0.50"
    assert fupan.like_collect_ratio("1200", "0") == "未获取"
    assert fupan.like_collect_ratio("1200", "") == "未获取"
    assert fupan.like_collect_ratio("未获取", "800") == "未获取"


def test_同类对比_拆解对标同赛道优先_标来源与取数日期(home: Path) -> None:
    initialized_home(home)
    write_duibiao(
        home,
        "视频-douyin-1.md",
        {
            "页面": "对标视频",
            "标题": "对标一",
            "平台": "抖音",
            "赛道": "AI 工具",
            "点赞": "12000",
            "收藏": "8000",
            "拆解日期": "2026-12-14",
        },
    )
    write_duibiao(
        home,
        "视频-douyin-2.md",
        {
            "页面": "对标视频",
            "标题": "对标二",
            "平台": "抖音",
            "赛道": "AI 工具",
            "点赞": "8000",
            "收藏": "4000",
            "拆解日期": "2026-12-14",
        },
    )
    work = shouquan.LedgerWork(
        title="小店主用 AI 整理进货账",
        platform="抖音",
        plays="12000",
        likes="1200",
        collects="800",
    )

    fupan.save_ledger(
        home,
        (work,),
        source="浏览器只读",
        fetched_on=TODAY,
        platform="抖音",
        tags={"小店主用 AI 整理进货账": ("AI 工具", "开店")},
    )

    page = home / ".mmb" / "brain" / "shipin" / "001.md"
    peer = brain.read_field(page, "同类对比") or ""
    assert "点赞中位数 10000" in peer
    assert "收藏中位数 6000" in peer
    assert "拆解对标" in peer
    assert "取数日期 2026-12-15" in peer


def test_同类对比_无对标时用本账号同类中位数_都没有写数据不足(home: Path) -> None:
    initialized_home(home)
    write_ledger_record(home, "001", "咖啡入门一", tags=("咖啡",), likes="1000", collects="300")
    write_ledger_record(home, "002", "咖啡入门二", tags=("咖啡",), likes="3000", collects="500")
    work = shouquan.LedgerWork(title="咖啡拉花", platform="抖音", likes="600", collects="200")

    fupan.save_ledger(
        home,
        (work,),
        source="浏览器只读",
        fetched_on=TODAY,
        platform="抖音",
        tags={"咖啡拉花": ("咖啡",)},
    )

    page = home / ".mmb" / "brain" / "shipin" / "003.md"
    peer = brain.read_field(page, "同类对比") or ""
    assert "点赞中位数 2000" in peer
    assert "收藏中位数 400" in peer
    assert "本账号同类" in peer
    assert "取数日期 2026-12-15" in peer

    lonely = shouquan.LedgerWork(title="第一次做直播", platform="抖音", likes="10", collects="2")
    fupan.save_ledger(
        home,
        (lonely,),
        source="浏览器只读",
        fetched_on=TODAY,
        platform="抖音",
        tags={"第一次做直播": ("直播",)},
    )
    lonely_page = home / ".mmb" / "brain" / "shipin" / "004.md"
    lonely_peer = brain.read_field(lonely_page, "同类对比") or ""
    assert lonely_peer.startswith("数据不足")
    assert "取数日期 2026-12-15" in lonely_peer


def test_会员多条导出CSV_导入并写标签(home: Path) -> None:
    initialized_home(home)
    export = home.parent / "账号作品.csv"
    export.write_text(
        "作品ID,标题,链接,发布日期,播放量,点赞,收藏,转发,评论,标签\n"
        "2001,早餐店对账,https://www.douyin.com/video/2001,2026-12-01,15000,900,600,20,12,开店|AI\n",
        encoding="utf-8",
    )

    works = fupan.load_ledger_export(export, "抖音")
    assert len(works) == 1
    assert works[0].title == "早餐店对账" and works[0].likes == "900"
    assert works[0].tags == ("开店", "AI")
    saved = fupan.save_ledger(home, works, source="会员导出", fetched_on=TODAY, platform="抖音")
    assert saved.items[0].created is True
    page = home / ".mmb" / "brain" / "shipin" / "001.md"
    assert brain.read_list(page, "标签") == ["开店", "AI"]
    assert brain.read_field(page, "点赞收藏比") == "1.50"


def test_标签写回接口已停用_网页不能修改大脑(home: Path) -> None:
    initialized_home(home)
    page = seed_record(home, "001", "小店主用 AI 对进货账", stage="复盘", timeline="2026-12-10 剪辑：剪完了。")
    httpd = workbench.start(home, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    port = httpd.server_address[1]

    def post(payload: Any, *, origin: str | None = None, content_type: str = "application/json") -> tuple[int, dict[str, Any]]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        conn.request(
            "POST",
            "/api/fupan/tags",
            body=raw,
            headers={
                "Content-Type": content_type,
                "Origin": origin if origin is not None else f"http://127.0.0.1:{port}",
            },
        )
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, json.loads(body.decode("utf-8"))

    try:
        status, data = post({"记录": "001", "标签": ["AI", "早餐"]})
        assert status == 404 and data["ok"] is False, data
        assert brain.read_list(page, "标签") == []
        assert "在台账里改了标签" not in page.read_text(encoding="utf-8")
    finally:
        httpd.shutdown()
        httpd.server_close()


HEADERS = ["视频标题", "链接", "播放", "点赞", "收藏", "转发", "评论", "点赞收藏比", "同类对比", "标签", "首日/三日要点", "复盘状态"]


def seed_ledger_for_page(home: Path) -> None:
    initialized_home(home)
    works = (
        shouquan.LedgerWork(
            title="小店主用 AI 对进货账",
            platform="抖音",
            work_id="1001",
            link="https://www.douyin.com/video/1001",
            published="2026-12-10",
            plays="12000",
            likes="1200",
            collects="800",
            shares="40",
            comments="25",
        ),
        shouquan.LedgerWork(
            title="三分钟学会手冲",
            platform="抖音",
            work_id="1002",
            link="https://www.douyin.com/video/1002",
            published="2026-12-11",
            plays="8000",
            likes="240",
            collects="480",
            shares="10",
            comments="6",
        ),
        shouquan.LedgerWork(
            title="职场转行先算三笔账",
            platform="抖音",
            work_id="1003",
            link="https://www.douyin.com/video/1003",
            published="2026-12-12",
            plays="60000",
            likes="300",
            collects="0",
            shares="50",
            comments="30",
        ),
    )
    fupan.save_ledger(
        home,
        works,
        source="浏览器只读",
        fetched_on=TODAY,
        platform="抖音",
        tags={
            "小店主用 AI 对进货账": ("AI 工具", "早餐"),
            "三分钟学会手冲": ("咖啡", "教程"),
            "职场转行先算三笔账": ("职场",),
        },
    )
    report_html = (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<link rel="icon" href="data:,"><title>复盘报告</title></head>'
        "<body><h1>小店主用 AI 对进货账 复盘</h1><p>首日表现稳定。</p></body></html>\n"
    )
    deliverable.write(
        home,
        "mmb-baogao",
        "001-v1",
        {
            "标题": "小店主用 AI 对进货账 复盘",
            "类型": "报告",
            "日期": TODAY,
            "入口文件": "index.html",
            "skill": "mmb-baogao",
            "版本": 1,
            "编号": "001",
            "大脑页面": ["brain/shipin/001.md"],
        },
        report_html,
    )


def test_创作台复盘台账_真实字段_列齐_标签与报告链接_菜单顺序(home: Path) -> None:
    seed_ledger_for_page(home)

    page = creation.render_fupan(home)

    assert deliverable.self_contained(page) == []
    assert 'class="desk-item desk-ledger"' in page
    assert "小店主用 AI 对进货账" in page and "三分钟学会手冲" in page
    assert "1.50" in page and "0.50" in page and "未获取" in page
    assert "同类对比" in page and "数据不足" in page
    assert 'href="/d/mmb-baogao/001-v1/index.html"' in page
    assert 'data-href="/d/mmb-baogao/001-v1/index.html"' in page
    assert 'class="tag-chip"' in page and 'data-serial="001"' in page
    assert "/api/fupan/tags" not in page
    assert "修改标签" not in visible_text(page) and "保存" not in visible_text(page)
    assert 'id="desk-q"' in page and 'data-desk-metric' in page
    assert 'data-key="likes"' in page
    assert_copy_clean(visible_text(page), "创作台·复盘台账")

    from test_creation_lists import seed_lists_home

    seed_lists_home(home)
    items = creation.menu_items(home)
    assert [item["标题"] for item in items] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    review = next(item for item in items if item["标题"] == "复盘")
    assert review["地址"] == "/chuangzuotai/fupan"
    assert review["条数"] == 3


def test_创作台复盘台账_空态与路由(home: Path) -> None:
    empty = creation.render_fupan(home)
    assert deliverable.self_contained(empty) == []
    assert "<table" not in empty
    assert "还没有复盘台账" in empty
    assert_copy_clean(visible_text(empty), "复盘台账空态")
    assert [item["标题"] for item in creation.menu_items(home)] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    assert all(item["条数"] == 0 for item in creation.menu_items(home))

    seed_ledger_for_page(home)
    from test_creation import serve

    server = serve(home)
    try:
        status, headers, body = server.get("/chuangzuotai/fupan?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        text = body.decode("utf-8")
        assert "小店主用 AI 对进货账" in text and "/d/mmb-baogao/001-v1/index.html" in text
        assert "/api/fupan/tags" not in text
        assert_copy_clean(visible_text(text), "/chuangzuotai/fupan")
        menu = server.json("/menu.json")
        creation_block = next(block for block in menu["块"] if block["名称"] == "创作台")
        assert [item["标题"] for item in creation_block["项"]] == ["对标账号", "对标视频", "选题", "复盘", "逐字稿"]
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()


def test_台账参数_中文提示与默认通道说明() -> None:
    args = fupan.parse_args(["--台账", "--授权", "browser", "--页面", "https://creator.douyin.com/creator-micro/content/manage", "--平台", "抖音"])
    assert args.ledger is True and args.channel == "browser"
    args = fupan.parse_args(["--台账", "--导入", "账号作品.csv", "--平台", "抖音", "--标签", "早餐店对账=开店,AI"])
    assert args.ledger_import == "账号作品.csv" and args.tags == ["早餐店对账=开店,AI"]
    with pytest.raises(SystemExit):
        fupan.parse_args(["--台账"])
    with pytest.raises(SystemExit):
        fupan.parse_args(["--标签", "标题=标签", "--授权", "browser", "--页面", "https://creator.douyin.com/creator-micro/content/manage", "--记录", "001"])
    with pytest.raises(fupan.FupanError):
        fupan.parse_tag_assignments(["没有等号的写法"])
    assert "浏览器只读" in shouquan.platform_note("抖音")
    assert "可选备选" in shouquan.platform_note("抖音")
    assert "浏览器只读" in shouquan.platform_note("小红书")
    assert "浏览器只读" in shouquan.platform_note("视频号")
