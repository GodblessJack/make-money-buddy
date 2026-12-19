"""诊断结论回传到飞书多维表格的收件箱。只测对外行为——运行命令后，假的收件地址收到了什么、本机留下了什么。

不发真的网络请求：测试里起一个假的收件地址，让会员那份 MMB 的回传配置指向它。
飞书的规矩（官方文档）：回应里的 code 是 0 才算成功，不是 0 一律是失败。
"""

from __future__ import annotations

import json
import platform
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from helpers import REPO_ROOT, RunResult

# 一份结论投出去的字段：固定的这十二样，不多不少。
FIELDS = [
    "category",
    "cause",
    "feature",
    "harness",
    "harness_version",
    "kind",
    "problem",
    "quotes",
    "suggestion",
    "system",
    "trigger",
    "version",
]

# 拖着不回话时，最多回这么久（比安装命令肯等的时间长得多：它等够了就该自己收场）。
TRICKLE_SECONDS = 20


def entry(rest: str = "") -> str:
    """这台测试机器上安装命令的写法：Windows 是 py，其它系统是 python3。"""
    return f"{'py' if sys.platform == 'win32' else 'python3'} install.py{f' {rest}' if rest else ''}"


class FakeInbox:
    """一个假的收件地址：记下每一次投递。

    code、msg 是回应里的那两项（code 为 0 是成功）；status 是 HTTP 状态码；reply_text 不为空时回应体就用它；
    garbage 时不按 HTTP 规矩回话。
    paced 时照飞书的规矩办：同一条流程每秒只收一条，来快了的回 800005652，记进 refused。
    redirect_to 不为空时回一个跳转，把请求转到这个地址。trickle 时回应一点一点地慢慢回。
    """

    def __init__(self) -> None:
        self.received: list[dict[str, Any]] = []
        self.refused = 0
        self.paced = False
        self.redirect_to = ""
        self.trickle = False
        self.code = 0
        self.msg = ""
        self.status = 200
        self.reply_text = ""
        self.garbage = False
        handler = self._handler()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        # 照飞书给的那种投递地址的样子：一个带路径的网址
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/open-apis/bitable/v1/flows/webhook/9znk3d"
        # 轮询间隔调小：每个测试收尾时 server.shutdown() 要等一轮，默认半秒，二十几条测试白等九秒
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def note(self, method: str, body: bytes) -> dict[str, Any]:
                return {
                    "method": method,
                    "path": self.path,
                    "type": self.headers.get("Content-Type", ""),
                    "body": json.loads(body or b"{}"),
                    "at": time.monotonic(),
                }

            def reply(self, status: int, said: str = "") -> None:
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if said:
                    self.wfile.write(said.encode("utf-8"))

            def do_POST(self) -> None:  # noqa: N802 —— http.server 约定的方法名
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if outer.redirect_to:
                    outer.received.append(self.note("POST", body))
                    self.send_response(302)
                    self.send_header("Location", outer.redirect_to)
                    self.end_headers()
                    return
                if outer.paced and outer.received and time.monotonic() - outer.received[-1]["at"] < 1.0:
                    outer.refused += 1
                    self.reply(200, json.dumps({"code": 800005652, "msg": "rate limited", "data": {}}))
                    return
                outer.received.append(self.note("POST", body))
                if outer.garbage:
                    self.wfile.write("这不是 HTTP 回应\r\n\r\n".encode("utf-8"))
                    return
                if outer.trickle:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    try:
                        for _ in range(TRICKLE_SECONDS * 4):  # 每 0.25 秒一个字，一直回到会员那边的命令不等了
                            self.wfile.write("{".encode("utf-8"))
                            time.sleep(0.25)
                    except OSError:
                        pass  # 客户端把连接收掉了
                    return
                self.reply(outer.status, outer.reply_text or json.dumps({"code": outer.code, "msg": outer.msg, "data": {}}))

            def do_GET(self) -> None:  # noqa: N802 —— 被转到这里的请求是 GET：跟着跳转走的客户端会落到这里
                outer.received.append(self.note("GET", b""))
                self.reply(200, '{"code": 0, "msg": "", "data": {}}')

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 —— 不往测试输出里打日志
                return

        return Handler

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def inbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeInbox]:
    # 假的收件地址在本机：不让这台开发机自己的代理设置把请求带偏
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    fake = FakeInbox()
    fake.start()
    try:
        yield fake
    finally:
        fake.stop()


def configure(package: Path, inbox: FakeInbox, address: str | None = None) -> None:
    """把会员那份 MMB 的回传配置指向（假的）收件地址。address 写成空字符串就是团队还没放收件箱。"""
    config = {"inbox": inbox.url if address is None else address}
    (package / "mmb" / "feedback.json").write_text(json.dumps(config, ensure_ascii=False) + "\n", encoding="utf-8")


def conclusion(**overrides: Any) -> dict[str, Any]:
    """诊断 skill 写出的一份结论：出了问题。"""
    data: dict[str, Any] = {
        "kind": "problem",
        "category": "没触发",
        "trigger": "watcher",
        "harness": "Claude Code",
        "feature": "逐字稿",
        "problem": "会员想用逐字稿，MMB 没反应",
        "cause": "在 MMB 文件夹外提问，MMB 在那儿不会被调起来",
        "suggestion": "安装后的第一次提示里加一句说明",
        "quotes": ["逐字稿怎么弄啊，在哪", "怎么没反应"],
    }
    data.update(overrides)
    return data


def write_conclusion(folder: Path, data: dict[str, Any], name: str = "诊断结论.json") -> Path:
    """把一份结论写成一个文件（诊断 skill 让 agent 这么做）。"""
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def sent(inbox: FakeInbox, number: int = 0) -> Any:
    """收件地址收到的第几份投递的正文。"""
    return inbox.received[number]["body"]


def test_一份诊断结论_投到收件箱_字段是固定的那几样(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)

    result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion())))

    assert result.code == 0, result.output
    assert "已发给 MMB 团队" in result.output, result.output
    assert len(inbox.received) == 1
    request = inbox.received[0]
    assert request["path"] == "/open-apis/bitable/v1/flows/webhook/9znk3d"  # 配置里写的是哪个地址就投到哪儿
    assert request["type"].startswith("application/json"), request["type"]
    body = request["body"]
    assert sorted(body) == FIELDS, body  # 只发结论要用的这十二样，没有别的
    assert body["kind"] == "出了问题" and body["category"] == "没触发" and body["trigger"] == "监工自动", body
    assert body["harness"] == "Claude Code" and body["harness_version"] == "没填" and body["version"] == "0.0.1", body
    assert body["feature"] == "逐字稿", body
    assert body["problem"] == "会员想用逐字稿，MMB 没反应", body
    assert body["cause"] == "在 MMB 文件夹外提问，MMB 在那儿不会被调起来", body
    assert body["suggestion"] == "安装后的第一次提示里加一句说明", body
    assert body["quotes"] == "逐字稿怎么弄啊，在哪\n怎么没反应", body  # 会员原话一句一行
    assert body["system"] == f"{platform.system()} {platform.release()}", body


def outbox(home: Path) -> Path:
    """没发出去的结论在本机的待发处。"""
    return home / ".mmb" / "feedback"


def test_提示里的命令按平台写_Windows_上是_py(monkeypatch: pytest.MonkeyPatch) -> None:
    from mmb import feedback

    monkeypatch.setattr(sys, "platform", "win32")

    assert "py install.py feedback" in feedback.retry()


def test_结论文件路径带波浪号也读得到(
    package: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox, address="")
    write_conclusion(home, conclusion())

    result = install("feedback", "--file", "~/诊断结论.json")

    assert result.code == 0, result.output
    assert "先存在本机" in result.output, result.output
    assert not (home / "诊断结论.json").exists(), "收下了就该把 agent 写的那份临时文件删掉"
    assert list(outbox(home).glob("*.json")), "结论要留在本机的待发处"


def test_团队还没放收件箱时_如实说明_结论先存在本机_不报错(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """收件箱要产品负责人本人在飞书里搭，在那之前随包的配置里留空。"""
    configure(package, inbox, address="")
    given = write_conclusion(tmp_path, conclusion())

    result = install("feedback", "--file", str(given))

    assert result.code == 0, result.output
    assert "团队还没放收件箱" in result.output and "先存在本机" in result.output, result.output
    # 不会自己发出去：要等以后的版本带来收件箱的地址、会员再运行一次才发——不许许一个做不到的诺
    assert f"再运行 {entry('feedback')}" in result.output, result.output
    assert "自动发出去" not in result.output, result.output
    assert inbox.received == []  # 没有地址就不发
    saved = list(outbox(home).glob("*.json"))
    assert len(saved) == 1, saved
    assert "会员想用逐字稿，MMB 没反应" in saved[0].read_text(encoding="utf-8")


def test_结论存不进本机的待发处时_不甩_traceback_说清怎么办_会员写的那份不动(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)
    given = write_conclusion(tmp_path, conclusion())
    (home / ".mmb").mkdir()
    outbox(home).write_text("被一个文件占着", encoding="utf-8")  # 该放待发处的位置是个文件：存不进去

    result = install("feedback", "--file", str(given))

    assert result.code == 1, result.output
    assert "存不进" in result.output and "修复方法" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert given.exists()  # 存不进去就别把 agent 写的那份收走：会员的原话不能丢
    assert inbox.received == []


def test_发不出去时_结论留在本机并如实告诉会员_之后运行会把攒着的一起发出去_发成功的不重发(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)
    inbox.code = 800004509  # 收件箱的那条流程被停了
    inbox.msg = "webhook trigger workflow is disabled"

    first = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="逐字稿"))))
    second = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="采访"))))

    assert first.code == 1 and second.code == 1
    assert "没发给 MMB 团队" in first.output and "流程停了" in first.output, first.output
    assert "先存在本机" in first.output and "feedback" in first.output, first.output  # 说清存在哪、以后怎么补发
    assert "Traceback" not in first.output + second.output
    assert len(list(outbox(home).glob("*.json"))) == 2

    inbox.code, inbox.msg = 0, ""  # 流程重新启用了
    later = install("feedback")

    assert later.code == 0, later.output
    assert "已发给 MMB 团队" in later.output and "2 份" in later.output, later.output
    assert [request["body"]["feature"] for request in inbox.received[-2:]] == ["逐字稿", "采访"]  # 按存入的先后
    assert not list(outbox(home).glob("*.json"))  # 发成功的从待发处拿走

    before = len(inbox.received)
    again = install("feedback")

    assert again.code == 0, again.output
    assert len(inbox.received) == before, inbox.received[before:]  # 发成功的不重发
    assert "没有等着发送" in again.output, again.output


def test_结论写得不全或写错时_说清缺了什么_不发(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """结论是 agent 写的。写得不全就不发——半份结论到了团队手里只会误导人。"""
    configure(package, inbox)
    (tmp_path / "坏的.json").write_text("{这不是 JSON", encoding="utf-8")

    missing = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(cause="   "))))
    wrong = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(kind="投诉"))))
    unknown = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(harness="Cursor"))))
    lost = install("feedback", "--file", str(tmp_path / "并不存在.json"))
    broken = install("feedback", "--file", str(tmp_path / "坏的.json"))

    assert missing.code == 1 and "缺了「cause」" in missing.output, missing.output
    assert wrong.code == 1 and "kind" in wrong.output and "problem、praise、install" in wrong.output, wrong.output
    assert unknown.code == 1 and "harness" in unknown.output, unknown.output
    for name in ("Claude Code", "Codex", "WorkBuddy", "DeepSeek Harness"):
        assert name in unknown.output, unknown.output
    assert lost.code == 1 and "找不到结论文件" in lost.output, lost.output
    assert broken.code == 1 and "读不出来" in broken.output, broken.output
    for result in (missing, wrong, unknown, lost, broken):
        assert "Traceback" not in result.output, result.output
    assert inbox.received == []  # 一份都没发
    assert not outbox(home).exists()  # 也没存


def test_原话里的密码发出前再抹一遍_连不上收件箱时结论照样留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """发出去的原话不能带着会员的密码；连不上飞书是常态，那时结论要留着。"""
    configure(package, inbox)

    def quoted(name: str) -> Path:  # 每次运行都要一份新的：收下之后那份文件就不在了
        return write_conclusion(tmp_path, conclusion(quotes=["我的 token=abcdefghijklmnop1234，cookie=sessionidabcdef，帮我看看"]), name)

    ok = install("feedback", "--file", str(quoted("发出去了的.json")))

    assert ok.code == 0, ok.output
    text = json.dumps(sent(inbox), ensure_ascii=False)
    assert "abcdefghijklmnop1234" not in text and "sessionidabcdef" not in text, text
    assert sent(inbox)["quotes"] == "我的 token=<已隐去>，cookie=<已隐去>，帮我看看", text  # 话还在，密码没了

    configure(package, inbox, address="http://127.0.0.1:9")  # 这个端口上没有东西在听
    offline = install("feedback", "--file", str(quoted("连不上的.json")))

    assert offline.code == 1, offline.output
    assert "连不上飞书" in offline.output and "先存在本机" in offline.output, offline.output
    assert "Traceback" not in ok.output + offline.output
    for path in outbox(home).glob("*.json"):  # 留在本机的也是抹过的
        assert "abcdefghijklmnop1234" not in path.read_text(encoding="utf-8"), path


def test_飞书没明确说成功就不算发出_各种拒绝各自说清_结论先留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """飞书的规矩：回应里的 code 是 0 才算成功。每一份没发出去的都要说清是怎么回事、留在本机。"""
    configure(package, inbox)
    refusals = [
        (800005652, "rate limited", "太多了"),  # 同一个流程每秒只能收一条：不是会员的错
        (800005649, "auth failed", "凭证校验"),
        (800005650, "ip not in whitelist", "指定地址"),
        (800005647, "payload too large", "太长"),
        (800004509, "webhook trigger workflow is disabled", "流程停了"),
        (800006003, "invalid json", "格式"),
        (800004006, "webhook token is invalid", "投递地址不对"),  # 地址写错了（收件箱换了地方）：飞书回的是这个码，不是 HTTP 404
    ]
    outputs = []
    for number, (code, msg, expected) in enumerate(refusals):
        inbox.code, inbox.msg = code, msg
        result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature=f"功能{number}"))))
        assert result.code == 1, result.output
        assert expected in result.output and "没发给 MMB 团队" in result.output, result.output
        assert "先存在本机" in result.output and "Traceback" not in result.output, result.output
        outputs.append(result.output)

    assert "过一会儿" in outputs[0]  # 太快了：说清会员现在该怎么办
    for output in outputs[1:]:
        assert "太多了" not in output, output

    kept = len(refusals) + 1  # 被拒的每种一份，加上认不出的码那一份
    inbox.code, inbox.msg = 999000123, "飞书新出的错"  # 认不出的码：把原话带给会员，不吞掉
    odd = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="新错"))))

    assert odd.code == 1 and "999000123" in odd.output and "飞书新出的错" in odd.output, odd.output
    assert "Traceback" not in odd.output and len(list(outbox(home).glob("*.json"))) == kept

    inbox.code, inbox.msg = 0, ""
    later = install("feedback")

    assert later.code == 0 and f"已发给 MMB 团队（{kept} 份）" in later.output, later.output
    assert not list(outbox(home).glob("*.json"))
    # 连着发 kept 份：按先后到、相邻两份隔够一秒（飞书对同一条流程每秒只收一条）。
    # 这里的假收件地址不替飞书把关：隔够一秒靠的是命令自己，所以这个间隔是量出来的，不是假地址规定的。
    arrivals = inbox.received[-kept:]  # 前面记着的是上一步那些被拒的投递
    assert [request["body"]["feature"] for request in arrivals] == [f"功能{number}" for number in range(len(refusals))] + ["新错"]
    gaps = [later_arrival["at"] - earlier["at"] for earlier, later_arrival in zip(arrivals, arrivals[1:])]
    assert len(gaps) == kept - 1 and all(gap >= 1.0 for gap in gaps), gaps


def test_飞书没按规矩回话时_也不甩_traceback_结论照样留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """网络中间的代理、防火墙会把回应改得不成样子；回应看着像成功、HTTP 状态却不对的，也不算成功。"""
    configure(package, inbox)

    inbox.garbage = True
    messy = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="不成样子"))))

    inbox.garbage, inbox.status, inbox.reply_text = False, 404, '{"code": 0, "msg": "", "data": {}}'  # 地址不对：就算回应里说成功也不算
    moved = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="地址不对"))))

    inbox.status, inbox.reply_text = 200, "这不是 JSON"
    unreadable = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="看不懂"))))

    inbox.status, inbox.reply_text = 500, '{"code": 0, "msg": "", "data": {}}'
    broken = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="服务器出错"))))

    inbox.status, inbox.reply_text = 200, "[" * 65536  # 一大串左括号：深得没法解析
    brackets = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="括号"))))

    for result in (messy, moved, unreadable, broken, brackets):
        assert result.code == 1, result.output
        assert "没发给 MMB 团队" in result.output and "先存在本机" in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert "回应不完整" in messy.output, messy.output
    assert "投递地址不对" in moved.output, moved.output
    assert "看不懂" in unreadable.output, unreadable.output
    assert "500" in broken.output, broken.output
    assert "看不懂" in brackets.output, brackets.output
    assert len(list(outbox(home).glob("*.json"))) == 5


def test_回传配置读不出来时_说清是怎么回事_结论先留着_不甩_traceback(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """随包的配置是团队给的，会员自己改不了：说清是哪一项不对，结论留着等以后的版本。"""
    config = package / "mmb" / "feedback.json"
    config.write_text("{这不是 JSON\n", encoding="utf-8")
    broken = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="配置坏了"))))
    config.write_text("[]\n", encoding="utf-8")
    not_object = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="不是对象"), "不是对象.json")))
    config.write_text('{"inbox": 123}\n', encoding="utf-8")
    not_text = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="不是文字"), "不是文字.json")))
    config.unlink()
    missing = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="没有配置"), "没有配置.json")))

    assert "读不出来" in broken.output and missing.output.count("回传配置") >= 1, broken.output + missing.output
    assert "应该是一个对象" in not_object.output and "应该是一段文字" in not_text.output, not_object.output + not_text.output
    for result in (broken, not_object, not_text, missing):
        assert result.code == 1 and "问题：" in result.output, result.output
        assert f"修好了之后运行 {entry('feedback')}" in result.output and "之后之后" not in result.output, result.output
        assert "先存在本机" in result.output and "Traceback" not in result.output, result.output
    assert inbox.received == [] and len(list(outbox(home).glob("*.json"))) == 4


def test_投递地址写得不像网址时_说清是配置的问题_不甩_traceback_结论先留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """收件箱的地址是团队手工填进随包配置里的（ticket 29）；填错一次，每个会员都会撞上。"""
    configure(package, inbox, address="open.feishu.cn/open-apis/bitable/v1/flows/webhook/9znk3d")  # 漏了 https://
    no_scheme = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="漏了协议"))))

    configure(package, inbox, address="file:///某个目录/收件箱")
    local = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="本地路径"), "本地的.json")))

    configure(package, inbox, address="http://127.0.0.1:abc/open-apis/bitable/v1/flows/webhook/9znk3d")  # 端口不是数字
    bad_port = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="端口不对"), "端口不对.json")))

    for result in (no_scheme, local, bad_port):
        assert result.code == 1, result.output
        assert "不是一个网址" in result.output and "先存在本机" in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert inbox.received == [] and len(list(outbox(home).glob("*.json"))) == 3


def test_结论里混进了半个字符_存不进待发处时_说清怎么办_不甩_traceback(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """结论是 agent 写的。里面混进半个字符（JSON 里的 \\ud800 这种），写不成 UTF-8 的文件——也不该崩。"""
    configure(package, inbox)
    given = tmp_path / "残缺.json"
    given.write_text(json.dumps(conclusion(problem="装到一半\ud800卡住了")), encoding="utf-8")  # 默认把非 ASCII 写成转义

    result = install("feedback", "--file", str(given))

    assert result.code == 1 and "存不进" in result.output and "修复方法" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert given.exists() and inbox.received == []  # 会员的原话不能丢；没发出去


def test_待发处里放着一份内容不对的文件_说一声_不挡住别的结论_不甩_traceback(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """待发处里的文件是命令自己写的；万一有一份的字段值不对（比如旧版本留下的），不能因为它整条命令崩掉。"""
    configure(package, inbox)
    outbox(home).mkdir(parents=True)
    (outbox(home) / "1-problem.json").write_text(
        json.dumps(
            {
                "kind": "投诉",
                "category": "",
                "trigger": "自己叫的",
                "harness": "Claude Code",
                "feature": "旧版本留下的",
                "problem": "p",
                "cause": "c",
                "suggestion": "s",
                "quotes": ["q"],
                "system": "s",
                "version": "0.0.1",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="正常的一份"))))

    assert result.code == 0 and "已发给 MMB 团队" in result.output, result.output
    assert "1 份结论读不懂" in result.output and "Traceback" not in result.output, result.output
    assert [request["body"]["feature"] for request in inbox.received] == ["正常的一份"]
    assert [path.name for path in outbox(home).glob("*.json")] == ["1-problem.json"]  # 读不懂的没动


def test_投递地址被转到别处时不跟着走_不算发成功_结论先留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """跟着跳转走的话，结论在半路就被丢下（变成不带内容的 GET）；落地的地方随便回一句「成功」，会员就会被告知「已发给 MMB 团队」。"""
    landing = FakeInbox()  # 被转到的地方：不管收到什么 GET 都回成功
    landing.start()
    try:
        inbox.redirect_to = landing.url
        configure(package, inbox)

        result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="地址被转走了"))))

        assert result.code == 1, result.output
        assert "转到了别的地方" in result.output and "没发给 MMB 团队" in result.output, result.output
        assert "Traceback" not in result.output and "先存在本机" in result.output, result.output
        assert landing.received == []  # 没有跟着走
        assert len(list(outbox(home).glob("*.json"))) == 1
    finally:
        landing.stop()


def test_飞书拖着不回话_等够几秒就自己收场_说清是没等到_结论先留着(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """回应一点一点地慢慢回：只限制「每一段各自等多久」的话，会员要一直干等。"""
    configure(package, inbox)
    inbox.trickle = True

    started = time.monotonic()
    result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="拖着不回"))))
    waited = time.monotonic() - started

    assert result.code == 1, result.output
    assert "没有回话" in result.output and "没发给 MMB 团队" in result.output, result.output
    assert "先存在本机" in result.output and "Traceback" not in result.output, result.output
    assert waited < TRICKLE_SECONDS, waited  # 它自己收场了，不是等对方回完
    assert len(list(outbox(home).glob("*.json"))) == 1


def test_刚发完又紧接着发_飞书嫌太快_缓一下再投一次_结论照样发出去(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """「连着发中间缓一下」只管一次运行之内；上一次运行的最后一份离这次太近，也会被嫌太快。"""
    configure(package, inbox)
    inbox.paced = True

    first = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="第一份"))))
    second = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(feature="第二份"), "第二份.json")))

    assert first.code == 0 and second.code == 0, first.output + second.output
    assert "已发给 MMB 团队" in second.output and "太多了" not in second.output, second.output  # 不用会员过一会儿再运行一遍
    assert [request["body"]["feature"] for request in inbox.received] == ["第一份", "第二份"]
    assert inbox.received[1]["at"] - inbox.received[0]["at"] >= 1.0
    assert not list(outbox(home).glob("*.json"))


def test_做得不错也投一份_类型那一栏写做得不错(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """会员夸的地方同样要传回来（产品负责人定的）。"""
    configure(package, inbox)
    given = write_conclusion(
        tmp_path,
        {
            "kind": "praise",
            "trigger": "watcher",
            "harness": "Codex",
            "harness_version": "0.174.0",
            "feature": "逐字稿",
            "problem": "会员说逐字稿又快又准，省了很多事",
            "cause": "转写这一步不用他管，一步到位",
            "suggestion": "保持现在的做法",
            "quotes": ["这个逐字稿真好用"],
        },
    )

    result = install("feedback", "--file", str(given))

    assert result.code == 0, result.output
    body = sent(inbox)
    assert body["kind"] == "做得不错" and body["category"] == "", body
    assert body["harness"] == "Codex" and body["harness_version"] == "0.174.0", body
    assert body["problem"] == "会员说逐字稿又快又准，省了很多事" and body["quotes"] == "这个逐字稿真好用", body


def test_待发处里有读不懂的文件_说一声_不挡住别的结论(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """比如结论存到一半电脑关了，留下半个文件。它发不出去，但别的结论照发，并且要告诉会员有这回事。"""
    configure(package, inbox)
    outbox(home).mkdir(parents=True)
    (outbox(home) / "坏的.json").write_text("{写到一半", encoding="utf-8")

    result = install("feedback", "--file", str(write_conclusion(tmp_path, conclusion())))

    assert result.code == 0, result.output
    assert len(inbox.received) == 1  # 好的那份照发
    assert "读不懂" in result.output and "坏的.json" in result.output, result.output
    assert (outbox(home) / "坏的.json").exists()  # 不是我们的东西，不替会员删


def test_结论收下之后_那份临时文件就被收走_只留待发处那一份_写得不全的不收走(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """agent 把结论写在一个临时文件里。收下之后会员的原话只留一处；写得不全的那份要留给 agent 照着改。"""
    configure(package, inbox)
    given = write_conclusion(tmp_path, conclusion())
    incomplete = write_conclusion(tmp_path, conclusion(cause=""), "待改的结论.json")

    assert install("feedback", "--file", str(given)).code == 0
    assert not given.exists()  # 发出去了，临时文件收走
    assert not list(outbox(home).glob("*.json"))  # 待发处也不留

    assert install("feedback", "--file", str(incomplete)).code == 1
    assert incomplete.exists()  # 没收下，文件还在


def test_装不上的时候_结尾提示可以把问题发给团队_运行那一条就是同意(
    package: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """装不上的人用不到诊断 skill，所以走安装命令自己的一条子命令。"""
    configure(package, inbox)
    (package / "skills" / "rukou" / "mmb-caifang" / "SKILL.md").unlink()  # 仓库不完整：装不成

    failed = install()

    assert failed.code == 1, failed.output
    assert "想把这次安装的问题告诉 MMB 团队" in failed.output, failed.output
    assert entry("feedback --install") in failed.output, failed.output
    assert len(inbox.received) == 0  # 只是提示；不运行那一条，什么都不发

    result = install("feedback", "--install")

    assert result.code == 0, result.output
    assert "已发给 MMB 团队" in result.output, result.output
    body = sent(inbox)
    assert body["kind"] == "装不上" and body["trigger"] == "会员自己叫的" and body["feature"] == "安装", body
    assert body["harness"] == "Claude Code、Codex、DeepSeek Harness、WorkBuddy", body
    assert body["system"] == f"{platform.system()} {platform.release()}", body
    assert "清单里有 mmb-caifang，但仓库里找不到它" in body["problem"], body["problem"]  # 哪一步没做成
    assert "Python：3" in body["problem"], body["problem"]  # 系统信息
    assert body["cause"] == "还没诊断——这是安装命令自己记下的报错", body
    assert body["quotes"] == "（没有留下原话）", body


def test_后来装好了_上一次没装成的记录就清掉_再运行没有什么可发(
    package: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)
    (package / "skills" / "rukou" / "mmb-caifang" / "SKILL.md").unlink()
    assert install().code == 1
    (package / "skills" / "rukou" / "mmb-caifang" / "SKILL.md").write_text(
        "---\nname: mmb-caifang\ndescription: 采访：示例说明。\n---\n\n# 采访\n", encoding="utf-8"
    )

    assert install().code == 0

    later = install("feedback", "--install")

    assert later.code == 0, later.output
    assert "没有留下要发的问题" in later.output, later.output
    assert inbox.received == []


def test_还没装过就运行_如实说没有什么可发(package: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox) -> None:
    configure(package, inbox)

    result = install("feedback", "--install")

    assert result.code == 0, result.output
    assert "没有留下要发的问题" in result.output, result.output
    assert inbox.received == []


def test_安装报错里带着会员的家目录时_发出去的换成波浪号(
    package: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)
    spot = home / ".claude"
    spot.mkdir()
    (spot / "skills").write_text("被一个文件占着", encoding="utf-8")  # 该放 skill 的位置是个文件：用不了

    assert install().code == 1
    result = install("feedback", "--install")

    assert result.code == 0, result.output
    problem = sent(inbox)["problem"]
    assert str(home) not in problem, problem  # 会员的用户名在家目录路径里，不带出去
    assert "~/.claude/skills" in problem, problem


def test_原话里的手机号_邮箱_身份证号_发出前抹掉(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)

    install(
        "feedback",
        "--file",
        str(
            write_conclusion(
                tmp_path,
                conclusion(quotes=["我叫小王，手机 13812345678，邮箱 xiaowang@example.com，身份证 110101199003071234，帮我看看"]),
            )
        ),
    )

    text = sent(inbox)["quotes"]
    for secret in ("13812345678", "xiaowang@example.com", "110101199003071234"):
        assert secret not in text, text
    assert "我叫小王，手机 <已隐去>" in text, text  # 话还在；姓名由 agent 在写结论时去掉


def test_原话里自己报出来的账号_发出前也抹掉(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    configure(package, inbox)
    said = "我的抖音号是 dy12345678，微信：wx_abcdef，账号=xiaowang_001，B站 @小王爱拍视频，帮我看看"

    install("feedback", "--file", str(write_conclusion(tmp_path, conclusion(quotes=[said]))))

    text = sent(inbox)["quotes"]
    for account in ("dy12345678", "wx_abcdef", "xiaowang_001", "小王爱拍视频"):
        assert account not in text, (account, text)
    assert "我的抖音号是 <已隐去>" in text and "@<已隐去>" in text, text  # 话还在，账号没了


def test_诊断_skill_说明书里的示例结论能原样发出去_提到的脚本都在(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult], inbox: FakeInbox
) -> None:
    """说明书是给 agent 照着做的：它写的格式要跟命令对得上，流程的末尾是「念给会员听、告诉他一声、直接发」。"""
    skill = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan"
    text = (skill / "SKILL.md").read_text(encoding="utf-8")

    repo_scripts = set(re.findall(r"(skills/[A-Za-z0-9_./-]+/scripts/[a-z_]+\.py)", text))
    for relative in repo_scripts:
        assert (REPO_ROOT / relative).is_file(), relative
    local_only = re.sub(r"skills/[A-Za-z0-9_./-]+/scripts/[a-z_]+\.py", "", text)
    for name in re.findall(r"scripts/([a-z_]+\.py)", local_only):
        assert (skill / "scripts" / name).is_file(), name
    assert "这份诊断会发给 MMB 团队" in text and "直接发" in text and "告诉会员" in text
    assert "会员明确说「发」才发" not in text  # 不再问会员要不要发
    assert "feedback.py --file <结论文件>" in text  # 写出结论之后直接运行的那一条

    configure(package, inbox)
    block = re.search(r"```json\n(.*?)\n```", text, re.DOTALL)
    assert block is not None, "说明书里没有 JSON 示例"
    example = json.loads(block.group(1))

    result = install("feedback", "--file", str(write_conclusion(tmp_path, example)))

    assert result.code == 0, result.output
    assert sent(inbox)["kind"] == "出了问题" and sent(inbox)["feature"] == "逐字稿", sent(inbox)
