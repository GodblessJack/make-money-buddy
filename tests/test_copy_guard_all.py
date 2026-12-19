"""全站文案守卫（票 77）：真实形状的大脑数据、项目、工作日志与交付物在工作台每个入口都过禁用词扫描。"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, banned_hits, visible_text

from mmb import brain, deliverable, workbench, xiangmu

BRAIN = Path(".mmb") / "brain"


class _Running:
    def __init__(self, httpd: workbench.WorkbenchServer) -> None:
        self.httpd = httpd
        self.port = httpd.server_address[1]

    def get(self, path: str) -> tuple[int, str]:
        import urllib.parse
        import urllib.request

        quoted = "/".join(urllib.parse.quote(part, safe="") for part in path.split("/"))
        if path.startswith("/") and quoted.startswith("/"):
            quoted = quoted
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{quoted}") as response:
                return response.status, response.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode("utf-8", errors="replace")


@pytest.fixture
def server(home: Path) -> Iterator[Callable[[], _Running]]:
    started: list[workbench.WorkbenchServer] = []

    def start() -> _Running:
        httpd = workbench.start(home, port=0)
        import threading

        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return _Running(httpd)

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def write_page(home: Path, relative: str, text: str) -> Path:
    path = home / BRAIN / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def seed_real_shaped(home: Path) -> None:
    brain.make_skeleton(home)
    root = home / BRAIN
    user = root / "USER.md"
    user.write_text(brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"), encoding="utf-8")
    write_page(
        home,
        "shengyi/main.md",
        "---\n页面: \"我的生意\"\n更新: \"2026-12-15\"\n占位: \"否\"\n---\n\n"
        "# 我的生意\n\n## 基本情况\n\n- 卖什么：给小店主做的账务训练营\n- 怎么交付：线上训练营\n",
    )
    write_page(
        home,
        "pinwei/main.md",
        "---\n页面: \"我的品味\"\n更新: \"2026-12-15\"\n占位: \"否\"\n---\n\n"
        "# 我的品味\n\n## 口吻与红线\n\n- 语气：直接，像老朋友聊天\n",
    )
    write_page(
        home,
        "zhanghao/main.md",
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n主页: \"抖音，阿珍（没给主页链接）\"\n品牌名: \"阿珍\"\n定位: \"帮小店主理清进货账\"\n更新: \"2026-12-15\"\n---\n\n"
        "# 账号档案\n\n## 档案\n\n- 平台：抖音（从主页认出来的）\n- 主页：抖音，阿珍（没给主页链接）\n- 品牌名：阿珍\n- 定位：帮小店主理清进货账\n",
    )
    xiangmu.new(home, "小店主用 AI 理账", platform="抖音", stage="逐字稿")
    script_page = write_page(
        home,
        "zhuizigao/001-v1.md",
        "---\n页面: \"逐字稿\"\n稿号: \"001\"\n版本: \"1\"\n标题: \"小店主用 AI 理账\"\n阶段: \"草稿\"\n项目: \"p001\"\n更新: \"2026-12-15\"\n---\n\n"
        "# 逐字稿：小店主用 AI 理账\n\n第 1 版 · 草稿 · 2026-12-15\n\n## 正文\n\n拍一张进货单，让 AI 念给你听。\n\n## 时间线\n\n- 2026-12-15 逐字稿：写好了《小店主用 AI 理账》第 1 版\n",
    )
    manifest: dict[str, object] = {
        "标题": "小店主用 AI 理账", "类型": "逐字稿", "日期": "2026-12-15", "入口文件": "index.html",
        "skill": "mmb-zhuizigao", "版本": 1, "编号": "001", "大脑页面": ["brain/zhuizigao/001-v1.md"],
    }
    deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest, "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><title>逐字稿</title></head><body><h1>小店主用 AI 理账</h1></body></html>")
    xiangmu.attach(home, "p001", brain_page="brain/zhuizigao/001-v1.md")
    hf_manifest: dict[str, object] = {
        "标题": "小店主用 AI 理账动画选单", "类型": "选单页", "日期": "2026-12-15", "入口文件": "index.html",
        "skill": "mmb-donghua-hyperframes", "版本": 1, "编号": "xuandan-01", "大脑页面": [],
    }
    deliverable.write(
        home, "mmb-donghua-hyperframes", "xuandan-01-v1", hf_manifest,
        "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><title>动画选单</title></head><body><h1>小店主用 AI 理账动画选单</h1></body></html>",
    )
    xiangmu.attach(
        home, "p001",
        manifest=home / ".mmb" / "deliverables" / "mmb-donghua-hyperframes" / "xuandan-01-v1" / "manifest.json",
    )
    write_page(
        home,
        "xuanti/001.md",
        "---\n页面: \"选题\"\n编号: \"001\"\n标题: \"小店主用 AI 对进货账\"\n状态: \"待定\"\n"
        "参考对标: \"brain/duibiao/视频-douyin-1001.md\"\n关联报告: \"deliverables/mmb-baogao/001-v1/index.html\"\n"
        "项目: \"p001\"\n更新: \"2026-12-15\"\n---\n\n# 选题：小店主用 AI 对进货账\n\n"
        "一条候选选题：角度、理由、参考的对标与当前状态都在下面。这个页面是它的当前结论，底部时间线只追加。\n\n"
        "## 参考对标\n\n- 《早餐店老板对账》（抖音，@阿珍对标）：brain/duibiao/视频-douyin-1001.md；报告：deliverables/mmb-baogao/001-v1/index.html\n\n"
        "## 时间线\n\n- 2026-12-15 选题：整理了 1 条选题，选题页第 1 版\n",
    )
    write_page(
        home,
        "log/2026-12.md",
        "---\n页面: \"工作日志\"\n月份: \"2026-12\"\n更新: \"2026-12-15\"\n---\n\n# 工作日志（2026-12）\n\n## 时间线\n\n"
        "- 2026-12-15 选题：整理了 1 条选题，选题页第 1 版\n"
        "- 2026-12-15 剪口播：剪完《进货账口播》，审查页第 1 版。\n"
        "- 2026-12-15 抖音封面：给《进货账》出了抖音封面，封面页第 1 版\n",
    )
    write_page(
        home,
        "dongcha/001.md",
        "---\n页面: \"洞察\"\n编号: \"001\"\n标题: \"以后都用短句\"\n类别: \"偏好\"\n日期: \"2026-12-15\"\n"
        "规则: \"长期规则\"\n原话: \"以后都用短句\"\n写回: \"我的品味 · 语气\"\n项目: \"p001\"\n---\n\n# 洞察：以后都用短句\n",
    )
    write_page(
        home,
        "sucai/sp-abc/main.md",
        "---\n页面: \"文本资产\"\n编号: \"sp-abc\"\n标题: \"开场白脚本\"\n类型: \"文本\"\n原文件: \"~/素材/开场白.md\"\n"
        "摘要: \"开场白文字稿\"\n更新: \"2026-12-15\"\n---\n\n# 开场白脚本\n",
    )


REAL_PATHS = [
    "/", "/menu.json", "/projects", "/projects/p001", "/about", "/about/dingwei",
    "/brain", "/brain/overview", "/brain/sucai", "/brain/sucai/sp-abc",
    "/brain/list/log", "/brain/list/xuanti", "/brain/list/dongcha", "/brain/list/sucai",
    "/brain/list/zhuizigao", "/brain/list/xiangmu", "/brain/list/zhanghao",
    "/brain/list/shengyi", "/brain/list/pinwei",
    "/brain/page/USER.md", "/brain/page/SOUL.md",
    "/brain/page/shengyi/main.md", "/brain/page/pinwei/main.md", "/brain/page/zhanghao/main.md",
    "/brain/page/xuanti/001.md", "/brain/page/xiangmu/p001.md", "/brain/page/zhuizigao/001-v1.md",
    "/brain/page/log/2026-12.md", "/brain/page/dongcha/001.md", "/brain/page/sucai/sp-abc/main.md",
    "/d/mmb-zhuizigao/001-v1/index.html",
    "/d/mmb-donghua-hyperframes/xuandan-01-v1/index.html",
]
EMPTY_PATHS = [
    "/", "/menu.json", "/projects", "/about", "/about/dingwei",
    "/brain", "/brain/sucai", "/brain/list/dongcha", "/brain/page/SOUL.md", "/brain/page/USER.md",
    "/brain/page/shengyi/main.md", "/brain/page/pinwei/main.md",
]


def check_all(server: Callable[[], _Running], paths: list[str]) -> None:
    running = server()
    for path in paths:
        status, body = running.get(path)
        assert status == 200, (path, status)
        if path == "/menu.json":
            data = json.loads(body)
            visible_parts: list[str] = []
            for block in data["块"]:
                visible_parts.extend([str(block.get("名称", "")), str(block.get("说明", ""))])
                for item in block.get("项") or []:
                    visible_parts.extend([str(item.get("标题", "")), str(item.get("说明", ""))])
            assert_copy_clean("\n".join(visible_parts), path)
            continue
        assert_copy_clean(visible_text(body), path)


def test_真实形状数据_工作台每个入口可见文字都过文案守卫(server: Callable[[], _Running], home: Path) -> None:
    seed_real_shaped(home)

    check_all(server, REAL_PATHS)


def _template_body(template: str) -> str:
    lines = template.splitlines()
    if lines and lines[0].strip() == "---":
        closing = next((index for index, line in enumerate(lines) if index > 0 and line.strip() == "---"), None)
        if closing is not None:
            lines = lines[closing + 1 :]
    return "\n".join(lines)


def test_默认大脑模板本身过文案守卫() -> None:
    assert_copy_clean(_template_body(brain.SOUL_TEMPLATE), "人设模板")
    assert_copy_clean(_template_body(brain.USER_TEMPLATE), "画像模板")
    assert_copy_clean(_template_body(brain.MEMORY_TEMPLATE), "长期记忆模板")


def test_空大脑的每个入口也过文案守卫(server: Callable[[], _Running], home: Path) -> None:
    brain.make_skeleton(home)
    check_all(server, EMPTY_PATHS)
