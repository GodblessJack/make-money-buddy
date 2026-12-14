"""诊断结论回传：把一份结论投进团队的收件箱——一张飞书多维表格。

交出去的只有结论——问题、原因、建议、会员提问的原话，加上当时的环境；它先经会员看过、点过同意才到这里。
会员的电脑上没有钥匙，只有一个投递地址（ADR-0009）。发不出去就存在本机，下次再发。
"""

from __future__ import annotations

import json
import platform
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, fields
from email.message import Message
from pathlib import Path
from typing import IO, Any

from . import harnesses as harness_table
from .links import reason, show
from .manifest import read_version
from .redact import redact, scrub
from .usage import entry_command

# 配置随包分发：收件箱的投递地址（多维表格自动化流程的 webhook 地址）。地址可以公开，不是钥匙。
CONFIG_FILE = Path("mmb") / "feedback.json"

# 没发出去的结论先存在会员家目录下的这里。
OUTBOX = Path(".mmb") / "feedback"

# 等飞书回话，总共最多等这么久（不是每读一段各等这么久）；回应体最多读这么多字节。
WAIT_SECONDS = 6
REPLY_LIMIT = 65536

KINDS = {"problem": "出了问题", "praise": "做得不错", "install": "装不上"}
TRIGGERS = {"member": "会员自己叫的", "watcher": "监工自动", "failure": "MMB 出错时自动"}
HARNESS_NAMES = tuple(harness.name for harness in harness_table.HARNESSES)

# 每一段最多带这么多个字——结论是给人看的几句话，不是整段对话。
TEXT_LIMIT = 1000
INSTALL_PROBLEM_LIMIT = 4000  # 装不上时是安装命令自己记的报错，一条条列出来，可以长一些
QUOTE_LIMIT = 300
QUOTES_MAX = 5

# 装不上是安装命令自己记下的报错，没人诊断过：原因和建议没写时用这两句。
INSTALL_CAUSE = "还没诊断——这是安装命令自己记下的报错"
INSTALL_SUGGESTION = "等团队看完给出修复办法"

# 安装命令每次装完，没做成的那些就记在家目录下的这里；会员运行 `feedback --install` 就是同意把它发给团队。
LAST_INSTALL_FILE = Path(".mmb") / "last-install.json"


class FeedbackError(Exception):
    """结论或配置有问题，发不出去。消息是给会员和 agent 看的中文，写明该怎么改。"""


def looks_like_address(text: str) -> bool:
    """收件箱的投递地址该有的样子：http:// 或 https:// 开头、端口写得对的一个网址。"""
    try:
        parts = urllib.parse.urlsplit(text)
        parts.port  # 端口不是数字时，读一下就报错
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def read_config(repo: Path) -> str:
    """读随包的回传配置：收件箱的投递地址。地址可以还没放（空字符串）；放了就得像个网址，别的读不懂就算错。"""
    shown = CONFIG_FILE.as_posix()
    try:
        data = json.loads((repo / CONFIG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise FeedbackError(f"回传配置 {shown} 读不出来（{error}）") from error
    if not isinstance(data, dict):
        raise FeedbackError(f"回传配置 {shown} 的内容应该是一个对象")
    address = data.get("inbox", "")
    if not isinstance(address, str):
        raise FeedbackError(f"回传配置 {shown} 里的 inbox 应该是一段文字：收件箱的投递地址")
    address = address.strip()
    # 这个地址是团队手工填一次、随包带给每个会员的：填错一次人人都撞上，所以在这里就说清，不等到投递时
    if address and not looks_like_address(address):
        raise FeedbackError(f"回传配置 {shown} 里的 inbox 不是一个网址：收件箱的投递地址要写成 http:// 或 https:// 开头的样子")
    return address


@dataclass(frozen=True)
class Conclusion:
    """一份诊断结论。environment 由命令自己填（操作系统、MMB 版本），不让 agent 手写。"""

    kind: str  # problem / praise / install
    category: str  # 问题类型：没触发、运行报错、环境问题……（做得不错时为空）
    trigger: str  # member / watcher / failure
    harness: str  # 会员用的是哪个 AI 软件
    feature: str  # 涉及哪个功能
    problem: str
    cause: str
    suggestion: str
    quotes: tuple[str, ...]
    system: str  # 操作系统
    version: str  # MMB 版本
    harness_version: str = ""  # 会员用的 AI 软件的版本；没填就如实写没填


def pick(data: dict[str, Any], key: str, where: str, limit: int = TEXT_LIMIT) -> str:
    """取一个必填的文字字段：必须是字符串、不能是空的；抹掉钥匙密码并截短。"""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise FeedbackError(f"结论里缺了「{key}」这一项（{where}）")
    return scrub(value.strip(), limit)


def optional(data: dict[str, Any], key: str, fallback: str, limit: int = TEXT_LIMIT) -> str:
    """取一个可填可不填的文字字段：没填、或填的不是字符串，就用 fallback。"""
    value = data.get(key)
    return scrub(value.strip(), limit) if isinstance(value, str) and value.strip() else fallback


def one_of(data: dict[str, Any], key: str, allowed: dict[str, str] | tuple[str, ...]) -> str:
    """取一个只能从几个值里选的字段；写错了就说清可以写哪些。"""
    value = data.get(key)
    names = list(allowed) if isinstance(allowed, dict) else list(allowed)
    if value not in names:
        raise FeedbackError(f"结论里的「{key}」只能写成 {'、'.join(names)} 之一，收到的是：{value}")
    return str(value)


def harness_list(data: dict[str, Any]) -> str:
    """「装不上」时牵涉的 AI 软件：可能是好几个，用顿号隔开写；没写就留空。"""
    value = data.get("harness", "")
    if not isinstance(value, str):
        raise FeedbackError("结论里的「harness」应该是一段文字")
    names = [name.strip() for name in re.split(r"[、,，]", value) if name.strip()]
    unknown = [name for name in names if name not in HARNESS_NAMES]
    if unknown:
        raise FeedbackError(f"结论里的「harness」只能写 {'、'.join(HARNESS_NAMES)}，用顿号隔开；收到的是：{value}")
    return "、".join(names)


def conclusion_from(data: Any, version: str) -> Conclusion:
    """把诊断 skill 写出的结论校验一遍：缺什么、写错了都说清楚，不发不合规的东西。"""
    if not isinstance(data, dict):
        raise FeedbackError("结论文件的内容应该是一个对象（JSON）")
    kind = one_of(data, "kind", KINDS)
    where = KINDS[kind]
    install = kind == "install"
    trigger = one_of(data, "trigger", TRIGGERS)
    category = pick(data, "category", where, 40) if kind == "problem" else ""
    raw_quotes = data.get("quotes", [])
    if not isinstance(raw_quotes, list) or not all(isinstance(item, str) for item in raw_quotes):
        raise FeedbackError("结论里的「quotes」（会员原话）应该是一个由句子组成的数组")
    return Conclusion(
        kind=kind,
        category=category,
        trigger=trigger,
        harness=harness_list(data) if install else one_of(data, "harness", HARNESS_NAMES),
        feature=pick(data, "feature", where, 40),
        problem=pick(data, "problem", where, INSTALL_PROBLEM_LIMIT if install else TEXT_LIMIT),
        # 装不上是安装命令自己记下的报错，没人诊断过：原因和建议可以不写
        cause=optional(data, "cause", INSTALL_CAUSE) if install else pick(data, "cause", where),
        suggestion=optional(data, "suggestion", INSTALL_SUGGESTION) if install else pick(data, "suggestion", where),
        quotes=tuple(scrub(quote.strip(), QUOTE_LIMIT) for quote in raw_quotes if quote.strip())[:QUOTES_MAX],
        system=f"{platform.system()} {platform.release()}",
        version=version,
        harness_version=redact(str(data.get("harness_version", ""))[:200])[:40].strip(),
    )


def payload_from(conclusion: Conclusion) -> dict[str, str]:
    """把一份结论排成投到收件箱的那十二栏，每一栏都是一段文字，栏名固定。

    收件箱那张表照这十二栏建字段：类型、问题类型、怎么触发的、用的 AI 软件及版本、MMB 版本、操作系统、
    涉及的功能、问题、原因、建议、会员原话（一句一行）。
    """
    c = conclusion
    return {
        "kind": KINDS[c.kind],
        "category": c.category,
        "trigger": TRIGGERS[c.trigger],
        "harness": c.harness or "没填",
        "harness_version": c.harness_version or "没填",
        "version": c.version,
        "system": c.system,
        "feature": c.feature,
        "problem": c.problem,
        "cause": c.cause,
        "suggestion": c.suggestion,
        "quotes": "\n".join(c.quotes) or "（没有留下原话）",
    }


def save(home: Path, conclusion: Conclusion) -> Path:
    """把结论存进待发处。返回存到的文件。"""
    folder = home / OUTBOX
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.time_ns()}-{conclusion.kind}.json"
    path.write_text(json.dumps(asdict(conclusion), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def keep(home: Path, conclusion: Conclusion) -> bool:
    """把结论存进待发处；存不进去就说清怎么办。返回存没存成。"""
    try:
        save(home, conclusion)
    except UnicodeEncodeError:
        print("问题：结论存不进待发处：里面混进了半个字符（不是完整的字），写不成文件。")
        print("修复方法：让 AI 把结论重新写一份，那一处换成正常的字，再运行一次。")
        return False
    except OSError as error:
        print(f"问题：结论存不进待发处（{show(home / OUTBOX)} 那个位置写不进去：{reason(error)}）。")
        print("修复方法：看看那个位置是不是被别的文件占着、或者没有写入权限；处理之后重新运行一次。")
        return False
    return True


def take_given(path: Path) -> None:
    """结论收下之后，agent 写的那份临时文件就不留了——会员的原话只放在待发处一处。删不掉也不碍事。"""
    try:
        path.unlink()
    except OSError:
        pass


def well_formed(conclusion: Conclusion) -> bool:
    """待发处里的这份结论，各栏是不是命令自己写出来的那种：都是文字，只能从几个值里选的就是其中之一。"""
    if conclusion.kind not in KINDS or conclusion.trigger not in TRIGGERS:
        return False
    if not isinstance(conclusion.quotes, (list, tuple)) or not all(isinstance(quote, str) for quote in conclusion.quotes):
        return False
    if conclusion.kind != "install" and conclusion.harness not in HARNESS_NAMES:
        return False
    return all(isinstance(getattr(conclusion, field.name), str) for field in fields(Conclusion) if field.name != "quotes")


def load_pending(home: Path) -> tuple[list[tuple[Path, Conclusion]], list[Path]]:
    """待发处里的结论，按存入的先后；另外带回读不懂的那些文件——它们不挡路，但要告诉会员。"""
    folder = home / OUTBOX
    if not folder.is_dir():
        return [], []
    names = [field.name for field in fields(Conclusion)]
    found: list[tuple[Path, Conclusion]] = []
    unreadable: list[Path] = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("内容不是一个对象")
            conclusion = Conclusion(**{name: data[name] for name in names if name in data})
        except (OSError, ValueError, TypeError, KeyError):
            unreadable.append(path)  # 字段读不懂的：跟读不出文件一样，不拿它去发
            continue
        if well_formed(conclusion):
            found.append((path, conclusion))
        else:
            unreadable.append(path)  # 字段齐全、值却不是命令写出来的那种（旧版本留下的、被人改过的）
    return found, unreadable


def tell(note: str) -> None:
    """有话才说：空句子不打印，免得输出里多出空行。"""
    if note:
        print(note)


def unreadable_note(unreadable: list[Path]) -> str:
    """待发处里有读不懂的文件时要说的一句话；没有就返回空字符串。"""
    if not unreadable:
        return ""
    shown = "、".join(show(path) for path in unreadable)
    return f"待发处里有 {len(unreadable)} 份结论读不懂（{shown}），发不出去；我们没有动它，可以手工删掉。"


def read_given(path: Path) -> Any:
    """读 agent 写出的那份结论文件。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise FeedbackError(f"找不到结论文件 {path}") from error
    except (OSError, ValueError) as error:
        raise FeedbackError(f"结论文件 {path} 读不出来（{error}）") from error


# 飞书说「请求过于频繁」时回应里的码：同一条流程每秒只收一条（不开凭证校验时）。
TOO_FAST = 800005652

# 地址不对时给会员看的一句话：「地址写错」和「404」两种情形共用（见 REFUSALS 与 verdict）。
WRONG_ADDRESS = "投递地址不对（可能收件箱换了地方）"

# 飞书拒绝投递时回应里的码，和给会员看的一句话。出处是飞书帮助中心「自动化 webhook 参数的详细说明」；
# 800004509 出自同一页的示例（webhook trigger workflow is disabled）。
# 800004006 不在那一页上：是往写错的投递地址发请求实测回来的（2026-12-11，HTTP 状态是 200，码在回应体里，
# 见 docs/research/2026-12-11-飞书收件箱搭建实测.md）。
REFUSALS = {
    TOO_FAST: "飞书说这会儿收到的太多了，让它缓一缓（不是出错）——过一会儿再运行一次就行",
    800004509: "收件箱的那条流程停了",
    800004006: WRONG_ADDRESS,
    800005649: "收件箱开了凭证校验，MMB 这边没有凭证",
    800005650: "收件箱只收指定地址发来的请求，这台电脑连不上",
    800005647: "这份结论太长了，飞书不收",
    800006003: "结论的格式飞书不认",
}


@dataclass(frozen=True)
class Reply:
    """飞书对一份投递的回应：给会员看的一句话，和飞书回应里的码。said 是空字符串才是明确的成功。"""

    said: str
    code: int | None = None

    @property
    def too_fast(self) -> bool:
        """被嫌太快了：飞书对同一条流程每秒只收一条。"""
        return self.code == TOO_FAST


def verdict(status: int, said: bytes) -> Reply:
    """飞书怎么回的，换成给会员看的一句话；said 是空字符串才是明确的成功。

    官方的规矩：回应里的 code 是 0 才算接收正常，不是 0 一律失败。所以只有 HTTP 状态正常、code 也是 0 才算发出去。
    别的回应——认得的码、认不得的码、不成样子的回应、连状态都不对的——都算没发出去，绝不说「已发送」。
    """
    try:
        parsed: Any = json.loads(said)
    except (ValueError, RecursionError):  # 括号套括号套得太深，解析器自己会撑不住：也是一份看不懂的回应
        parsed = None
    body = parsed if isinstance(parsed, dict) else {}
    code = body.get("code")
    plain_code = code if isinstance(code, int) and not isinstance(code, bool) else None
    if 200 <= status < 300 and plain_code == 0:
        return Reply("")
    if 300 <= status < 400:  # 被转到别的地方：不跟着走（见 StayPut），落地的地方说什么都不算数
        return Reply(f"投递地址被转到了别的地方（HTTP {status}），收件箱的地址要写成最终的那个")
    if plain_code in REFUSALS:
        return Reply(REFUSALS[plain_code], plain_code)
    # 404 兜底的是「地址指向的压根不是飞书」这类情形：飞书自己对一个不存在的投递地址回的是
    # HTTP 200 + 码 800004006（在 REFUSALS 里），不走这里。
    if status == 404:
        return Reply(WRONG_ADDRESS)
    if plain_code:  # 不是 0 的码：把飞书的原话带给会员，不吞掉
        message = body.get("msg")
        detail = f"（{scrub(str(message), 200)}）" if isinstance(message, str) and message.strip() else ""
        return Reply(f"飞书回了 {plain_code}{detail}", plain_code)
    if not 200 <= status < 300:
        return Reply(f"飞书回了 HTTP {status}")
    return Reply("飞书的回应看不懂（不是它该回的样子），不能当成发成功了")


class StayPut(urllib.request.HTTPRedirectHandler):
    """被转到别的地方时不跟着走。

    跟着走的话，结论在半路就被丢下（跳转之后变成不带内容的 GET），落地的地方随便回一句「成功」，
    会员就会被错告「已发给 MMB 团队」。投递地址该是最终的那个地址。
    """

    def redirect_request(self, req: urllib.request.Request, fp: IO[bytes] | None, code: int, msg: str, headers: Message, newurl: str) -> urllib.request.Request | None:
        return None


def respond(request: urllib.request.Request) -> tuple[int, bytes]:
    """发出请求，读回 HTTP 状态与回应体（最多 REPLY_LIMIT 字节）。飞书回什么状态都算拿到了回应。"""
    try:
        with urllib.request.build_opener(StayPut).open(request, timeout=WAIT_SECONDS) as response:
            return response.status, response.read(REPLY_LIMIT)
    except urllib.error.HTTPError as error:
        try:
            return error.code, error.read(REPLY_LIMIT)
        finally:
            error.close()


def fetch(request: urllib.request.Request) -> tuple[int, bytes] | BaseException:
    """发请求、读回应，总共最多等 WAIT_SECONDS 秒；没拿到回应就带回那一种错。

    另起一个线程去做，这边只等这么久。不这样的话，超时只管「每一段各自等多久」：
    回应一点一点地慢慢回，会员就得一直干等。
    """
    replies: list[tuple[int, bytes]] = []
    failures: list[BaseException] = []

    def work() -> None:
        try:
            replies.append(respond(request))
        except Exception as error:  # noqa: BLE001 —— 没拿到回应的每一种错都交给 post 说给会员听
            failures.append(error)

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(WAIT_SECONDS)
    if replies:
        return replies[0]
    return failures[0] if failures else TimeoutError()


def excuse(error: BaseException) -> str:
    """没拿到回应时给会员看的一句话：是没等到回话、连不上，还是回应不完整。"""
    cause = error.reason if isinstance(error, urllib.error.URLError) else None
    if isinstance(error, TimeoutError) or isinstance(cause, TimeoutError):
        return f"等了 {WAIT_SECONDS} 秒飞书也没有回话"
    if isinstance(error, urllib.error.URLError):
        return f"连不上飞书（{reason(cause) if isinstance(cause, OSError) else cause}）"
    return f"没发出去，飞书那边的回应不完整（{type(error).__name__}）"


def post(address: str, conclusion: Conclusion) -> Reply:
    """把一份结论投到收件箱，带回飞书的回应。"""
    payload = json.dumps(payload_from(conclusion), ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        address,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "make-money-buddy"},
        method="POST",
    )
    got = fetch(request)
    if isinstance(got, BaseException):
        return Reply(excuse(got))
    status, said = got
    return verdict(status, said)


WHERE_KEPT = "先存在本机"


def retry() -> str:
    """没发出去时，告诉会员以后怎么再试（按这台电脑的系统写命令）。"""
    return f"之后运行 {entry_command('feedback')} 会再试"


# 飞书对同一条流程每秒只收一条（不开凭证校验时）。攒着的结论连着发，中间缓一下，免得第二条就被拒；
# 离上一次投递太近、被退回来的那一份，也缓一下再投一次——上一次投递可能是上一次运行的最后一份。
PACE_SECONDS = 1.1


def deliver(home: Path, address: str) -> int:
    """把待发处的结论按先后一份份发出去：发成功的从待发处拿走，没发成的留着、说清原因。"""
    pending, unreadable = load_pending(home)
    if not pending:
        print("没有等着发送的结论。")
        tell(unreadable_note(unreadable))
        return 0
    sent = 0
    outcome = ""
    left: list[tuple[Path, Conclusion]] = []
    for index, (path, conclusion) in enumerate(pending):
        reply = post(address, conclusion)
        if reply.too_fast:
            time.sleep(PACE_SECONDS)
            reply = post(address, conclusion)
        if reply.said:
            # 后面的多半是同一个原因（连不上、流程停了），不逐一去试，免得会员干等
            outcome = reply.said
            left = pending[index:]
            break
        try:
            path.unlink()
        except OSError as error:
            print(
                f"问题：有一份结论发出去了，但没从待发处拿掉（{reason(error)}）——"
                f"下次运行会再发一遍，可以手工删掉 {show(path)}"
            )
        sent += 1
        if index + 1 < len(pending):
            time.sleep(PACE_SECONDS)
    if not left:
        print(f"已发给 MMB 团队（{sent} 份）。" if sent > 1 else "已发给 MMB 团队。")
        tell(unreadable_note(unreadable))
        return 0
    print(f"没发给 MMB 团队：{outcome}。")
    if sent:
        print(f"这次发出去了 {sent} 份。")
    unit = "这份结论" if len(left) == 1 else f"{len(left)} 份结论"
    print(f"{unit}{WHERE_KEPT}（{show(home / OUTBOX)}），{retry()}。")
    tell(unreadable_note(unreadable))
    return 1


def read_install_record(home: Path) -> dict[str, Any] | None:
    """安装命令上次没装成时记下的东西。装好了、还没装过、记录读不懂，都返回 None。"""
    try:
        data = json.loads((home / LAST_INSTALL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("problems"), list) or not data["problems"]:
        return None
    return data


def from_install_record(record: dict[str, Any], home: Path) -> dict[str, Any]:
    """把安装命令记下的报错排成一份结论（装不上）。报错里的家目录换成 ~，不带出会员的用户名。"""

    def tidy(text: object) -> str:
        return str(text).replace(str(home), "~")

    lines: list[str] = []
    for number, problem in enumerate(record["problems"], start=1):
        if not isinstance(problem, dict):
            continue
        fix = tidy(problem.get("fix", ""))
        lines.append(f"{number}. {tidy(problem.get('text', ''))}" + (f"\n   修复方法：{fix}" if fix else ""))
    problem_text = f"安装时有 {len(lines)} 处没做成：\n" + "\n".join(lines)
    if record.get("python"):
        problem_text += f"\nPython：{tidy(record['python'])}"
    names = [str(name) for name in record["harnesses"] if isinstance(name, str)] if isinstance(record.get("harnesses"), list) else []
    return {
        "kind": "install",
        "trigger": "member",
        "harness": "、".join(names),
        "feature": "安装",
        "problem": problem_text,
        "quotes": [],
    }


def run(repo: Path, home: Path, given: str | None, install: bool = False) -> int:
    """`install.py feedback` 的全部：收下一份结论，把它发给 MMB 团队，把结果说给会员听。返回退出码。"""
    if install and given is not None:
        print("问题：--file 和 --install 只能写一个。")
        return 2
    if install:
        record = read_install_record(home)
        if record is None:
            print("最近一次安装没有留下要发的问题——装好了，或者还没装过。")
            return 0
        try:
            conclusion = conclusion_from(from_install_record(record, home), read_version(repo))
        except FeedbackError as error:
            print(f"问题：{error}")
            return 1
        if not keep(home, conclusion):  # 会员同意发的东西先存好，后面哪一步没走通都不丢
            return 1
    if given is not None:
        try:
            conclusion = conclusion_from(read_given(Path(given).expanduser()), read_version(repo))
        except FeedbackError as error:
            print(f"问题：{error}")
            print("修复方法：按诊断 skill 的格式把结论写全，再运行一次。")
            return 1
        if not keep(home, conclusion):
            return 1
        take_given(Path(given).expanduser())  # 收下了就只留待发处那一份
    try:
        address = read_config(repo)
    except FeedbackError as error:
        print(f"问题：{error}")
        print(f"修复方法：结论{WHERE_KEPT}（{show(home / OUTBOX)}）；修好了{retry()}。")
        return 1
    if not address:
        pending, unreadable = load_pending(home)
        if pending:
            print(
                f"团队还没放收件箱：结论{WHERE_KEPT}（{show(home / OUTBOX)}），"
                f"等以后的版本带来收件箱的地址，再运行 {entry_command('feedback')} 发出去。"
            )
        else:
            print("没有等着发送的结论。")
        tell(unreadable_note(unreadable))
        return 0
    return deliver(home, address)
