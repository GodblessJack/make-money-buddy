"""大脑星图（票 71）：服务端从真实大脑页与素材库构建图数据、渲染自包含星图页与空态。

只测对外行为：图数据里的节点/连线/素材缩略信息、页面可见文案、路由与同源资源。
浏览器里的 3D 与无 WebGL 的 2D 降级交互见 tests/test_brainmap_browser.py。
"""

from __future__ import annotations

import http.client
import threading
from pathlib import Path
from typing import Any

from copy_guard import assert_copy_clean, visible_text
from helpers import REPO_ROOT
from test_workbench import seed_sucai_library

from mmb import brain, brainmap, deliverable, workbench, xiangmu


def write_page(home: Path, relative: str, fields: dict[str, object], body: str = "内容正文。") -> Path:
    """在假大脑里写一页：frontmatter 按键写，列表写成 JSON 数组。"""
    path = home / ".mmb" / "brain" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["---"]
    import json

    for key, value in fields.items():
        lines.append(f"{key}: {json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value}")
    lines += ["---", "", f"# {fields.get('标题', fields.get('页面', '记录'))}", "", body, ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def seed_graph_home(home: Path) -> None:
    """一套真实形状的大脑：项目、选题、对标、逐字稿、内容记录、洞察、资料、素材库与占位页。"""
    xiangmu.new(
        home,
        "早餐店的一天",
        platform="抖音",
        stage="剪辑",
        links=["brain/xuanti/001.md", "brain/zhuizigao/001-v1.md"],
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
            "赛道": "小店主用 AI",
            "参考对标": "duibiao/视频-douyin-1.md",
            "项目": "p001",
            "标签": ["AI", "早餐"],
            "关联": ["brain/duibiao/视频-douyin-1.md"],
            "日期": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    write_page(
        home,
        "duibiao/视频-douyin-1.md",
        {
            "页面": "对标视频",
            "标题": "小店主用 AI 理账",
            "平台": "douyin",
            "平台名": "抖音",
            "作者": "小美",
            "钩子类型": "冲突",
            "结构骨架": "问题-演示-结果",
            "对标账号": "账号-douyin-小美.md",
            "项目": "p001",
            "标签": ["对标", "AI"],
            "拆解日期": "2026-12-13",
            "更新": "2026-12-13",
        },
    )
    write_page(
        home,
        "duibiao/账号-douyin-小美.md",
        {
            "页面": "对标账号",
            "标题": "小美",
            "平台名": "抖音",
            "作者": "小美",
            "项目": "p001",
            "更新": "2026-12-13",
        },
    )
    write_page(
        home,
        "zhuizigao/001-v1.md",
        {
            "页面": "逐字稿",
            "稿号": "001",
            "版本": "1",
            "标题": "进货账",
            "关联选题": "xuanti/001.md",
            "阶段": "草稿",
            "项目": "p001",
            "关联": ["brain/xuanti/001.md"],
            "日期": "2026-12-14",
            "更新": "2026-12-14",
        },
    )
    write_page(
        home,
        "dongcha/001.md",
        {
            "页面": "洞察",
            "标题": "以后都用短句",
            "原话": "以后都用短句。",
            "类别": "要求",
            "规则": "长期规则",
            "日期": "2026-12-15",
            "写回": "我的品味 · 语气",
            "项目": "p001",
        },
    )
    write_page(home, "ziliao/一篇.md", {"标题": "飞书一篇", "更新": "2026-12-14", "标签": ["资料"]})
    write_page(home, "ziliao/散记.md", {"标题": "没有归属的散记", "更新": "2026-12-12"})
    write_page(home, "ziliao/占位.md", {"标题": "占位页", "占位": "是", "更新": "2026-12-12"})
    write_page(
        home,
        "shipin/001.md",
        {
            "页面": "内容记录",
            "标题": "早餐视频",
            "阶段": "剪辑",
            "平台": "抖音",
            "关联选题": "xuanti/001.md",
            "项目": "p001",
            "关联": ["brain/zhuizigao/001-v1.md"],
            "日期": "2026-12-14",
        },
    )
    seed_sucai_library(home)


def node_named(data: dict[str, Any], name: str) -> dict[str, Any]:
    found = [node for node in data["nodes"] if node["name"] == name]
    assert found, name
    node: dict[str, Any] = found[0]
    return node


def pair(data: dict[str, Any], source: dict[str, Any], target: dict[str, Any]) -> float | None:
    for link in data["links"]:
        if {link["source"], link["target"]} == {source["id"], target["id"]}:
            return float(link["w"])
    return None


def test_图数据_全部由真实大脑页与素材库构建(home: Path) -> None:
    seed_graph_home(home)

    data = brainmap.build_graph(home)

    assert set(data["domains"]) == {
        "core",
        "gainian",
        "xiangmu",
        "sucai",
        "ziliao",
        "duibiao",
        "dongcha",
        "xuanti",
        "zhuizigao",
        "shipin",
    }
    core = next(node for node in data["nodes"] if node["isCore"])
    assert core["name"] == "我的大脑" and core["domain"] == "core" and core["label"] is True
    assert data["stats"] == {
        "total": 13,
        "classes": 8,
        "projects": 1,
        "relations": 0,
        "unlinked": 6,
    }
    counts = {item["key"]: item["count"] for item in data["filters"]}
    assert counts == {"all": 13, "gainian": 0, "sucai": 4, "ziliao": 2, "duibiao": 2, "dongcha": 1}
    assert "占位页" not in [node["name"] for node in data["nodes"]]
    assert all("早餐店老板的一天" not in node["name"] for node in data["nodes"])
    assert all("嘴碎" not in node["name"] and "手冲咖啡" not in node["name"] for node in data["nodes"])

    project = node_named(data, "早餐店的一天")
    assert project["domain"] == "xiangmu" and project["href"] == "/projects/p001"
    assert project["extra"].get("阶段") == "剪辑" and project["extra"].get("平台") == "抖音"
    assert "p001" not in str(project["extra"]) and "p001" not in project["name"]

    xuanti = node_named(data, "早餐店对账")
    assert xuanti["href"].startswith("/brain/page/xuanti/001")
    assert xuanti["extra"].get("状态") == "采纳"
    assert "早餐" in xuanti["tags"]

    video = node_named(data, "小店主用 AI 理账")
    assert video["kind"] == "对标视频" and video["extra"].get("作者") == "小美"
    assert video["href"].startswith("/brain/page/duibiao/")

    insight = node_named(data, "以后都用短句")
    assert insight["quote"] == "以后都用短句。" and insight["kind"] == "洞察"

    script = node_named(data, "进货账")
    assert script["domain"] == "zhuizigao" and script["extra"].get("版本") == "第 1 版"
    assert script["href"].startswith("/brain/page/zhuizigao/")

    # 连线来自统一关联字段、项目字段、跨域引用与项目页关联
    assert pair(data, core, project) == 1.0
    assert pair(data, project, xuanti) is not None
    assert pair(data, project, script) is not None
    assert pair(data, xuanti, video) is not None
    assert pair(data, script, xuanti) is not None
    video_account = node_named(data, "小美")
    assert pair(data, video, video_account) is not None
    assert pair(data, insight, project) is not None
    shipin = node_named(data, "早餐视频")
    assert pair(data, shipin, script) is not None
    assert pair(data, shipin, xuanti) is not None
    orphan = node_named(data, "没有归属的散记")
    assert pair(data, core, orphan) is None


def test_图数据_素材节点带真实缩略图时长与转写摘要(home: Path) -> None:
    seed_graph_home(home)

    data = brainmap.build_graph(home)

    video = node_named(data, "早餐制作")
    assert video["domain"] == "sucai" and video["href"] == "/brain/sucai/sp-0000000001"
    assert video["thumb"]["src"].startswith("data:image/")
    assert "12.5" in video["thumb"]["dur"]
    assert video["thumb"]["snippet"]
    image = node_named(data, "门头照")
    assert image["thumb"]["src"].startswith("data:image/")
    text = node_named(data, "开场白脚本")
    assert text["thumb"]["snippet"]
    assert "大家好" in text["thumb"]["snippet"] or "开场白" in text["thumb"]["snippet"]
    audio = node_named(data, "店里的声音")
    assert "欢迎光临" in audio["thumb"]["snippet"]
    assert audio["thumb"]["dur"]


def test_星图页_自包含_真实数据_无外网_文案守卫(home: Path) -> None:
    seed_graph_home(home)

    page = brainmap.render_brain_map(home)

    assert page.startswith("<!DOCTYPE html>")
    assert deliverable.self_contained(page) == []
    assert "#17220F" in page and "#F4EFDF" in page
    assert "/assets/mmb-theme/smiley-oblique.woff2" in page
    assert "data:image/png;base64," in page
    assert "/assets/mmb-graph/3d-force-graph.min.js" in page
    assert "ForceGraph3D" in page and "hasWebGL" in page and "init2DGraph" in page
    assert "AUTO_ROTATE_SPEED = 0.42" in page
    assert "prefers-reduced-motion: reduce" in page
    assert "controls.autoRotate = !selected && !pointerPaused && !focusPaused && !document.hidden && !reduceMotion;" in page
    assert "document.addEventListener(\"visibilitychange\", syncGraphAutoRotate);" in page
    assert "document.addEventListener(\"pointermove\", pauseForPointer" in page
    assert "pointerIdleTimer = setTimeout" in page
    assert "早餐店的一天" in page and "早餐店对账" in page and "早餐制作" in page
    assert "http://" not in page and "https://" not in page
    visible = visible_text(page)
    assert "p001" not in visible and ".md" not in visible
    assert_copy_clean(visible, "大脑星图")
    for word in ("全部", "素材库", "知道的事", "对标库", "我的洞察"):
        assert word in visible, word


def test_空大脑_星图页给正式空状态(home: Path) -> None:
    page = brainmap.render_brain_map(home)

    assert deliverable.self_contained(page) == []
    assert "大脑里还没有内容" in page
    assert "/assets/mmb-graph/3d-force-graph.min.js" not in page
    assert "http://" not in page and "https://" not in page
    assert_copy_clean(visible_text(page), "空大脑星图")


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


def serve(home: Path) -> Running:
    httpd = workbench.start(home, port=0, repo=REPO_ROOT)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return Running(httpd)


def test_工作台路由_大脑星图与同源图库_空态(home: Path) -> None:
    seed_graph_home(home)
    server = serve(home)
    try:
        status, headers, body = server.get("/brain?embed=1")
        assert status == 200 and headers["content-type"].startswith("text/html")
        csp = headers.get("content-security-policy", "")
        assert "script-src 'self' 'unsafe-inline'" in csp and "font-src 'self'" in csp
        page = body.decode("utf-8")
        assert "早餐店的一天" in page and "3d-force-graph.min.js" in page
        assert deliverable.self_contained(page) == []
        assert_copy_clean(visible_text(page), "/brain")

        status, _, body = server.get("/brain?type=sucai&embed=1")
        assert status == 200 and "3d-force-graph.min.js" in body.decode("utf-8")

        status, headers, _ = server.get("/assets/mmb-graph/3d-force-graph.min.js")
        assert status == 200 and "javascript" in headers["content-type"]

        status, _, body = server.get("/brain/overview?embed=1")
        assert status == 200 and "我的大脑" in body.decode("utf-8")
        assert "/brain" in body.decode("utf-8")
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()


def test_工作台路由_空大脑星图正式空态(home: Path) -> None:
    server = serve(home)
    try:
        status, _, body = server.get("/brain?embed=1")
        assert status == 200
        page = body.decode("utf-8")
        assert "大脑里还没有内容" in page
        assert deliverable.self_contained(page) == []
        assert_copy_clean(visible_text(page), "空大脑 /brain")
    finally:
        server.httpd.shutdown()
        server.httpd.server_close()
