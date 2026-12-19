"""把来源里提到的链接真正打开读一遍，只把安全的项目内容带回内存。

- 飞书链接走已经授权的 lark-cli，读回正文；工具缺失时先自动安装。
- 普通网页读取标题、说明和正文；微信文章等公开 HTML 也走这一条。
- PDF 链接自动准备 pypdf 后读正文。
- 登录墙、脚本页面或抓不到正文的短视频页会明确标记「还没读到」，不会假装看过。

内部地址、本机回环地址和 URL 里的账号密码不访问、不保存。返回结果只含清洗后的
项目句段与链接正文状态，原文不落盘。
"""

from __future__ import annotations

import io
import ipaddress
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from . import dependencies, feishu, intake

MAX_BYTES = 2_500_000
MAX_PDF_PAGES = 40
USER_AGENT = "MakeMoneyBuddy-LinkReader/1.0"


@dataclass(frozen=True)
class LinkInspection:
    url: str
    title: str
    excerpt: str
    status: str  # read / sensitive_or_irrelevant / unreadable / dependency / blocked
    detail: str


class _UnsafeURL(ValueError):
    pass


class _Reader(HTMLParser):
    SKIP = frozenset({"script", "style", "noscript", "svg", "template", "nav", "footer"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self.parts: list[str] = []
        self._in_title = False
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        name = tag.casefold()
        values = {key.casefold(): (value or "") for key, value in attrs}
        if name in self.SKIP:
            self._skip += 1
            return
        if name == "title":
            self._in_title = True
        if name == "meta":
            key = (values.get("property") or values.get("name") or "").casefold()
            if key in ("description", "og:description", "twitter:description", "og:title"):
                value = " ".join(values.get("content", "").split())
                if value and not self.description:
                    self.description = value

    def handle_endtag(self, tag: str) -> None:
        name = tag.casefold()
        if name in self.SKIP and self._skip:
            self._skip -= 1
        if name == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._skip:
            return
        text = " ".join(data.split())
        if not text:
            return
        if self._in_title and not self.title:
            self.title = text
        else:
            self.parts.append(text)


def _validate(url: str) -> tuple[str, str]:
    """只允许公网 http(s)；返回（清洗后的地址，主机名）。"""
    clean = intake.safe_url(url)
    if not clean:
        raise _UnsafeURL("不是可以公开读取的 http(s) 链接。")
    host = (urlsplit(clean).hostname or "").casefold()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise _UnsafeURL("不访问本机或局域网地址。")
    try:
        ascii_host = host.encode("idna").decode("ascii")
        addresses = {row[4][0] for row in socket.getaddrinfo(ascii_host, None)}
    except (OSError, UnicodeError) as error:
        raise _UnsafeURL("域名暂时解析不了。") from error
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
            raise _UnsafeURL("不访问内网、回环或保留地址。")
    parts = urlsplit(clean)
    netloc_host = f"[{ascii_host}]" if ":" in ascii_host else ascii_host
    netloc = netloc_host + (f":{parts.port}" if parts.port else "")
    clean = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return clean, host


class _CheckedRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        absolute = urljoin(req.full_url, newurl)
        _validate(absolute)
        return super().redirect_request(req, fp, code, msg, headers, absolute)


def _download(url: str) -> tuple[bytes, str]:
    clean, _ = _validate(url)
    opener = urllib.request.build_opener(_CheckedRedirect)
    request = urllib.request.Request(
        clean,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.1",
        },
    )
    with opener.open(request, timeout=20) as response:
        kind = response.headers.get_content_type() or "application/octet-stream"
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise OSError("链接正文超过读取上限。")
    return data, kind


def _decode(data: bytes, content_type: str) -> str:
    charset = "utf-8"
    for part in content_type.split(";")[1:]:
        name, _, value = part.strip().partition("=")
        if name.casefold() == "charset" and value:
            charset = value.strip("\"' ")
            break
    for encoding in dict.fromkeys((charset, "utf-8", "gb18030")):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return data.decode("utf-8", errors="replace")


def _result(url: str, title: str, raw: str, *, detail: str = "") -> LinkInspection:
    decision = intake.evaluate(f"{title}\n{raw}")
    strict = intake.safe_excerpt(f"{title}\n{raw}", 1200, require_project=True)
    safe_title = intake.safe_title(title or "网页链接")
    if strict:
        return LinkInspection(url, safe_title, strict[:900], "read", detail or "已读取链接正文，并只留下项目相关内容。")
    if decision.sensitive:
        return LinkInspection(url, safe_title, "", "sensitive_or_irrelevant", "链接里有隐私或凭据相关内容，没有保存。")
    return LinkInspection(url, safe_title, "", "sensitive_or_irrelevant", "链接里没有与 MMB 或内容创作相关的安全内容。")


def _feishu(url: str, home: Path) -> LinkInspection | None:
    hits = feishu.find(url)
    if not hits:
        return None
    safe = intake.safe_url(url)
    if not safe:
        return LinkInspection("", "飞书链接", "", "blocked", "链接地址不安全，没有打开。")
    dep = dependencies.ensure_lark(home)
    if not dep.ok or dep.path is None:
        return LinkInspection(safe, "飞书文档", "", "dependency", dep.detail)
    authorized, why = dependencies.lark_authorized(dep.path)
    if not authorized:
        return LinkInspection(safe, "飞书文档", "", "dependency", why)
    target = hits[0]
    if not target.readable:
        return LinkInspection(safe, target.phrase or "飞书链接", "", "unreadable", "这种飞书链接目前还不能直接读正文。")
    try:
        fetched = feishu.fetch(dep.path, target)
    except feishu.FeishuError as error:
        return LinkInspection(safe, target.phrase or "飞书文档", "", "unreadable", str(error))
    return _result(safe, fetched.title or target.phrase, fetched.content, detail="已通过飞书只读接口读到正文。")


def _pdf(payload: bytes, home: Path, url: str) -> LinkInspection:
    pypdf, detail = dependencies.pdf_reader(home)
    if pypdf is None:
        return LinkInspection(url, "PDF 链接", "", "dependency", detail)
    try:
        reader = pypdf.PdfReader(io.BytesIO(payload), strict=False)
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:MAX_PDF_PAGES])
        title = str((reader.metadata.title if reader.metadata else "") or "PDF 链接")
    except Exception:  # noqa: BLE001 —— 第三方 PDF 损坏时只报读不了，不把原始堆栈带进大脑
        return LinkInspection(url, "PDF 链接", "", "unreadable", "PDF 打不开或文字层读不出来。")
    return _result(url, title, text, detail=detail or "已读取 PDF 正文。")


def inspect(url: str, home: Path, *, _redirect_depth: int = 0) -> LinkInspection:
    """读一个链接。结果始终是安全摘要，不返回、不保存原文。"""
    del _redirect_depth
    try:
        clean, _ = _validate(url)
    except _UnsafeURL as error:
        return LinkInspection("", "链接", "", "blocked", str(error))
    via_feishu = _feishu(clean, home)
    if via_feishu is not None:
        return via_feishu
    try:
        payload, kind = _download(clean)
    except (OSError, urllib.error.URLError, urllib.error.HTTPError) as error:
        return LinkInspection(clean, "网页链接", "", "unreadable", f"这次没能打开链接：{type(error).__name__}。")
    if kind == "application/pdf" or payload[:4] == b"%PDF":
        return _pdf(payload, home, clean)
    if kind not in ("text/html", "application/xhtml+xml", "text/plain"):
        return LinkInspection(clean, "外部链接", "", "unreadable", f"链接返回的是 {kind}，暂时读不出文字。")
    decoded = _decode(payload, kind)
    if kind == "text/plain":
        return _result(clean, "文本链接", decoded)
    parser = _Reader()
    try:
        parser.feed(decoded)
    except Exception:  # noqa: BLE001
        return LinkInspection(clean, "网页链接", "", "unreadable", "网页结构读不出来。")
    body = " ".join([parser.description, *parser.parts])
    if len(body.strip()) < 20:
        return LinkInspection(
            intake.safe_url(clean),
            intake.safe_title(parser.title or "网页链接"),
            "",
            "unreadable",
            "网页正文可能是登录墙、脚本生成或需要下载视频后再转写；这次没有假装读过。",
        )
    return _result(clean, parser.title or "网页链接", body)


def inspect_many(text: str, home: Path, *, limit: int = 8) -> tuple[LinkInspection, ...]:
    """读文本中提到的链接；只拿安全句段中的链接，最多读 limit 个。"""
    safe = intake.safe_excerpt(text, 5000, require_project=True)
    urls = intake.links(safe)[:limit]
    return tuple(inspect(url, home) for url in urls)
