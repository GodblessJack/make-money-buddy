"""进入大脑前的最后一道门：先判断相关性，再剔除隐私与凭据。

扫描外部来源时，原文只在内存里经过这里：

- 与 Make Money Buddy、内容生产和账号经营无关的句子不留下；
- 私人生活、银行卡、手机号、证件、住址、密码、验证码等句子整句丢弃；
- 剩下的项目内容再过一次凭据抹除，才允许成为候选摘要或写入大脑。

这一步不判断观点对错，也不负责摘要；它只保证「没用的、私人的、不能存的」不落盘。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from . import redact

RELEVANT = re.compile(
    r"Make\s*Money\s*Buddy|\bMMB\b|AI\s*[×xX+＋]\s*自媒体|自媒体|口播|逐字稿|文案|"
    r"选题|对标|拆解|剪口播|剪辑|配音|封面|海报|动画|动效|成片|视频号|抖音|小红书|"
    r"公众号|知识付费|内容生产|获客|成交|私域|课程|数字人|发布流程|素材库|工作台|"
    r"本体|知识大脑|OpenFilm|HyperFrames|SeedAudio|Agent\s*工作流",
    re.IGNORECASE,
)

DIRECT_PROJECT = re.compile(r"Make\s*Money\s*Buddy|\bMMB\b", re.IGNORECASE)
WORKFLOW_SIGNAL = re.compile(
    r"工作流|Agent|Skill|自动化|工具链|工作台|本体|知识大脑|共用记忆|"
    r"Codex|Claude|OpenFilm|HyperFrames|SeedAudio|豆包|剪映|WorkBuddy|ChatCut|"
    r"ElevenLabs|Remotion|Captions|Antigravity",
    re.IGNORECASE,
)
CRAFT_SIGNAL = re.compile(
    r"口播|逐字稿|选题|对标|拆解|剪辑|配音|封面|文案|视频号|抖音|小红书|"
    r"自媒体|数字人|内容生产|发布流程|素材库|知识付费|获客|成交|私域|课程",
    re.IGNORECASE,
)

PRIVATE_TOPIC = re.compile(
    r"银行卡|信用卡|卡号|余额|工资条|银行流水|转账记录|付款截图|收款码|"
    r"手机号|电话号码|身份证|护照号码|家庭住址|住在哪里|快递地址|"
    r"病历|诊断书|体检报告|住院|看病|医院|"
    r"离婚|分手|吵架|争吵|骂人|感情问题|恋爱|相亲|亲戚矛盾|家庭矛盾|"
    r"孩子隐私|个人定位|实时位置",
    re.IGNORECASE,
)

BANK_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){15,18}\d(?!\d)")
PRIVATE_URL_QUERY = re.compile(r"(token|key|secret|password|passwd|pwd|auth|session|phone|mobile|email)", re.IGNORECASE)
PROMOTION = re.compile(r"招聘|找商户|直播预告|课程预告|扫码预约|欢迎.{0,8}(加入|参加)|今晚.{0,12}直播|寻.{0,6}(渠道|代理)", re.IGNORECASE)
SENTENCE = re.compile(r"[^。！？!?\n]+[。！？!?]?")
URL = re.compile(r"https?://[^\s<>\"'）)】\]，。；;,]+", re.IGNORECASE)


@dataclass(frozen=True)
class Decision:
    """一段内容能不能留下、为什么、能留下哪一段。"""

    relevant: bool
    sensitive: bool
    safe_text: str
    reasons: tuple[str, ...] = ()

    @property
    def keep(self) -> bool:
        return self.relevant and not self.sensitive and bool(self.safe_text)

    @property
    def candidate(self) -> bool:
        # 混合内容只留下安全的项目句子；只要还有安全内容，就可以交给用户确认。
        return self.relevant and bool(self.safe_text)


def _has_sensitive(text: str) -> bool:
    if PRIVATE_TOPIC.search(text) or BANK_CARD.search(text):
        return True
    return redact.redact(text) != text


def sensitive(text: str) -> bool:
    """公开的敏感判断；只返回真假，不回显命中的内容。"""
    return _has_sensitive(text)


def relevant(text: str) -> bool:
    return bool(RELEVANT.search(text))


def project_related(text: str) -> bool:
    """外部聊天/链接必须明确碰到 MMB，或同时有工作流工具与内容经营信号。

    单独出现「知识付费」「口播」太容易命中私人聊天和广告，不算项目相关。
    """
    raw = str(text or "")
    if DIRECT_PROJECT.search(raw):
        return True
    if PROMOTION.search(raw):
        return False
    return bool(WORKFLOW_SIGNAL.search(raw) and CRAFT_SIGNAL.search(raw))


def safe_excerpt(text: str, limit: int = 600, *, require_project: bool = False) -> str:
    """只留有项目信号、且不含隐私/凭据的整句；不做摘要模型调用。"""
    # 聊天气泡可能是 HTML 片段；先断开标签，免得同一条里无关的自我介绍跟着项目句一起留下。
    text = re.sub(r"<[^>\n]{1,200}>", "\n", text or "")
    kept: list[str] = []
    for match in SENTENCE.finditer(text):
        sentence = " ".join(match.group(0).split()).strip()
        if not sentence or not ((project_related(sentence) if require_project else RELEVANT.search(sentence))):
            continue
        if _has_sensitive(sentence):
            continue
        clean = redact.redact(sentence)
        if clean and clean not in kept:
            kept.append(clean)
        if sum(len(item) for item in kept) >= limit:
            break
    joined = " ".join(kept).strip()
    if len(joined) > limit:
        joined = joined[: max(0, limit - 1)].rstrip() + "…"
    return joined


def redact_for_storage(text: str) -> str:
    """给项目文稿做落盘前清理：含隐私/凭据的整句不要，其余原句保留。"""
    kept: list[str] = []
    cursor = 0
    for match in SENTENCE.finditer(text or ""):
        gap = (text or "")[cursor : match.start()]
        sentence = match.group(0)
        cursor = match.end()
        if _has_sensitive(sentence):
            # 保持原段落的换行节奏，不让被删除的句子变成一串空格。
            kept.append("\n" if "\n" in gap else "")
        else:
            kept.append(gap + redact.redact(sentence))
    tail = (text or "")[cursor:]
    if tail and not _has_sensitive(tail):
        kept.append(tail)
    cleaned = "".join(kept)
    cleaned = re.sub(r"[ \t]+\n", "\n", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def evaluate(text: str) -> Decision:
    """判断一段来源文本。reasons 只写类型，不重复敏感值。"""
    raw = str(text or "")
    is_relevant = relevant(raw)
    sensitive = _has_sensitive(raw)
    safe = safe_excerpt(raw)
    reasons: list[str] = []
    if not is_relevant:
        reasons.append("与 MMB 无关")
    if sensitive:
        reasons.append("含隐私或凭据，相关句已剔除")
    if is_relevant and not safe:
        reasons.append("没有可安全保存的项目内容")
    return Decision(is_relevant, sensitive, safe, tuple(reasons))


def safe_title(value: str, limit: int = 60) -> str:
    """标题即使来自群名或联系人，也只留不含敏感字段的一小段。"""
    text = " ".join(str(value or "").split())
    if _has_sensitive(text):
        text = PRIVATE_TOPIC.sub("项目资料", text)
        text = BANK_CARD.sub(redact.HIDDEN, text)
        text = redact.redact(text)
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text or "未命名项目资料"


def links(text: str) -> tuple[str, ...]:
    """从安全相关文本里取出链接；同一链接只留一次。"""
    found = [match.group(0).rstrip(".,;:!?，。；：！？") for match in URL.finditer(text or "")]
    return tuple(dict.fromkeys(found))


def safe_url(value: str) -> str:
    """给大脑与工作台看的外链：去掉账号密码、片段和可能带隐私的查询参数。"""
    raw = str(value or "").strip()
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.casefold()
    try:
        port = parts.port
    except ValueError:
        return ""
    if ":" in host:
        host = f"[{host}]"
    if port:
        host += f":{port}"
    params = []
    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        if PRIVATE_URL_QUERY.search(key):
            continue
        params.append((key, val))
    path = quote(parts.path or "/", safe="/%:@-._~!$&'()*+,;=")
    return urlunsplit((parts.scheme, host, path, urlencode(params), ""))
