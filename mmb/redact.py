"""把不该给外人看的东西从一段文字里抹掉：钥匙、Cookie、密码；顺手压成一行、截短。

诊断要读会员本机的对话记录，结论还会回传给团队。两处都先过这里：凭据一律不落进任何输出。
"""

from __future__ import annotations

import re

HIDDEN = "<已隐去>"

# 截短之前先留出这么多个字的余量：输出里只留前 limit 个字，对整段原文做替换却会慢到十几秒。
# 余量在空格处截断——钥匙密码里没有空格，不会把一个钥匙从中间切开、露出半截。
MARGIN = 1000

# 长得像钥匙、令牌的字符串：GitHub、OpenAI、Slack、AWS、谷歌、JWT。按各自的固定样子认。
LOOKS_LIKE_SECRET = (
    re.compile(r"(?<![a-z0-9])gh[pousr]_[A-Za-z0-9]{16,}"),
    re.compile(r"(?<![a-z0-9])github_pat_[A-Za-z0-9_]{16,}"),
    re.compile(r"(?<![a-z0-9])sk-[A-Za-z0-9_-]{16,}"),  # 前面不能还是字母：risk-…、task-… 不是钥匙
    re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"(?<![A-Z0-9])AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),
)

# 能认出一个人的东西：邮箱、手机号（内地号段）、18 位的证件号。会员原话要回传给团队，这些不带出去。
# 姓名认不出来——那要靠写结论的 agent 在截原话时去掉，并且会员发之前自己看过。
LOOKS_LIKE_PERSON = (
    re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
)

# 会员在原话里自己报出来的账号：「抖音号是 …」「微信：…」「账号=…」「@某人」。
# 名字后面要跟着「是、为、冒号、等号」和一串字母数字才认：只提到「抖音」两个字的不算。
LOOKS_LIKE_ACCOUNT = re.compile(
    r"((?:抖音|快手|小红书|视频号|公众号|微博|微信|B ?站|哔哩哔哩|QQ|账号|帐号|用户名"
    r"|github|account|username|handle|user ?name)\s*(?:号|名|ID|id)?\s*(?:是|为|：|:|=)\s*)[A-Za-z0-9_.@-]{3,}",
    re.IGNORECASE,
)
# 「@某人」：前面的 @ 不是邮箱、网址里的那一个（网址里的账号密码已由上面抹过密码，主机要留着）。
AT_SOMEONE = re.compile(r"(?<![\w@/.:>-])@[\w.-]{2,}")

# 网址里带着的账号密码：https://账号:密码@主机/……
URL_PASSWORD = re.compile(r"([a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@\s/]+@", re.IGNORECASE)

# 没加引号的请求头：Authorization: Bearer 某某——「某某」跟在类型后面，要连着类型一起抹。
# 加了引号的（JSON 那种写法）由下面的「某某：某某」管。
CREDENTIAL_HEADER = re.compile(r"((?:authorization|proxy-authorization)\s*[=:：]\s*)(?:\w+\s+)?[^\s，。；,;\"'）)]+", re.IGNORECASE)

# 一串 Cookie：名字=值，用分号隔着，一个头里会有好几个。
COOKIE_JAR = re.compile(r"((?:set-cookie|cookie)\"?\s*[=:：]\s*)[^\s；;，。]+(?:\s*[；;]\s*[^\s；;，。=]+=[^\s；;，。]+)*", re.IGNORECASE)

# 「某某=某某」「某某：某某」「某某是某某」里，名字是令牌、Cookie、密码、密钥这一类的，把值抹掉。
# 名字只认英文与数字连成的一个词：中文里紧挨着的字不算名字的一部分（「提示token过期了：请重新登录」不用抹）。
KEY_AND_VALUE = re.compile(
    r"((?:[a-z0-9_-]*(?:token|cookie|secret|passw(?:or)?d|pwd|session_?id|key|auth|bearer|jwt|credential)[a-z0-9_-]*"
    r"|令牌|密码|密钥|口令|钥匙)[\"']?\s*(?:[=:：]\s*|(?:是|为)\s*))"
    r"(\"[^\"]*\"|'[^']*'|[^\s，。；,;]+)",
    re.IGNORECASE,
)


def redact(text: str) -> str:
    """抹掉文字里的钥匙、Cookie、密码；别的一个字不动。

    嫌慢就别对很长的原文直接调用——先走 scrub，它只处理要留下的那一段。
    宁可多抹：像参数名其实无害的值（比如 max_tokens=4096）也会被抹掉，但不该露的有机会漏。
    """
    for secret in LOOKS_LIKE_SECRET:
        text = secret.sub(HIDDEN, text)
    text = URL_PASSWORD.sub(lambda found: found.group(1) + HIDDEN + "@", text)
    for pattern in LOOKS_LIKE_PERSON:  # 排在网址密码后面：不然邮箱的写法会把「密码@主机」连主机一起吃掉
        text = pattern.sub(HIDDEN, text)
    # 排在邮箱后面：邮箱里的 @ 已经被抹掉了，这里剩下的 @ 才是「@某人」
    text = LOOKS_LIKE_ACCOUNT.sub(lambda found: found.group(1) + HIDDEN, text)
    text = AT_SOMEONE.sub("@" + HIDDEN, text)
    for pattern in (CREDENTIAL_HEADER, COOKIE_JAR, KEY_AND_VALUE):
        text = pattern.sub(lambda found: found.group(1) + HIDDEN, text)
    return text


def scrub(text: str, limit: int) -> str:
    """压成一行、抹掉钥匙密码、截到 limit 个字以内；截过的在末尾注明。"""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return redact(flat)
    window = flat[: limit + MARGIN]
    cut = window.rfind(" ")
    if cut >= limit:
        window = window[:cut]
    return redact(window)[:limit] + "…（已截短）"
