"""文案守卫：壳与菜单的可见文字必须是正式产品、创作者视角。"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from copy_guard import assert_copy_clean, banned_hits, visible_text

from mmb import workbench, xiangmu


class _Running:
    def __init__(self, httpd: workbench.WorkbenchServer) -> None:
        self.httpd = httpd
        self.port = httpd.server_address[1]

    def get(self, path: str) -> tuple[int, bytes]:
        import http.client

        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path)
        response = conn.getresponse()
        body = response.read()
        conn.close()
        return response.status, body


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


def _all_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for key, item in value.items() for text in [str(key), *_all_strings(item)]]
    if isinstance(value, list):
        return [text for item in value for text in _all_strings(item)]
    return []


def test_文案守卫能抓到禁用词() -> None:
    assert banned_hits("这是原型页面") == ["原型", "页"]
    assert banned_hits("打开 ~/.mmb/brain/x.md 看看") != []
    assert banned_hits("看看这个文件路径") == ["文件路径"]
    assert banned_hits("你的素材、作品和想法，都在这里慢慢攒起来。") == []


def test_壳页面的可见文字通过文案守卫(server: Callable[[], _Running]) -> None:
    status, body = server().get("/")
    assert status == 200
    page = body.decode("utf-8")
    text = visible_text(page)
    assert_copy_clean(text, "工作台壳")
    assert "工作台" in text and "已保存" in text


def test_菜单可见文字通过文案守卫_没有全部产物(
    server: Callable[[], _Running], home: Path
) -> None:
    xiangmu.new(home, "早餐店的一天", platform="抖音", stage="选题")
    status, body = server().get("/menu.json")
    assert status == 200
    data: dict[str, Any] = json.loads(body.decode("utf-8"))
    visible_parts: list[str] = []
    for block in data["块"]:
        visible_parts.extend([str(block.get("名称", "")), str(block.get("说明", ""))])
        for item in block.get("项") or []:
            visible_parts.extend([str(item.get("标题", "")), str(item.get("说明", ""))])
    text = "\n".join(visible_parts)
    assert_copy_clean(text, "左菜单")
    assert "全部产物" not in text
    assert banned_hits("".join(_all_strings(data.get("统计", {})))) == []
