"""工作台：本地静态壳——只测对外行为：服务回的页面、菜单 JSON、交付物文件，以及命令行的输出。

一律在假的家目录里跑，服务用临时端口、跑完即关；只向 127.0.0.1 上刚起的服务发请求，不碰任何真实地址。
"""

from __future__ import annotations

import base64
import http.client
import html
import json
import re
import socket
import threading
import time
import webbrowser
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from helpers import REPO_ROOT, RunResult, run_python
from copy_guard import assert_copy_clean, visible_text

from mmb import brain, deliverable, workbench, xiangmu, zhuizigao

PAGE = "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n<title>t</title>\n</head>\n<body><p>稿</p></body>\n</html>\n"


def put(home: Path, skill: str, name: str, *, title: str, kind: str, date: str, version: int, serial: str, summary: str = "") -> Path:
    """在假的家目录里写出一个合格的交付物。"""
    manifest: dict[str, object] = {
        "标题": title,
        "类型": kind,
        "日期": date,
        "入口文件": "index.html",
        "skill": skill,
        "版本": version,
        "编号": serial,
        "大脑页面": [],
    }
    if summary:
        manifest["摘要"] = summary
    return deliverable.write(home, skill, name, manifest, PAGE)


class Running:
    """一个跑起来的工作台：端口与怎么问它。"""

    def __init__(self, httpd: workbench.WorkbenchServer) -> None:
        self.httpd = httpd
        self.port = httpd.server_address[1]

    def get(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        if path not in ("/", "/menu.json") and not path.startswith(("/api/", "/assets/")):
            path += ("&" if "?" in path else "?") + "embed=1"
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        body = response.read()
        headers_out = {name.lower(): value for name, value in response.getheaders()}
        conn.close()
        return response.status, headers_out, body

    def json(self, path: str) -> dict[str, Any]:
        status, _, body = self.get(path)
        assert status == 200, body
        data: dict[str, Any] = json.loads(body.decode("utf-8"))
        return data

    def post(self, path: str, payload: object, headers: dict[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        raw = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers = {"Content-Type": "application/json; charset=utf-8", "Origin": f"http://127.0.0.1:{self.port}"}
        if headers is not None:
            req_headers.update(headers)
        conn.request("POST", path, body=raw, headers=req_headers)
        response = conn.getresponse()
        body = response.read()
        headers_out = {name.lower(): value for name, value in response.getheaders()}
        conn.close()
        return response.status, headers_out, body


@pytest.fixture
def serve(home: Path) -> Iterator[Callable[[], Running]]:
    """起一个工作台（临时端口），测试结束即关。"""
    running: list[workbench.WorkbenchServer] = []

    def start() -> Running:
        httpd = workbench.start(home, port=0)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        running.append(httpd)
        return Running(httpd)

    yield start
    for httpd in running:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def serve_from(home: Path) -> Iterator[Callable[[Path], Running]]:
    """起一个指定仓库目录的工作台（临时端口），测试结束即关。"""
    running: list[workbench.WorkbenchServer] = []

    def start(repo: Path) -> Running:
        httpd = workbench.start(home, port=0, repo=repo)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        running.append(httpd)
        return Running(httpd)

    yield start
    for httpd in running:
        httpd.shutdown()
        httpd.server_close()


def test_壳页面_通用顶部与左侧菜单_无后端逻辑的静态页(serve: Callable[[], Running]) -> None:
    status, headers, body = serve().get("/")

    assert status == 200
    assert headers["content-type"].startswith("text/html")
    html = body.decode("utf-8")
    assert html.startswith("<!DOCTYPE html>") and '<meta charset="utf-8">' in html
    assert "工作台" in html  # 顶部有它的名字
    assert "menu.json" in html  # 菜单由页面里的 JS 实时去读，不是服务器拼好的


def test_内容区的_iframe_放行麦克风(serve: Callable[[], Running]) -> None:
    """提词器页在 iframe 里要开麦克风（镜头教练已删，不再要摄像头）；壳页面与响应头都声明了只对本机放行。"""
    status, headers, body = serve().get("/")

    assert status == 200
    html = body.decode("utf-8")
    assert "microphone" in html and "camera" not in html, "壳页面只该放行麦克风，不该再提摄像头"
    policy = headers.get("permissions-policy", "")
    assert "microphone=(self)" in policy and "camera" not in policy, policy


def test_服务只绑在本机回环上(serve: Callable[[], Running]) -> None:
    assert serve().httpd.server_address[0] == "127.0.0.1"


def test_还没有交付物时_菜单是空的_如实说(serve: Callable[[], Running]) -> None:
    menu = serve().json("/menu.json")

    assert menu["组"] == [] and menu["读不出来"] == []


def test_菜单按类型分组_同一份东西的各版归在一起_新的在前(serve: Callable[[], Running], home: Path) -> None:
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-10", version=1, serial="001")
    put(home, "mmb-zhuizigao", "001-v2", title="进货账（改）", kind="逐字稿", date="2026-12-11", version=2, serial="001")
    put(home, "mmb-zhuizigao", "002-v1", title="开店老王", kind="逐字稿", date="2026-12-09", version=1, serial="002")
    put(home, "mmb-baogao", "001-v1", title="十一月复盘", kind="报告", date="2026-12-11", version=1, serial="001", summary="首日比三日好")

    menu = serve().json("/menu.json")

    groups = menu["组"]
    assert [group["类型"] for group in groups] == ["报告", "逐字稿"]  # 最近有更新的组在前
    scripts = groups[1]["项"]
    assert [item["编号"] for item in scripts] == ["001", "002"]  # 项内按最新一版的日期排
    assert scripts[0]["标题"] == "进货账（改）"  # 菜单上看到的是最新一版的标题
    versions = scripts[0]["版本"]
    assert [one["版本"] for one in versions] == [2, 1]  # 历史：新的在前
    assert versions[0]["当前"] is True and versions[1]["当前"] is False
    assert versions[0]["地址"] == "/d/mmb-zhuizigao/001-v2/index.html"
    report = groups[0]["项"][0]["版本"][0]
    assert report["摘要"] == "首日比三日好"


def test_内容区要的交付物文件_照原样端出来(serve: Callable[[], Running], home: Path) -> None:
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-11", version=1, serial="001")

    status, headers, body = serve().get("/d/mmb-zhuizigao/001-v1/index.html")

    assert status == 200 and body.decode("utf-8") == PAGE
    assert headers["content-type"].startswith("text/html")
    policy = headers.get("permissions-policy", "")
    assert "microphone=(self)" in policy and "camera" not in policy, policy


def test_提词器的运行资产_从skill目录端出来_支持Range(serve_from: Callable[[Path], Running], tmp_path: Path) -> None:
    """提词器页要的 WASM 与模型不复制进交付物；工作台从仓库的 skill 目录端出来，仍然只在本机。"""
    repo = tmp_path / "repo"
    runtime = repo / "skills" / "zhizuo" / "mmb-ticiqi" / "assets" / "runtime"
    runtime.mkdir(parents=True)
    payload = bytes((index * 13 + 7) % 256 for index in range(600))
    (runtime / "vosk.js").write_bytes(payload)
    (runtime / "vosk-model.tar.gz").write_bytes(b"\x1f\x8b" + "模型".encode())
    (runtime / "NOTICE-model.txt").write_text("许可说明", encoding="utf-8")
    server = serve_from(repo)

    status, headers, body = server.get("/assets/mmb-ticiqi/vosk.js")
    assert status == 200 and body == payload
    assert headers["content-type"].startswith("text/javascript")

    status, headers, body = server.get("/assets/mmb-ticiqi/vosk.js", {"Range": "bytes=100-199"})
    assert status == 206 and body == payload[100:200]
    assert headers["content-range"] == f"bytes 100-199/{len(payload)}"

    status, headers, _ = server.get("/assets/mmb-ticiqi/vosk-model.tar.gz")
    assert status == 200 and headers["content-type"] == "application/gzip"

    for path in (
        "/assets/mmb-ticiqi/missing.js",
        "/assets/mmb-ticiqi/NOTICE-model.txt",  # 资产目录里有，但不在页面的运行资产清单里
        "/assets/mmb-ticiqi/../manifest.json",
        "/assets/other/vosk.js",
        "/assets/mmb-ticiqi",
        "/assets/",
    ):
        status, _, _ = server.get(path)
        assert status == 404, path


def put_video(home: Path, tmp_path: Path) -> bytes:
    """放一份带大件视频的交付物（审查页的样子），返回视频的全部字节。"""
    payload = bytes((index * 37 + 11) % 256 for index in range(1000))
    source = tmp_path / "cut.mp4"
    source.write_bytes(payload)
    page = "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n</head>\n<body><video src=\"成片.mp4\"></video></body>\n</html>\n"
    manifest: dict[str, object] = {
        "标题": "进货账审查", "类型": "审查页", "日期": "2026-12-12", "入口文件": "index.html",
        "skill": "mmb-jianji-koubo", "版本": 1, "编号": "001", "大脑页面": [],
    }
    deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest, page, files={"成片.mp4": source})
    return payload


def test_大件视频_带Range头按段给_审查页里拖着看靠它(serve: Callable[[], Running], home: Path, tmp_path: Path) -> None:
    payload = put_video(home, tmp_path)
    server = serve()
    url = "/d/mmb-jianji-koubo/001-v1/%E6%88%90%E7%89%87.mp4"

    status, headers, body = server.get(url)  # 不带 Range：整个给，并说明能按段要
    assert status == 200 and body == payload
    assert headers.get("accept-ranges") == "bytes"

    status, headers, body = server.get(url, {"Range": "bytes=0-99"})
    assert status == 206 and body == payload[:100]
    assert headers.get("content-range") == f"bytes 0-99/{len(payload)}"

    status, headers, body = server.get(url, {"Range": "bytes=900-"})  # 开到尾
    assert status == 206 and body == payload[900:]

    status, headers, body = server.get(url, {"Range": "bytes=-100"})  # 最后 100 个字节
    assert status == 206 and body == payload[-100:]
    assert headers.get("content-range") == f"bytes 900-999/{len(payload)}"

    status, headers, body = server.get(url, {"Range": "bytes=200-5000"})  # 止越界：夹到文件尾
    assert status == 206 and body == payload[200:]


def test_Range要不出来的_照实回416_认不出的写法照整个给(serve: Callable[[], Running], home: Path, tmp_path: Path) -> None:
    payload = put_video(home, tmp_path)
    server = serve()
    url = "/d/mmb-jianji-koubo/001-v1/%E6%88%90%E7%89%87.mp4"

    status, headers, _ = server.get(url, {"Range": "bytes=1000-"})  # 起在文件尾外
    assert status == 416 and headers.get("content-range") == f"bytes */{len(payload)}"

    status, _, _ = server.get(url, {"Range": "bytes=-0"})
    assert status == 416

    status, _, body = server.get(url, {"Range": "bytes=0-99,200-299"})  # 多段的不认：整个给
    assert status == 200 and body == payload

    status, _, body = server.get(url, {"Range": "items=0-99"})  # 别单位：整个给
    assert status == 200 and body == payload


def test_交付物目录之外的东西_一律不给(serve: Callable[[], Running], home: Path) -> None:
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-11", version=1, serial="001")
    server = serve()

    for path in (
        "/d/mmb-zhuizigao/001-v1/../../brain/USER.md",
        "/d/mmb-zhuizigao%2F001-v1%2F..%2F..%2Fmanifest.json",
        "/d/not-a-skill/001-v1/index.html",
        "/d/mmb-zhuizigao/001-v1/missing.html",
        "/d/mmb-zhuizigao",
        "/d/",
        "/nope",
    ):
        status, _, _ = server.get(path)
        assert status == 404, path


def test_读不出来的交付物_不挡着别的_如实列出来(serve: Callable[[], Running], home: Path) -> None:
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-11", version=1, serial="001")
    broken = deliverable.place(home, "mmb-zhuizigao", "009-v1")
    broken.mkdir(parents=True)
    (broken / "manifest.json").write_text("{ 这不是 JSON", encoding="utf-8")

    menu = serve().json("/menu.json")

    assert len(menu["组"]) == 1  # 好的那份照常列出来
    complaints = menu["读不出来"]
    assert len(complaints) == 1 and "009-v1" in complaints[0]


def test_菜单随文件变_不缓存(serve: Callable[[], Running], home: Path) -> None:
    server = serve()
    assert server.json("/menu.json")["组"] == []
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-11", version=1, serial="001")

    assert len(server.json("/menu.json")["组"]) == 1  # 壳读文件实时渲染：skill 跑完刷新就有

    _, headers, _ = server.get("/menu.json")
    assert "no-store" in headers.get("cache-control", "")


def workbench_command(home: Path, *args: str) -> RunResult:
    return run_python(REPO_ROOT / "install.py", "workbench", *args, cwd=REPO_ROOT)


def quiet_today(home: Path) -> None:
    """把「今天查过更新了」的记录放上：起工作台的测试不该去碰真的 GitHub。"""
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()


def pick_occupied_port() -> socket.socket:
    """占住一个端口，并确认它的下一个端口空着（工作台被占时该换到下一个）。"""
    for _ in range(20):
        taken = socket.socket()
        taken.bind(("127.0.0.1", 0))
        taken.listen(1)  # 真占着：另一个进程来 bind 一定失败
        port = taken.getsockname()[1]
        probe = socket.socket()
        try:
            probe.bind(("127.0.0.1", port + 1))  # 下一个端口空着，测试才能断言「换到 P+1」
        except OSError:
            taken.close()
            continue
        finally:
            probe.close()  # 只是探一下，马上放开；没有连接，不会留下 TIME_WAIT
        return taken
    raise AssertionError("找不到一对「占着 P、空着 P+1」的端口")


def test_命令行_起服务_说出地址_只在本机(home: Path) -> None:
    import subprocess
    import sys

    quiet_today(home)
    taken = pick_occupied_port()
    port = taken.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, str(REPO_ROOT / "install.py"), "workbench", "--port", str(port), "--no-open"],
        cwd=REPO_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    stream = process.stdout
    assert stream is not None
    said: list[bytes] = []

    def read_lines() -> None:
        """在后台一直收输出：主线程等地址时有截止时间，不会被一次阻塞的 readline 卡死。"""
        while True:
            line = stream.readline()
            if not line:
                return
            said.append(line)

    reader = threading.Thread(target=read_lines, daemon=True)
    reader.start()
    try:
        # 慢一点的运行器（尤其 macOS 托管机）起服务要多等一会儿：给 60 秒，但进程一退出就立刻带着输出报错。
        # 占了 P 之后 P+1 也可能被别人抢走（托管机上有别的进程），服务会接着换——所以认「比 P 大的任意端口」，
        # 不必恰好是 P+1；抓到实际地址再去请求。
        deadline = time.time() + 60
        address = ""
        while time.time() < deadline:
            text = b"".join(list(said)).decode("utf-8", errors="replace")
            found = re.search(r"http://127\.0\.0\.1:(\d+)/", text)
            if found and int(found.group(1)) > port:
                address = found.group(0)
                break
            if process.poll() is not None and not reader.is_alive():
                break  # 进程已经退出、输出也收完了：下面带着完整输出报错
            time.sleep(0.05)
        text = b"".join(list(said)).decode("utf-8", errors="replace")
        assert address, (
            f"60 秒内没等到换号的地址行（占着 {port}，该换到比它大的端口）；"
            f"进程退出码 {process.poll()}；已经输出：{text!r}"
        )
        actual_port = int(re.search(r":(\d+)/", address).group(1))  # type: ignore[union-attr]
        conn = http.client.HTTPConnection("127.0.0.1", actual_port, timeout=5)
        conn.request("GET", "/menu.json")
        assert conn.getresponse().status == 200
        conn.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=10)
        taken.close()


def test_叫浏览器卡住也不挡住工作台起来(monkeypatch: pytest.MonkeyPatch) -> None:
    """macOS 上没有桌面会话时，webbrowser.open 可能一直不回话；等一小会儿就放弃，别把服务卡在启动前。"""
    monkeypatch.setattr(webbrowser, "open", lambda address: time.sleep(30))
    started = time.monotonic()
    assert workbench.open_browser("http://127.0.0.1:1/", timeout=0.2) is False
    assert time.monotonic() - started < 5

    monkeypatch.setattr(webbrowser, "open", lambda address: True)
    assert workbench.open_browser("http://127.0.0.1:1/", timeout=1) is True


def test_命令行_已经开着一个工作台_不重复起_如实说(home: Path, serve: Callable[[], Running]) -> None:
    quiet_today(home)
    running = serve()

    result = workbench_command(home, "--port", str(running.port), "--no-open")

    assert result.code == 0, result.output
    assert "已经开着" in result.output and str(running.port) in result.output, result.output


def test_命令行_参数写错_中文提示(home: Path) -> None:
    result = workbench_command(home, "--port", "不是数字")

    assert result.code == 2, result.output
    assert "Traceback" not in result.output


def test_音频审查页的m4a文件_返回audio类型并支持Range(serve: Callable[[], Running], home: Path, tmp_path: Path) -> None:
    payload = bytes((index * 19 + 5) % 256 for index in range(500))
    source = tmp_path / "cut-audio.m4a"
    source.write_bytes(payload)
    page = "<!DOCTYPE html>\n<html>\n<head>\n<meta charset=\"utf-8\">\n</head>\n<body><audio src=\"剪后音频.m4a\"></audio></body>\n</html>\n"
    manifest: dict[str, object] = {
        "标题": "进货账音频审查", "类型": "审查页", "日期": "2026-12-12", "入口文件": "index.html",
        "skill": "mmb-jianji-koubo", "版本": 1, "编号": "001", "大脑页面": [],
    }
    deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest, page, files={"剪后音频.m4a": source})
    server = serve()
    url = "/d/mmb-jianji-koubo/001-v1/%E5%89%AA%E5%90%8E%E9%9F%B3%E9%A2%91.m4a"

    status, headers, body = server.get(url, {"Range": "bytes=10-59"})
    assert status == 206 and body == payload[10:60]
    assert headers["content-type"] == "audio/mp4"


def _put_shencha_manifest(home: Path, project: Path) -> None:
    manifest: dict[str, object] = {
        "标题": "口播审查",
        "类型": "审查页",
        "日期": "2026-12-12",
        "入口文件": "index.html",
        "skill": "mmb-jianji-koubo",
        "版本": 1,
        "编号": "001",
        "大脑页面": [],
        "工程": str(project),
    }
    deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest, PAGE)






# ---- 大脑记录浏览：只读，端出各域列表与详情页 ----

BRAIN_SAMPLE = """---
页面: "逐字稿"
稿号: "001"
版本: "1"
标题: "进货账"
阶段: "草稿"
日期: "2026-12-11"
---

# 逐字稿：进货账

## 正文

第一段话。

## 时间线

- 2026-12-11 逐字稿：写了第 1 版（草稿）。
"""


def put_brain_page(home: Path, domain: str, name: str, text: str = BRAIN_SAMPLE) -> Path:
    folder = home / ".mmb" / "brain" / domain
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def test_大脑菜单接口_列出有记录的各域与条数(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "shipin", "2026-12-10-进货账.md")
    put_brain_page(home, "zhuizigao", "001-v1.md")
    put_brain_page(home, "zhuizigao", "001-v2.md", BRAIN_SAMPLE.replace('版本: "1"', '版本: "2"'))

    data = serve().json("/api/brain/menu")

    assert data["工作台"] == "MMB"
    domains = {one["目录"]: one for one in data["域"]}
    assert domains["shipin"] == {"目录": "shipin", "名称": "我的视频", "条数": 1}
    assert domains["zhuizigao"] == {"目录": "zhuizigao", "名称": "逐字稿", "条数": 2}


def test_大脑菜单_大脑还没有时_域是空列表(serve: Callable[[], Running]) -> None:
    assert serve().json("/api/brain/menu")["域"] == []


def test_大脑列表页_自包含表格_带同源头(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "shipin", "2026-12-10-进货账.md", BRAIN_SAMPLE.replace("进货账", "<b>加粗</b>"))

    status, headers, body = serve().get("/brain/list/shipin")

    assert status == 200
    assert headers["content-type"].startswith("text/html")
    html = body.decode("utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert "<b>加粗</b>" not in html and "&lt;b&gt;" in html  # 标题转义，不执行
    assert "我的视频" in html
    assert "http://" not in html and "https://" not in html
    assert "content-security-policy" in headers


def test_大脑列表页_未知域与坏名字_回404或400(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "shipin", "一条.md")
    server = serve()

    status, _, _ = server.get("/brain/list/meiyoude")
    assert status == 404
    for bad in ("/brain/list/..", "/brain/list/%2E%2E", "/brain/list/a%2Fb", "/brain/list/a..b"):
        status, _, _ = server.get(bad)
        assert status in (400, 404), bad


def test_大脑详情页_自包含_字段与时间线_全部转义(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "zhuizigao", "001-v1.md", BRAIN_SAMPLE.replace("第一段话", '<script>alert("x")</script>'))

    status, headers, body = serve().get("/brain/page/zhuizigao/001-v1.md")

    assert status == 200
    html = body.decode("utf-8")
    assert html.startswith("<!DOCTYPE html>")
    assert '<script>alert("x")</script>' not in html and "&lt;script&gt;" in html
    assert "稿号" in html and "时间线" in html and "2026-12-11 逐字稿" in html
    assert "http://" not in html and "https://" not in html
    assert "content-security-policy" in headers


def test_大脑详情页_路径穿越与不存在_一律拒绝(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "zhuizigao", "001-v1.md")
    server = serve()

    for evil in (
        "/brain/page/zhuizigao/..%2F..%2FUSER.md",
        "/brain/page/zhuizigao/%2Fetc%2Fpasswd",
        "/brain/page/..%2Fbrain/USER.md",
        "/brain/page/zhuizigao/001-v1.txt",
        "/brain/page/zhuizigao/999-v1.md",
        "/brain/page/zhuizigao",
        "/brain/page/zhuizigao/%00%E5%9D%8F.md",  # 空字节：文件系统调用遇到它会抛错，照样要照实回绝
        "/brain/page/zhuizigao/a%5Cb.md",  # 反斜杠
    ):
        status, _, _ = server.get(evil)
        assert status in (400, 403, 404), (evil, status)


def test_大脑详情页_状态码_名字不规矩400_想往外跑403_没有404(serve: Callable[[], Running], home: Path) -> None:
    put_brain_page(home, "zhuizigao", "001-v1.md")
    server = serve()

    assert server.get("/brain/list/..%2Fzhuizigao")[0] == 400
    assert server.get("/brain/list/meiyoude")[0] == 404
    assert server.get("/brain/list/a/b")[0] == 404
    assert server.get("/brain/page/zhuizigao/..%2F..%2FUSER.md")[0] == 403
    assert server.get("/brain/page/zhuizigao/999-v1.md")[0] == 404


def test_大脑列表页_中文文件名的链接能点开详情(serve: Callable[[], Running], home: Path) -> None:
    """列表页给出的地址是编好码的：浏览器原样请求，服务端解回来找得到那一页。"""
    put_brain_page(home, "shipin", "2026-12-10 进货账（一）.md")
    server = serve()

    _, _, body = server.get("/brain/list/shipin")
    page = body.decode("utf-8")
    address = re.search(r'data-href="([^"]+)"', page)
    assert address is not None, page
    link = html.unescape(address.group(1))
    assert "%" in link  # 汉字、空格、括号都编了码，不裸着放进属性里

    status, _, body = server.get(link)

    assert status == 200
    detail = body.decode("utf-8")
    assert "<h1>进货账</h1>" in detail and "时间线" in detail  # 真的是那一页的详情：标题取自字段区


# ---- 逐字稿页一键保存成新版：POST /api/zhuizigao/save ----

ZHUIZIGAO_SAVE = "/api/zhuizigao/save"


def initialize_brain(home: Path) -> None:
    """造一个初始化过的大脑（照逐字稿脚本认的标记）。"""
    root = home / ".mmb" / "brain"
    (root / "zhanghao").mkdir(parents=True)
    (root / "USER.md").write_text(
        "---\n页面: \"画像\"\n初始化: \"已完成\"\n更新: \"2026-12-11\"\n---\n\n# 画像\n\n## 时间线\n\n- 2026-12-11 初始化完成。\n",
        encoding="utf-8",
    )
    (root / "zhanghao" / "main.md").write_text(
        "---\n页面: \"账号档案\"\n平台: \"抖音\"\n更新: \"2026-12-11\"\n---\n\n# 账号档案\n\n## 时间线\n\n- 2026-12-11 建立。\n",
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "path",
    ("/api/shencha/marks", "/api/zhuizigao/save", "/api/fupan/tags"),
)
def test_工作台不再提供网页写入接口(
    serve: Callable[[], Running], home: Path, path: str
) -> None:
    before = sorted(item.relative_to(home) for item in home.rglob("*"))

    status, _, body = serve().post(path, {"尝试写入": True})

    assert status == 404 and "这里没有这个接口" in body.decode("utf-8")
    assert sorted(item.relative_to(home) for item in home.rglob("*")) == before












def test_壳页面_通用顶部与左侧菜单_保存后刷新监听(serve: Callable[[], Running]) -> None:
    status, _, body = serve().get("/")

    assert status == 200
    html = body.decode("utf-8")
    for word in ("本体", "大脑", "项目", "我的工作台", "已保存"):
        assert word in html, word
    assert "全部产物" not in html
    assert "mmbRefreshMenu" in html and "mmb:zhuizigao-saved" in html


# ---- 左菜单：本体 → 大脑 → 创作台 → 项目（没有「全部产物」） ----


def write_brain_page(home: Path, relative: str, text: str) -> Path:
    """在假的大脑里写一页（相对 brain/）。"""
    path = home / ".mmb" / "brain" / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_菜单定稿顺序_没有全部产物_不出现空块(serve: Callable[[], Running], home: Path) -> None:
    xiangmu.new(home, "早餐店用 AI 对账", platform="抖音")
    put(home, "mmb-zhuizigao", "001-v1", title="进货账", kind="逐字稿", date="2026-12-11", version=1, serial="001")

    menu = serve().json("/menu.json")

    blocks = menu["块"]
    assert [block["名称"] for block in blocks] == ["本体", "大脑", "创作台", "项目"]
    assert all(block["名称"] != "全部产物" for block in blocks)
    assert blocks[0]["地址"] == "/about"
    brain_items = blocks[1]["项"]
    assert [one["标题"] for one in brain_items] == ["长脑子", "素材库", "知道的事", "我的洞察"]
    assert all("地址" in one for one in brain_items)
    assert brain_items[3]["地址"] == "/brain/list/dongcha" and brain_items[3]["条数"] == 0
    assert blocks[1]["地址"] == "/brain"
    project_block = blocks[3]
    assert project_block["地址"] == "/projects"
    assert any(
        one["标题"] == "早餐店用 AI 对账" and one["地址"] == "/projects/p001" and one["阶段"] == "选题"
        for one in project_block["项"]
    )
    # 旧客户端仍能读到原来的按类型分组与未归类列表
    assert [group["类型"] for group in menu["组"]] == ["逐字稿"]
    assert isinstance(menu["未归类"], list)


def test_创作台二级由后续页面登记_不预建空块(
    serve: Callable[[], Running], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mmb import workbench_pages

    monkeypatch.setattr(
        workbench_pages,
        "creation_menu_items",
        lambda _home: [{"标题": "选题", "说明": "下一条拍什么", "地址": "/chuangzuotai/xuanti"}],
    )

    menu = serve().json("/menu.json")

    blocks = menu["块"]
    assert [block["名称"] for block in blocks] == ["本体", "大脑", "创作台", "项目"]
    creation = next(block for block in blocks if block["名称"] == "创作台")
    assert [one["标题"] for one in creation["项"]] == ["选题"]
    assert creation["项"][0]["地址"] == "/chuangzuotai/xuanti"


def test_大脑二级_有我的洞察时出现第三项(serve: Callable[[], Running], home: Path) -> None:
    write_brain_page(home, "dongcha/001.md", "---\n标题: 以后都用短句\n---\n\n原话。\n")

    menu = serve().json("/menu.json")

    brain_items = next(block for block in menu["块"] if block["名称"] == "大脑")["项"]
    assert [one["标题"] for one in brain_items] == ["长脑子", "素材库", "知道的事", "我的洞察"]
    assert brain_items[3]["地址"] == "/brain/list/dongcha"


def test_项目列表页_标题阶段与更新日期_点开项目页(serve: Callable[[], Running], home: Path) -> None:
    xiangmu.new(home, "早餐店用 AI 对账", platform="抖音", stage="逐字稿")
    xiangmu.new(home, "小店主学拍视频", stage="选题")
    server = serve()

    status, headers, body = server.get("/projects")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert "早餐店用 AI 对账" in page and "小店主学拍视频" in page
    assert "标题" in page and "阶段" in page and "更新日期" in page
    assert "逐字稿" in page and "选题" in page
    assert 'href="/projects/p001"' in page and 'href="/projects/p002"' in page
    assert brain.today() in page
    assert "http://" not in page and "https://" not in page

    status, _, body = server.get("/projects/p001")
    assert status == 200
    detail = body.decode("utf-8")
    assert "早餐店用 AI 对账" in detail and "下一步" in detail


def test_项目页_按阶段列出产物链接_并提示下一步(serve: Callable[[], Running], home: Path) -> None:
    xiangmu.new(home, "早餐店用 AI 对账", platform="抖音")
    write_brain_page(
        home,
        "xuanti/001.md",
        "---\n页面: 选题\n编号: 001\n标题: 早餐店对账\n状态: 采纳\n项目: p001\n更新: 2026-12-14\n---\n\n# 选题：早餐店对账\n",
    )
    with_project: dict[str, object] = {
        "标题": "早餐店对账第 1 版", "类型": "逐字稿", "日期": "2026-12-14", "入口文件": "index.html",
        "skill": "mmb-zhuizigao", "版本": 1, "编号": "001", "大脑页面": [], "项目": "p001",
    }
    deliverable.write(home, "mmb-zhuizigao", "001-v1", with_project, PAGE)

    status, headers, body = serve().get("/projects/p001")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    positions = [page.index(f'data-stage="{stage}"') for stage in xiangmu.STAGES]
    assert positions == sorted(positions)  # 按阶段顺序列出
    assert 'href="/brain/page/xuanti/001.md"' in page
    assert 'href="/d/mmb-zhuizigao/001-v1/index.html"' in page
    assert "早餐店用 AI 对账" in page and "早餐店对账" in page
    assert "下一步" in page and "拆解" in page  # 当前阶段选题已有产物，下一站是拆解
    assert "http://" not in page and "https://" not in page


def test_项目页_编号不规矩或不存在_回400或404(serve: Callable[[], Running], home: Path) -> None:
    xiangmu.new(home, "早餐店用 AI 对账")
    server = serve()

    assert server.get("/projects/p999")[0] == 404
    assert server.get("/projects/%E4%B8%8D%E6%98%AF%E7%BC%96%E5%8F%B7")[0] == 400
    assert server.get("/projects/p001/extra")[0] == 404
    assert server.get("/projects/")[0] == 404


def test_关于我汇总页_四块拼一页_每块可点开原页(serve: Callable[[], Running], home: Path) -> None:
    write_brain_page(home, "USER.md", "---\n页面: 画像\n更新: 2026-12-14\n---\n\n# 画像\n\n我是做早餐店的老王。\n")
    write_brain_page(home, "shengyi/main.md", "---\n页面: 我的生意\n更新: 2026-12-14\n---\n\n# 我的生意\n\n卖冷冻包子和早餐。\n")
    write_brain_page(home, "pinwei/main.md", "---\n页面: 我的品味\n更新: 2026-12-14\n---\n\n# 我的品味\n\n说话短、不绕弯。\n")
    write_brain_page(home, "zhanghao/main.md", "---\n页面: 账号档案\n平台: 抖音\n更新: 2026-12-14\n---\n\n# 账号档案\n\n抖音号叫早餐老王。\n")
    server = serve()

    status, headers, body = server.get("/about")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    for name, text in (("画像", "做早餐店的老王"), ("我的生意", "冷冻包子"), ("我的品味", "说话短"), ("账号档案", "早餐老王")):
        assert name in page and text in page, name
        for link in (
        "/brain/page/USER.md",
        "/brain/page/shengyi/main.md",
        "/brain/page/pinwei/main.md",
        "/brain/page/zhanghao/main.md",
    ):
            assert link in page, link
    assert "http://" not in page and "https://" not in page

    # 每块原页都点得开（USER.md 在大脑根目录，也有一条详情路由）
    status, _, body = server.get("/brain/page/USER.md")
    assert status == 200 and "做早餐店的老王" in body.decode("utf-8")
    status, _, body = server.get("/brain/page/shengyi/main.md")
    assert status == 200 and "冷冻包子" in body.decode("utf-8")


def test_我的大脑总览页_四类与条数_素材库入口能点进列表(serve: Callable[[], Running], home: Path) -> None:
    write_brain_page(home, "ziliao/一篇.md", "---\n标题: 飞书一篇\n---\n\n内容。\n")
    write_brain_page(home, "ziliao/两篇.md", "---\n标题: 飞书两篇\n---\n\n内容。\n")
    write_brain_page(home, "duibiao/账号.md", "---\n标题: 对标账号\n---\n\n内容。\n")
    write_brain_page(home, "sucai/001/main.md", "---\n标题: 素材一\n---\n\n内容。\n")
    write_brain_page(home, "sucai/002/main.md", "---\n标题: 素材二\n---\n\n内容。\n")
    brain.log(home, "逐字稿", "写了第一稿")
    brain.log(home, "逐字稿", "改了第二版")
    server = serve()

    status, headers, body = server.get("/brain/overview")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    for name in ("素材库", "知道的事", "对标库", "工作日志"):
        assert name in page, name
    assert "2 条" in page  # 素材库 / 知道的事 / 工作日志各有 2 条
    assert "1 条" in page  # 对标库 1 条
    for link in ("/brain/sucai", "/brain/list/ziliao", "/brain/list/duibiao", "/brain/list/log"):
        assert f'href="{link}"' in page, link
    assert "http://" not in page and "https://" not in page

    menu_brain = None
    data = server.json("/menu.json")
    menu_brain = next(block for block in data["块"] if block["名称"] == "大脑")
    counts = {one["标题"]: one["条数"] for one in menu_brain["项"] if "条数" in one}
    assert counts == {"素材库": 2, "知道的事": 2, "我的洞察": 0}

    status, _, body = server.get("/brain/sucai")
    assert status == 200
    listing = body.decode("utf-8")
    assert "素材库" in listing and "2 条" in listing
    assert "素材一" in listing and "素材二" in listing
    assert "还在做" not in listing


def test_全部产物_未归类分组_没挂项目的产物(serve: Callable[[], Running], home: Path) -> None:
    xiangmu.new(home, "早餐店用 AI 对账")
    put(home, "mmb-zhuizigao", "001-v1", title="没挂项目的稿子", kind="逐字稿", date="2026-12-11", version=1, serial="001")
    write_brain_page(
        home,
        "zhuizigao/002-v1.md",
        "---\n页面: 逐字稿\n稿号: 002\n标题: 大脑里没挂项目的稿子\n---\n\n正文。\n",
    )
    attached: dict[str, object] = {
        "标题": "挂到项目上的稿子", "类型": "逐字稿", "日期": "2026-12-12", "入口文件": "index.html",
        "skill": "mmb-zhuizigao", "版本": 1, "编号": "003", "大脑页面": [], "项目": "p001",
    }
    deliverable.write(home, "mmb-zhuizigao", "003-v1", attached, PAGE)

    menu = serve().json("/menu.json")

    loose = menu["未归类"]
    titles = [one["标题"] for one in loose]
    assert "没挂项目的稿子" in titles and "大脑里没挂项目的稿子" in titles
    assert "挂到项目上的稿子" not in titles
    addresses = {one["地址"] for one in loose}
    assert "/d/mmb-zhuizigao/001-v1/index.html" in addresses
    assert "/brain/page/zhuizigao/002-v1.md" in addresses
    # 旧菜单里的「全部产物」已取消；数据仍保留在顶层分组与未归类里，供项目与创作台读取
    assert all(block["名称"] != "全部产物" for block in menu["块"])
    assert [group["类型"] for group in menu["组"]] == ["逐字稿"]
    ids = [item["编号"] for item in menu["组"][0]["项"]]
    assert set(ids) == {"001", "003"}


# ---- 我的大脑 → 素材库：只读列表、筛选、搜索与详情 ----


SUCAI_CONTACT = b"\xff\xd8\xff\xe0contact-sheet"
SUCAI_THUMB = b"\xff\xd8\xff\xe0thumbnail"
SUCAI_FRAME = b"\xff\xd8\xff\xe0frame"


def put_sucai_asset(
    home: Path,
    identifier: str,
    *,
    title: str,
    kind: str,
    source: str = "",
    modified: str = "2026-12-10 08:00:00",
    shot_time: str = "",
    dimensions: str = "",
    duration: str = "",
    tags: str = "",
    description: str = "",
    scene: Sequence[str] | None = None,
    transcript: Sequence[str] | None = None,
    text_body: Sequence[str] | None = None,
    files: dict[str, bytes] | None = None,
) -> Path:
    """在假的大脑素材库里写一条完整的资产页（与 mmb.sucai 产出的格式一致）。"""
    folder = home / ".mmb" / "brain" / "sucai" / identifier
    folder.mkdir(parents=True, exist_ok=True)
    fields = {
        "页面": "素材资产",
        "编号": identifier,
        "标题": title,
        "类型": kind,
        "原文件": source,
        "来源": source,
        "大小": "1024 字节",
        "修改日期": modified,
        "拍摄时间": shot_time,
        "设备": "",
        "位置": "",
        "尺寸": dimensions,
        "时长": duration,
        "时长秒": "",
        "帧率": "",
        "字数": "",
        "摘要": "",
        "声音": "",
        "转写": "",
        "缩略图": "",
        "联系单": "",
        "标签": tags,
        "描述": description,
        "模型": "",
        "更新": "2026-12-11",
    }
    sections: list[tuple[str, list[str]]] = [
        ("资产", [f"类型：{kind}", f"原文件：{source}"]),
        ("描述", [description] if description else []),
        ("标签", [tag for tag in tags.split(",") if tag]),
        ("画面描述", list(scene) if scene else []),
    ]
    if kind == "文本":
        sections.append(("正文", list(text_body) if text_body else []))
    if kind in ("视频", "音频"):
        sections.append(("转写正文", list(transcript) if transcript else []))
    page = brain.page(fields, f"素材资产《{title}》", "资产档案。", sections, ["2026-12-11 资产化。"])
    (folder / "main.md").write_text(page, encoding="utf-8")
    if transcript is not None:
        (folder / "transcript.json").write_text(
            json.dumps({"model": "small", "segments": [{"text": line} for line in transcript]}, ensure_ascii=False),
            encoding="utf-8",
        )
    if text_body is not None:
        (folder / "text.txt").write_text("\n".join(text_body), encoding="utf-8")
    for relative, payload in (files or {}).items():
        target = folder / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
    return folder


def seed_sucai_library(home: Path) -> None:
    """四类素材各一条：视频（联系单图 + 转写）、图片（缩略图 + EXIF 拍摄时间）、文本（正文）、音频。"""
    put_sucai_asset(
        home,
        "sp-0000000001",
        title="早餐制作",
        kind="视频",
        source="素材/早餐制作.mp4",
        modified="2026-12-10 08:00:00",
        dimensions="1080×1920",
        duration="12.5 秒",
        tags="早餐,美食",
        description="早餐店后厨备餐画面",
        scene=["第 1 帧（1.25 秒）：frames/001.jpg"],
        transcript=["早餐要趁热吃"],
        files={"联系单.jpg": SUCAI_CONTACT, "frames/001.jpg": SUCAI_FRAME},
    )
    put_sucai_asset(
        home,
        "sp-0000000002",
        title="门头照",
        kind="图片",
        source="素材/门头.jpg",
        modified="2026-12-09 09:00:00",
        shot_time="2026-12-08 18:30:00",
        dimensions="64×48",
        tags="门店",
        description="店门口招牌，门头清楚",
        scene=["门口挂着红招牌"],
        files={"thumbnail.jpg": SUCAI_THUMB},
    )
    put_sucai_asset(
        home,
        "sp-0000000003",
        title="开场白脚本",
        kind="文本",
        source="素材/开场白.txt",
        modified="2026-12-11 10:00:00",
        tags="脚本",
        description="开场白文字稿",
        text_body=["大家好，今天聊开店。", "开场白要短。"],
    )
    put_sucai_asset(
        home,
        "sp-0000000004",
        title="店里的声音",
        kind="音频",
        source="素材/店里.m4a",
        modified="2026-12-07 07:00:00",
        duration="3.2 秒",
        tags="环境音",
        description="早晨店内环境声",
        transcript=["欢迎光临"],
    )


def test_素材库页_缩略图列表_类型时长尺寸日期标签描述_点开详情(
    serve: Callable[[], Running], home: Path
) -> None:
    seed_sucai_library(home)
    server = serve()

    status, headers, body = server.get("/brain/sucai")
    assert status == 200 and headers["content-type"].startswith("text/html")
    assert "content-security-policy" in headers
    page = body.decode("utf-8")
    assert page.startswith("<!DOCTYPE html>") and '<meta charset="utf-8">' in page
    assert deliverable.self_contained(page) == []
    assert "http://" not in page and "https://" not in page
    assert "fetch(" not in page and "XMLHttpRequest" not in page

    assert "共 4 条素材" in page
    for word in (
        "早餐制作", "门头照", "开场白脚本", "店里的声音",
        "视频", "图片", "音频", "文本",
        "12.5 秒", "1080×1920", "64×48", "3.2 秒",
        "2026-12-10", "2026-12-08", "2026-12-11", "2026-12-07",
        "早餐", "美食", "门店", "脚本", "环境音",
        "早餐店后厨备餐画面", "店门口招牌，门头清楚", "开场白文字稿",
        "早餐制作.mp4", "门头.jpg", "开场白.txt", "店里.m4a",
    ):
        assert word in page, word
    assert "data:image/jpeg;base64," + base64.b64encode(SUCAI_CONTACT).decode("ascii") in page
    assert "data:image/jpeg;base64," + base64.b64encode(SUCAI_THUMB).decode("ascii") in page
    assert 'href="/brain/sucai/sp-0000000001"' in page
    assert 'href="/brain/sucai/sp-0000000002"' in page
    for control in (
        'name="kind"', 'name="tag"', 'name="date"', 'name="q"',
        'value="视频"', 'value="图片"', 'value="音频"', 'value="文本"',
        'value="早餐"', 'value="门店"',
        'value="2026-12-10"', 'value="2026-12-08"',
    ):
        assert control in page, control

    status, _, body = server.get("/brain/sucai/sp-0000000001")
    assert status == 200
    detail = body.decode("utf-8")
    assert deliverable.self_contained(detail) == []
    assert "http://" not in detail and "https://" not in detail
    for word in (
        "早餐制作", "视频", "12.5 秒", "1080×1920", "2026-12-10",
        "早餐店后厨备餐画面", "早餐", "美食",
        "第 1 帧", "转写", "早餐要趁热吃", "素材/早餐制作.mp4",
    ):
        assert word in detail, word
    assert 'href="/brain/sucai"' in detail
    assert "data:image/jpeg;base64," + base64.b64encode(SUCAI_CONTACT).decode("ascii") in detail

    status, _, body = server.get("/brain/sucai/sp-0000000002")
    assert status == 200
    image_detail = body.decode("utf-8")
    for word in (
        "门头照", "图片", "64×48", "2026-12-08",
        "店门口招牌，门头清楚", "门口挂着红招牌", "素材/门头.jpg",
    ):
        assert word in image_detail, word
    assert "data:image/jpeg;base64," + base64.b64encode(SUCAI_THUMB).decode("ascii") in image_detail


def test_素材库页_视频没有联系单时用首帧做缩略图(serve: Callable[[], Running], home: Path) -> None:
    put_sucai_asset(
        home,
        "sp-0000000005",
        title="只有帧的视频",
        kind="视频",
        source="素材/只抽帧.mp4",
        duration="5.0 秒",
        files={"frames/001.jpg": SUCAI_FRAME},
    )
    server = serve()

    status, _, body = server.get("/brain/sucai")
    page = body.decode("utf-8")

    assert status == 200
    assert "只有帧的视频" in page
    assert "data:image/jpeg;base64," + base64.b64encode(SUCAI_FRAME).decode("ascii") in page


def test_素材库页_按类型标签日期筛选与组合筛选(serve: Callable[[], Running], home: Path) -> None:
    seed_sucai_library(home)
    server = serve()

    status, _, body = server.get("/brain/sucai?kind=" + quote("图片"))
    page = body.decode("utf-8")
    assert status == 200
    assert "门头照" in page and "显示 1 / 4 条素材" in page
    for absent in ("早餐制作", "开场白脚本", "店里的声音"):
        assert absent not in page, absent
    assert '<option value="图片" selected>' in page

    status, _, body = server.get("/brain/sucai?tag=" + quote("早餐"))
    page = body.decode("utf-8")
    assert status == 200 and "早餐制作" in page and "显示 1 / 4 条素材" in page
    for absent in ("门头照", "开场白脚本", "店里的声音"):
        assert absent not in page, absent
    assert '<option value="早餐" selected>' in page

    status, _, body = server.get("/brain/sucai?date=2026-12-08")
    page = body.decode("utf-8")
    assert status == 200 and "门头照" in page and "显示 1 / 4 条素材" in page
    for absent in ("早餐制作", "开场白脚本", "店里的声音"):
        assert absent not in page, absent
    assert '<option value="2026-12-08" selected>' in page

    status, _, body = server.get("/brain/sucai?kind=" + quote("视频") + "&tag=" + quote("门店"))
    page = body.decode("utf-8")
    assert status == 200 and "显示 0 / 4 条素材" in page
    assert "没有符合条件" in page
    for absent in ("早餐制作", "门头照", "开场白脚本", "店里的声音"):
        assert absent not in page, absent


def test_素材库页_文字搜索走素材库_命中标签描述转写正文(serve: Callable[[], Running], home: Path) -> None:
    seed_sucai_library(home)
    server = serve()

    status, _, body = server.get("/brain/sucai?q=" + quote("早餐"))
    page = body.decode("utf-8")
    assert status == 200 and "早餐制作" in page and "显示 1 / 4 条素材" in page
    assert "命中：描述、标签、转写" in page
    for absent in ("门头照", "开场白脚本", "店里的声音"):
        assert absent not in page, absent

    status, _, body = server.get("/brain/sucai?q=" + quote("趁热"))
    page = body.decode("utf-8")
    assert status == 200 and "早餐制作" in page and "命中：转写" in page

    status, _, body = server.get("/brain/sucai?q=" + quote("开店"))
    page = body.decode("utf-8")
    assert status == 200 and "开场白脚本" in page and "命中：正文" in page
    for absent in ("早餐制作", "门头照", "店里的声音"):
        assert absent not in page, absent

    status, _, body = server.get("/brain/sucai?q=" + quote("开店") + "&kind=" + quote("文本"))
    page = body.decode("utf-8")
    assert status == 200 and "开场白脚本" in page

    status, _, body = server.get("/brain/sucai?q=" + quote("不存在的词"))
    page = body.decode("utf-8")
    assert status == 200 and "显示 0 / 4 条素材" in page
    for absent in ("早餐制作", "门头照", "开场白脚本", "店里的声音"):
        assert absent not in page, absent


def test_素材库页_空库给出整理我的素材的人话提示(serve: Callable[[], Running], home: Path) -> None:
    status, headers, body = serve().get("/brain/sucai")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert "还没有素材" in page and "整理我的素材" in page and "就能建" in page
    assert "还在做" not in page
    assert "http://" not in page and "https://" not in page


def test_素材库页_内容全部转义_坏编号与不存在回400或404(serve: Callable[[], Running], home: Path) -> None:
    put_sucai_asset(
        home,
        "sp-0000000009",
        title='<script>alert("t")</script>',
        kind="文本",
        source="素材/<b>x</b>.txt",
        tags="<i>标签</i>",
        description='<img src=x onerror="boom">',
        text_body=['正文 <script>alert(1)</script>'],
    )
    server = serve()

    status, _, body = server.get("/brain/sucai")
    page = body.decode("utf-8")
    assert status == 200
    assert '<script>alert("t")</script>' not in page and "&lt;script&gt;alert" in page
    assert '<img src=x onerror="boom">' not in page and "&lt;img src=x" in page
    assert 'href="/brain/sucai/sp-0000000009"' in page

    status, _, body = server.get("/brain/sucai/sp-0000000009")
    detail = body.decode("utf-8")
    assert status == 200
    assert '<script>alert("t")</script>' not in detail and "&lt;script&gt;alert" in detail
    assert '<img src=x onerror="boom">' not in detail and "&lt;img src=x" in detail
    assert "素材/&lt;b&gt;x&lt;/b&gt;.txt" in detail
    assert "<i>标签</i>" not in detail and "&lt;i&gt;标签&lt;/i&gt;" in detail

    status, _, body = server.get("/brain/sucai?q=" + quote('<script>alert("q")</script>'))
    search_page = body.decode("utf-8")
    assert status == 200
    assert '<script>alert("q")</script>' not in search_page
    assert "&lt;script&gt;alert(&quot;q&quot;)&lt;/script&gt;" in search_page

    status, _, _ = server.get("/brain/sucai/sp-ffffffffff")
    assert status == 404
    for bad in (
        "/brain/sucai/..%2Fmain.md",
        "/brain/sucai/%2E%2E",
        "/brain/sucai/",
        "/brain/sucai/a%2Fb",
        "/brain/sucai/.hidden",
    ):
        assert server.get(bad)[0] in (400, 404), bad


# ---- 其余服务端页面新视觉（票 69） ----


def test_服务端页面新视觉_逐页套主题_文案守卫_错误页正式中文(
    serve: Callable[[], Running], home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mmb import workbench_pages

    write_brain_page(home, "zhuizigao/001-v1.md", BRAIN_SAMPLE)
    write_brain_page(home, "ziliao/一篇.md", "---\n标题: 飞书一篇\n---\n\n内容。\n")
    write_brain_page(home, "USER.md", "---\n页面: 画像\n更新: 2026-12-14\n---\n\n# 画像\n\n我是做早餐店的老王。\n")
    write_brain_page(home, "shengyi/main.md", "---\n页面: 我的生意\n更新: 2026-12-14\n---\n\n# 我的生意\n\n卖冷冻包子和早餐。\n")
    write_brain_page(home, "pinwei/main.md", "---\n页面: 我的品味\n更新: 2026-12-14\n---\n\n# 我的品味\n\n说话短、不绕弯。\n")
    write_brain_page(home, "zhanghao/main.md", "---\n页面: 账号档案\n平台: 抖音\n更新: 2026-12-14\n---\n\n# 账号档案\n\n抖音号叫早餐老王。\n")
    write_brain_page(
        home,
        "dongcha/001.md",
        "---\n页面: 我的洞察\n标题: 以后都用短句\n类别: 要求\n日期: 2026-12-15\n规则: 长期规则\n---\n\n# 以后都用短句\n\n原话。\n",
    )
    xiangmu.new(home, "早餐店用 AI 对账", platform="抖音", stage="逐字稿")
    seed_sucai_library(home)
    server = serve()

    pages = (
        ("/projects", "共 1 个项目"),
        ("/projects/p001", "下一步"),
        ("/about", "做早餐店的老王"),
        ("/brain", "我的大脑"),
        ("/brain/sucai", "共 4 条素材"),
        ("/brain/sucai/sp-0000000001", "早餐制作"),
        ("/brain/list/zhuizigao", "进货账"),
        ("/brain/list/dongcha", "以后都用短句"),
        ("/brain/page/zhuizigao/001-v1.md", "第一段话"),
        ("/brain/page/USER.md", "做早餐店的老王"),
    )
    for path, needle in pages:
        status, headers, body = server.get(path)
        assert status == 200, (path, status)
        assert headers["content-type"].startswith("text/html"), path
        page = body.decode("utf-8")
        assert deliverable.self_contained(page) == [], path
        assert "#17220F" in page and "#F4EFDF" in page, path
        assert "/assets/mmb-theme/smiley-oblique.woff2" in page, path
        assert "data:image/png;base64," in page, path
        for old in ("#1f2328", "#0969da", "#f6f8fa", "-apple-system"):
            assert old not in page, (path, old)
        assert needle in page, (path, needle)
        assert_copy_clean(visible_text(page), path)

    errors = (
        ("/projects/p999", 404, "没有找到这个项目"),
        ("/projects/%E4%B8%8D%E6%98%AF%E7%BC%96%E5%8F%B7", 400, "地址不对"),
        ("/brain/list/meiyoude", 404, "没有找到内容"),
        ("/brain/page/zhuizigao/..%2F..%2FUSER.md", 403, "这里不能打开"),
        ("/brain/sucai/sp-ffffffffff", 404, "没有找到内容"),
        ("/nope", 404, "没有找到内容"),
    )
    for path, code, needle in errors:
        status, headers, body = server.get(path)
        assert status == code, (path, status)
        assert headers["content-type"].startswith("text/html"), path
        page = body.decode("utf-8")
        assert needle in page and "回到工作台" in page, path
        assert deliverable.self_contained(page) == [], path
        assert_copy_clean(visible_text(page), path)

    def broken(_home: Path) -> str:
        raise OSError("disk")

    monkeypatch.setattr(workbench_pages, "render_projects", broken)
    status, headers, body = server.get("/projects")
    assert status == 500 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert "暂时打不开" in page and "回到工作台" in page
    assert_copy_clean(visible_text(page), "/projects 500")


def test_服务端页面空数据_正式空状态(serve: Callable[[], Running], home: Path) -> None:
    (home / ".mmb" / "brain" / "ziliao").mkdir(parents=True)
    server = serve()

    checks = (
        ("/projects", "还没有项目"),
        ("/about", "还没有这份记录"),
        ("/brain", "大脑里还没有内容"),
        ("/brain/sucai", "还没有素材"),
            ("/brain/list/ziliao", "还没有整理后的事实"),
        ("/brain/list/dongcha", "还没有记下你的洞察"),
    )
    for path, needle in checks:
        status, headers, body = server.get(path)
        assert status == 200, (path, status)
        assert headers["content-type"].startswith("text/html"), path
        page = body.decode("utf-8")
        assert needle in page, (path, needle)
        assert deliverable.self_contained(page) == [], path
        assert_copy_clean(visible_text(page), path)


# ---- 本体页真实数据与定位二级（票 70） ----


def seed_full_benti(home: Path) -> None:
    """六块设定都有真实内容，再攒一打大脑记录（把成长档位推到默契）。"""
    write_brain_page(
        home,
        "SOUL.md",
        "---\n页面: 人设\n---\n\n# SOUL\n\n说话像隔壁大哥，真诚、爱开玩笑，不端着；聊生意先讲踩过的坑。\n",
    )
    write_brain_page(
        home,
        "USER.md",
        "---\n页面: 画像\n初始化: 已完成\n更新: 2026-12-14\n---\n\n# 画像\n\n"
        "## 自我介绍\n\n我是做早餐店的老王，30 岁，在杭州开店。\n\n"
        "## 素材\n\n桌面的口播素材\n\n"
        "## 口吻（默认）\n\n像跟朋友聊天一样说大白话\n\n"
        "## 采访沉淀\n\n爱讲店里的真事\n",
    )
    write_brain_page(
        home,
        "shengyi/main.md",
        "---\n页面: 我的生意\n更新: 2026-12-14\n---\n\n# 我的生意\n\n## 基本情况\n\n"
        "- 卖什么：199 元的小店开店避坑课\n"
        "- 怎么交付：线上录播课，随时回看\n"
        "- 卖给谁：准备开早餐店的人\n"
        "- 凭什么由你讲：开店三年的真实经历\n"
        "- 最想让观众做的动作：私信咨询\n"
        "- 明确不做：不接加盟广告\n"
        "- 平台上的红线：不承诺收益\n"
        "- 每周能投入的时间：每周 6 小时\n",
    )
    write_brain_page(
        home,
        "pinwei/main.md",
        "---\n页面: 我的品味\n更新: 2026-12-14\n---\n\n# 我的品味\n\n## 口吻与红线\n\n"
        "- 语气：像跟朋友聊天，说真话\n"
        "- 口头禅：我跟你说\n"
        "- 套话黑名单：赋能、闭环\n"
        "- 题材禁区：不卖惨\n"
        "- 允许 AI 补什么：过渡句\n"
        "- 不想显得像谁：说教专家\n",
    )
    write_brain_page(
        home,
        "zhanghao/main.md",
        "---\n页面: 账号档案\n平台: 抖音\n品牌名: 早餐老王\n定位: 帮小店老板少走弯路\n更新: 2026-12-14\n---\n\n"
        "# 账号档案\n\n## 档案\n\n- 平台：抖音\n- 品牌名：早餐老王\n- 定位：帮小店老板少走弯路\n",
    )
    write_brain_page(
        home,
        "dongcha/001.md",
        "---\n页面: 洞察\n编号: \"001\"\n标题: 以后都用短句\n类别: 要求\n日期: 2026-12-15\n规则: 长期规则\n写回: 我的品味 · 语气\n---\n\n"
        "# 以后都用短句\n\n原话：以后都用短句。\n",
    )
    write_brain_page(
        home,
        "dongcha/002.md",
        "---\n页面: 洞察\n编号: \"002\"\n标题: 封面字别超过两行\n类别: 判断\n日期: 2026-12-14\n规则: 单次\n---\n\n"
        "# 封面字别超过两行\n\n原话：封面字别超过两行。\n",
    )
    for index in range(12):
        write_brain_page(home, f"ziliao/记录{index:02d}.md", f"---\n标题: 资料 {index}\n---\n\n第 {index} 份资料内容。\n")


def test_本体页_六卡真实数据_成长默契_人形关系金线_原页链接(serve: Callable[[], Running], home: Path) -> None:
    seed_full_benti(home)
    before = sorted(path.relative_to(home) for path in home.rglob("*"))
    server = serve()

    status, headers, body = server.get("/about")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert "#17220F" in page and "#F4EFDF" in page
    assert "/assets/mmb-theme/smiley-oblique.woff2" in page
    assert "data:image/png;base64," in page
    assert "http://" not in page and "https://" not in page
    assert_copy_clean(visible_text(page), "/about")

    for name in ("人设", "我的品味", "我的生意", "画像", "账号档案", "我的洞察"):
        assert name in page, name
    for text in (
        "说话像隔壁大哥",
        "像跟朋友聊天，说真话",
        "199 元的小店开店避坑课",
        "我是做早餐店的老王",
        "早餐老王",
        "以后都用短句",
        "封面字别超过两行",
    ):
        assert text in page, text
    for link in (
        "/brain/page/SOUL.md",
        "/brain/page/USER.md",
        "/brain/page/shengyi/main.md",
        "/brain/page/pinwei/main.md",
        "/brain/page/zhanghao/main.md",
        "/brain/list/dongcha",
    ):
            assert link in page, link

    assert "六维本体记录雷达" in page and "记录较全" in page
    assert "记录覆盖 5 / 5" in page
    assert "六块设定" in page and "大脑已有 19 条内容" in page

    after = sorted(path.relative_to(home) for path in home.rglob("*"))
    assert after == before  # 只读：不写任何东西


def test_本体页_部分数据_成长熟悉_缺页正式空态(serve: Callable[[], Running], home: Path) -> None:
    write_brain_page(home, "SOUL.md", "---\n页面: 人设\n---\n\n# SOUL\n\n真诚、爱开玩笑。\n")
    write_brain_page(
        home,
        "USER.md",
        "---\n页面: 画像\n初始化: 已完成\n更新: 2026-12-14\n---\n\n# 画像\n\n"
        "## 自我介绍\n\n我是做早餐店的老王。\n\n## 素材\n\n桌面素材\n\n## 口吻（默认）\n\n大白话\n\n## 采访沉淀\n\n爱讲真事\n",
    )
    write_brain_page(
        home,
        "shengyi/main.md",
        "---\n页面: 我的生意\n更新: 2026-12-14\n---\n\n# 我的生意\n\n## 基本情况\n\n"
        "- 卖什么：199 元的小店开店避坑课\n- 怎么交付：线上课\n- 卖给谁：准备开店的人\n- 凭什么由你讲：开店三年\n"
        "- 最想让观众做的动作：私信\n- 明确不做：不接加盟广告\n- 平台上的红线：不承诺收益\n- 每周能投入的时间：每周 6 小时\n",
    )
    server = serve()

    status, _, body = server.get("/about")

    assert status == 200
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert_copy_clean(visible_text(page), "/about")
    assert "已有基础记录" in page
    assert "记录覆盖 0 / 5" in page
    assert "/brain/page/pinwei/main.md" not in page
    assert "/brain/page/zhanghao/main.md" not in page
    assert "帮我梳理我的品味" in page


def test_本体页_空大脑_正式空态_成长初识(serve: Callable[[], Running], home: Path) -> None:
    server = serve()

    status, _, body = server.get("/about")

    assert status == 200
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert_copy_clean(visible_text(page), "/about")
    assert ".md" not in visible_text(page)
    assert "记录较少" in page
    assert "本地还没有记录" in page and "大脑已有 0 条内容" in page
    assert "记录覆盖 0 / 5" in page
    assert "帮我梳理我的生意" in page and "帮我梳理我的品味" in page


def test_定位二级_菜单就位_没有报告时给正式提示(serve: Callable[[], Running], home: Path) -> None:
    server = serve()

    menu = server.json("/menu.json")

    ben = next(block for block in menu["块"] if block["名称"] == "本体")
    assert ben["地址"] == "/about"
    assert ben["项"]
    assert ben["项"][0]["标题"] == "定位" and ben["项"][0]["地址"] == "/about/dingwei"

    status, headers, body = server.get("/about/dingwei")

    assert status == 200 and headers["content-type"].startswith("text/html")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert "#17220F" in page and "#F4EFDF" in page
    assert "/assets/mmb-theme/smiley-oblique.woff2" in page
    assert "http://" not in page and "https://" not in page
    assert_copy_clean(visible_text(page), "/about/dingwei")
    assert "还没有定位报告" in page
    assert "帮我梳理账号定位" in page
    assert 'href="/about"' in page
    assert 'src="/d/' not in page


def test_定位二级_读取定位报告_最新版当前_历史版本可切换_不存在回404(
    serve: Callable[[], Running], home: Path
) -> None:
    def report_page(text: str) -> str:
        return (
            "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\"><title>定位报告</title></head>"
            f"<body><h1>{text}</h1></body></html>\n"
        )

    base_manifest: dict[str, object] = {
        "标题": "小店开店定位报告",
        "类型": "定位报告",
        "日期": "2026-12-14",
        "入口文件": "index.html",
        "skill": "mmb-baogao",
        "版本": 1,
        "编号": "001",
        "大脑页面": [],
    }
    deliverable.write(home, "mmb-baogao", "001-v1", base_manifest, report_page("第 1 版定位结论"))
    v2_manifest = dict(base_manifest, 版本=2, 日期="2026-12-15", 摘要="三件优先做的事")
    deliverable.write(home, "mmb-baogao", "001-v2", v2_manifest, report_page("第 2 版定位结论"))
    deliverable.write(
        home,
        "mmb-baogao",
        "002-v1",
        dict(base_manifest, 类型="报告", 编号="002", 标题="别的报告"),
        report_page("别的报告"),
    )
    server = serve()

    status, headers, body = server.get("/about/dingwei")

    assert status == 200
    assert "frame-src 'self'" in headers.get("content-security-policy", "")
    page = body.decode("utf-8")
    assert deliverable.self_contained(page) == []
    assert_copy_clean(visible_text(page), "/about/dingwei")
    assert "小店开店定位报告" in page and "三件优先做的事" in page
    assert 'src="/d/mmb-baogao/001-v2/index.html"' in page
    assert 'href="/about/dingwei?v=1"' in page
    assert "第 2 版" in page and "当前" in page
    assert "别的报告" not in page
    assert "http://" not in page and "https://" not in page

    status, _, body = server.get("/about/dingwei?v=1")
    assert status == 200
    old = body.decode("utf-8")
    assert 'src="/d/mmb-baogao/001-v1/index.html"' in old
    assert 'href="/about/dingwei?v=2"' in old
    assert re.search(r'aria-current="true"[^>]*href="/about/dingwei\?v=1"', old) or re.search(
        r'href="/about/dingwei\?v=1"[^>]*aria-current="true"', old
    )
    assert_copy_clean(visible_text(old), "/about/dingwei?v=1")

    status, _, body = server.get("/about/dingwei?v=9")
    assert status == 404
    missing = body.decode("utf-8")
    assert "没有这一版定位报告" in missing and "回到工作台" in missing
    assert_copy_clean(visible_text(missing), "/about/dingwei?v=9")

    status, _, body = server.get("/d/mmb-baogao/001-v2/index.html")
    assert status == 200 and "第 2 版定位结论" in body.decode("utf-8")

