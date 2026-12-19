"""共享主题与工作台壳：命名色、字体、logo、同源白名单与移动端壳。"""

from __future__ import annotations

import http.client
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from mmb import theme, workbench


class _Running:
    def __init__(self, httpd: workbench.WorkbenchServer) -> None:
        self.httpd = httpd
        self.port = httpd.server_address[1]

    def get(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        body = response.read()
        headers_out = {name.lower(): value for name, value in response.getheaders()}
        conn.close()
        return response.status, headers_out, body


@pytest.fixture
def server(home: Path) -> Iterator[Callable[[], _Running]]:
    started: list[workbench.WorkbenchServer] = []

    def start() -> _Running:
        httpd = workbench.start(home, port=0)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        started.append(httpd)
        return _Running(httpd)

    yield start
    for httpd in started:
        httpd.shutdown()
        httpd.server_close()


def test_六个命名色与字体角色齐全() -> None:
    assert theme.TOKENS == {
        "ink": "#17220F",
        "moss": "#4E6A1C",
        "gold": "#E8B02E",
        "ember": "#D45A2C",
        "jade": "#2B7A72",
        "paper": "#F4EFDF",
    }
    assert set(theme.FONT_ROLES) == {"display", "body", "mono"}
    css = theme.css()
    for value in theme.TOKENS.values():
        assert value in css, value
    assert "stage-window" in css and "window-corners" in css and "signature" in css or "dlv-bar" in css
    assert "http://" not in css and "https://" not in css


def test_字体与logo随包提供_交付物可内联字体_不请求外网() -> None:
    assert (theme.ASSETS / "logo.png").is_file()
    assert (theme.ASSETS / "smiley-oblique.woff2").is_file()
    assert theme.logo_data_uri().startswith("data:image/png;base64,")
    inline = theme.css(inline_font=True)
    assert "data:font/woff2;base64," in inline
    assert theme.FONT_URL == "/assets/mmb-theme/smiley-oblique.woff2"
    assert theme.FONT_URL in theme.css()
    assert "http://" not in inline and "https://" not in inline


def test_工作台壳含新视觉_侧栏_移动抽屉_空状态与错误态(server: Callable[[], _Running]) -> None:
    status, headers, body = server().get("/")
    assert status == 200
    page = body.decode("utf-8")
    for marker in ('class="rail"', 'id="menu-toggle"', 'class="scrim"', 'class="topbar"', 'class="content"', "empty-state"):
        assert marker in page, marker
    for token in ("#17220F", "#4E6A1C", "#E8B02E", "#D45A2C", "#2B7A72", "#F4EFDF"):
        assert token in page, token
    assert "data:image/png;base64," in page
    assert "font-family: \"Smiley Sans\"" in page or '"Smiley Sans"' in page
    assert "/assets/mmb-theme/smiley-oblique.woff2" in page
    assert "http://" not in page and "https://" not in page
    assert "全部产物" not in page


def test_同源资源白名单_只放行主题字体与图谱库_别的404(server: Callable[[], _Running]) -> None:
    running = server()
    ok_theme, headers, body = running.get("/assets/mmb-theme/smiley-oblique.woff2")
    assert ok_theme == 200 and headers["content-type"] == "font/woff2"
    assert body[:4] == b"wOF2"
    ok_logo, headers, _ = running.get("/assets/mmb-theme/logo.png")
    assert ok_logo == 200 and headers["content-type"] == "image/png"
    ok_graph, headers, body = running.get("/assets/mmb-graph/3d-force-graph.min.js")
    assert ok_graph == 200 and "javascript" in headers["content-type"]
    assert b"ForceGraph" in body or len(body) > 100000
    # 目录里的其他文件不在白名单里：一律 404
    for blocked in (
        "/assets/mmb-theme/design-system.css",
        "/assets/mmb-theme/shell.html",
        "/assets/mmb-theme/theme.py",
        "/assets/mmb-theme/../theme.py",
        "/assets/other/smiley-oblique.woff2",
    ):
        assert running.get(blocked)[0] == 404, blocked


def test_大脑页面带新主题与同源字体许可(server: Callable[[], _Running], home: Path) -> None:
    page_path = home / ".mmb" / "brain" / "ziliao" / "一篇.md"
    page_path.parent.mkdir(parents=True, exist_ok=True)
    page_path.write_text("---\n标题: 飞书一篇\n---\n\n内容。\n", encoding="utf-8")
    status, headers, body = server().get("/brain/list/ziliao?embed=1")
    assert status == 200
    page = body.decode("utf-8")
    assert "#17220F" in page and "#F4EFDF" in page
    assert "/assets/mmb-theme/smiley-oblique.woff2" in page
    assert "font-src 'self'" in headers.get("content-security-policy", "")
    assert "http://" not in page and "https://" not in page
