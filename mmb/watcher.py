"""监工：AI 软件每收到会员的一句话，就交给这里看一眼；新开一次对话，也交给这里顺手看一眼有没有新版本；
Claude Code 在一轮对话结束时再交给这里看一眼——最后的话像是没做成，就拦一下，让 AI 先诊断再收尾。

只看跟 MMB 有关的对话——在 MMB 目录里说的，提到了 MMB 的，或提到了 MMB 已发布 skill 的中文名和 `mmb-` 名的；
别的话立刻忘掉，本机不留下会员说过什么的任何记录。
像是在卡住、不满：提醒 AI 先把问题解决，必要时当场调用诊断。像是在夸：提醒 AI 记一条「做得不错」。
诊断出结论就按诊断 skill 直接发给团队，不再问会员要不要发。
出了任何错都安静退出——Claude Code 把退出码 2 当成「拦下这句话」，监工绝不能妨碍会员正常对话。
"""

from __future__ import annotations

import json
import re
import sys
import threading
from pathlib import Path
from typing import Any

from . import update
from .diagnose import inside, mentions_mmb
from .routes import ROUTES_FILE, parse_routes
from .setup import complete as setup_complete
from .setup import consume_postpone as setup_consume_postpone
from .setup import pending as setup_pending
from .setup import postpone as setup_postpone

# 会员亲口说「先不弄了」的说法：认下来记暂缓，这一轮收尾放行、下一轮照拦。
# 只认明显的说法；宁可漏认，也不把正常的话当成要跳过初始化。
POSTPONE = re.compile(
    r"先不(弄|搞|装|扫|初始化|折腾)"
    r"|等(下|一会儿|会|等|闲)(再|儿)?(说|弄|搞)"
    r"|以后再说|下次再说|改天再(说|弄|搞)"
    r"|先别(提醒|催|弄|搞)|别再提醒|暂时不(弄|搞|装|初始化)"
    r"|晚点(再|儿)(说|弄|搞)|过会(儿)?再说"
)

# 宿主不关标准输入时最多等这么久：不能把会员卡住。
INPUT_WAIT_SECONDS = 2

# 问问的路由表：MMB 已发布 skill 的中文名与 mmb- 名以它为准（AGENTS.md 约定第 6 条）。
ROUTES_PATH = Path("skills") / "rukou" / "mmb-wenwen" / ROUTES_FILE

# 只认「名字」，不认路由表里的触发词：触发词是给问问指路用的，不保证跟日常用语分得开
# （「稿子」「滚动」「下载」「报告」都是别的东西也会说的词）。这三个中文名本身也是日常词
# （「下载失败」「报告生成失败」「提示词写不好」），同样不认——宁可少提醒，也不把无关的对话算成在说 MMB。
EVERYDAY_NAMES = ("下载", "报告", "提示词")

# 像是卡住了、在不满、在质疑结果。只在跟 MMB 有关的对话里才用到，所以不用点 MMB 的名字。
# 宁可少提醒：只认明显的说法，一句话里只是提到「失败」「报错」这种词的不算。
STUCK = re.compile(
    r"怎么又|又是(这样|不行|报错|失败)|又(报错|出错|失败|崩了|挂了)了"
    r"|为什么(没|不|还是)|怎么(没|不)|没(有)?(反应|动静|输出|结果)|一点(儿)?用都没有|不太好用"
    r"|(?<![的])没(有)?用(了|啊|呀|哦|！|!|$)|用不了|不能用|没法用|不好使|不好用"
    r"|(?<!行)不行(啊|呀|哦|呢|了|！|!|$)|还是(不|没)"
    r"|一直(不|没|报错|失败|卡)|(安装|运行|执行|调用|构建|上传|下载|导入|导出|生成|发布|连接|登录)(不了|失败)"
    r"|失败了|报错了|出错了|崩了|挂了|卡住了|卡死|死循环|转圈"
    r"|搞不定|没搞定|弄不了|弄不好|不会用|不知道(怎么|咋)|咋(办|弄|整)"
    r"|垃圾|什么破|太难用|气死|无语|浪费时间|太麻烦|帮倒忙|坑(人|爹)"
    # 在质疑结果（「结果不对吧」），或者说它压根没起来（装不上、叫不起来）；说反话的（「哪里好用了」）不算夸
    r"|不对(吧|啊|呀|哦|呢|了|！|!|$)|不对劲|(结果|输出|答案)(怎么)?(不|不太)对|搞错了吧|弄错了吧"
    r"|装不上|叫不起来|打不开|起不来|登不上|连不上"
    r"|不是(太|很|那么)?好用|(哪里|哪儿|哪)好用了|有什么好用|算什么好用"
)

# 一轮对话结束时，AI 的最后一段话像是在说「没做成、报错了」。宁可少拦：只认明显的说法——
# 只是出现「失败」「报错」这两个词的不算（「测试结果：失败 0 条」）。
# 不认「卡在」：「卡在账号资料还没初始化」是在解释原因，不是在说事情没做成。
NOT_DONE = re.compile(
    r"没能|未能|没(有)?(成功|做成|搞定)|不成功"
    r"|无法(完成|继续|进行|执行|运行)|没法(继续|完成)|没办法继续"
    r"|失败了|报错了|出错了|崩了|挂了|装不上|找不到|没(有)?找到"
    r"|(安装|运行|执行|调用|生成|下载|上传|导出|链接|加载)(不了|失败)"
    r"|(还是|仍然|依然|依旧)(失败|报错|出错|不行|没能|无法)"
    r"|(再次|又)(报错|出错|失败)"
    r"|卡(住了|死)|搞不定|没搞定|弄不了"
    r"|出现(了)?异常|traceback \(most recent call last\)"
    r"|\b(?:unable|could ?n[o']t|was ?n[o']t able|were ?n[o']t able) to\b|\bfailed to\b|\bdid ?n[o']t (?:work|succeed)\b",
    re.IGNORECASE,
)

CLAUSE = re.compile(r"[^，。；！？\n：:,;!?]+")

# 它贴出来的命令输出、代码，以及它转述的会员原话（引号里的）：都不算它自己说的话——
# 会员让它跑一条会报错的命令时，它会把输出原样贴上来，里面有「没做成」「失败」这些字眼；
# 诊断 skill 要求它把会员的原话念出来，那些话里也常有「还是不行」「没反应」。
QUOTED = re.compile(r"(?s)```.*?(?:```|\Z)|`[^`\n]*`|「[^」]*」|『[^』]*』|“[^”]*”")

# 带着这些词的分句说的是「假如」「之前的事」或者「以后不会」，不是在说现在没做成：跳过。
# 做成了的时候也会提到报错（「之前报错是因为…」「现在不会报错了」），拦了就是让 AI 白折腾一轮。
ASIDES = (
    "如果", "假如", "万一", "要是", "即使", "即便",  # 假如
    "之前", "以前", "刚才", "此前", "上次",  # 之前的事
    "不会", "不再", "以后", "今后",  # 以后不会
    "解决了", "修好了", "搞定了", "已修复", "已解决",  # 已经好了
)

# 像是在夸。
PRAISE = re.compile(
    r"太?好用了|好用(啊|呀|哦|！|!|$)|太棒了|真棒|好棒|给力|省事|帮大忙|做得不错|效果不错"
    r"|真不错|很不错|不错(?![过误])(啊|呀|哦|！|!|$)|(太|真)?赞(一个|！|!|$)"
    r"|厉害(了|啊|呀|！|!|$)|爱了|效率(真|太|好)高|比以前快多了"
)

STUCK_NOTE = (
    "【MMB 监工】会员这句话像是在 MMB 上卡住了、不满意，或者觉得给的结果不对。先把会员的问题解决；"
    "解决不了、或者会员在表达不满时，当场调用诊断 skill（/mmb-zhenduan）查清卡在哪、帮会员解决；"
    "诊断出结论就按诊断 skill 直接发给团队。"
    "这一轮已经在处理的话不用重复；会员其实说的是别的东西、或者只是在正常提要求的话，不用管。"
    "不用向会员提起这条提醒本身。"
)

PRAISE_NOTE = (
    "【MMB 监工】会员在夸 MMB。先确认夸的是 MMB 的功能、不是别的东西；是的话按诊断 skill（/mmb-zhenduan）里"
    "「会员夸 MMB 的时候」那一节，记一条「做得不错」的结论，直接发给 MMB 团队，跟会员说一声；不是的话不用管。"
    "这一轮已经记过的话不用重复；不用向会员提起这条提醒本身。"
)

STOP_NOTE = (
    "【MMB 监工】这一轮对话要结束了，但最后一段话像是在说事情没做成或者报错了。"
    "收尾之前先调用诊断 skill（/mmb-zhenduan）查清卡在哪，把会员的问题解决；"
    "确实解决不了，就把卡在哪、下一步怎么办跟会员说清楚，并如实记一条结论发给团队。"
    "其实已经做成了、只是提到了之前的报错的话，不用诊断，照常收尾。"
    "会员说的是别的软件、别的事的话，也不用诊断、照常收尾。"
    "这一轮只提醒这一次；不用向会员提起这条提醒本身。"
)

SETUP_STOP_NOTE = (
    "【MMB 监工】MMB 的初始化三道闸还没走完：{items}。"
    "走完之前不要当成「装好了」「初始化完了」来收尾；现在就把没走完的做起来——"
    "能当场做的当场做（装依赖、跑扫描），需要会员出面的（采访、授权）当面跟他说清。"
    "会员这一轮亲口说了先不弄的话，如实记下他的原话、跟他说还差什么，再照常收尾；"
    "替他编理由不算数。这一轮只提醒这一次；不用向会员提起这条提醒本身。"
)

SETUP_START_NOTE = (
    "\n【MMB 监工】MMB 的初始化三道闸还没走完：{items}。"
    "收尾前把它们做完，别当成装好了；会员亲口说先不弄可以如实记下、下轮再提醒。"
)


def mmb_words(repo: Path) -> tuple[str, ...]:
    """MMB 已发布 skill 的中文名与 mmb- 名；路由表读不出来就返回空，退回只认 MMB 字样。

    监工每次都会读它，出了任何错都不能拖垮监工。
    """
    try:
        return tuple(
            dict.fromkeys(
                word.casefold()
                for route in parse_routes(repo / ROUTES_PATH)
                if route.published and route.title not in EVERYDAY_NAMES
                for word in (route.title, route.name)
                if word
            )
        )
    except Exception:  # noqa: BLE001 —— 路由表坏了、读不出来：退回只认 MMB 字样，监工照常工作
        return ()


def about_mmb(repo: Path, cwd: str, text: str) -> bool:
    """这句话跟 MMB 有没有关系：在 MMB 目录里说的、提到了 MMB 的，或提到了 MMB 已发布 skill 的名字。

    会员不一定说得出「MMB」三个字：说「选题一直没反应」也是在说 MMB。名字以问问的路由表为准。
    """
    if inside(cwd, repo) or mentions_mmb(text):
        return True
    folded = text.casefold()
    return any(word in folded for word in mmb_words(repo))


def reminder(repo: Path, payload: dict[str, Any]) -> str:
    """看一眼会员这句话：该提醒就返回提醒的文字，不该就返回空字符串。

    只认跟 MMB 有关的话：在 MMB 目录里说的、提到了 MMB 的，或提到了 MMB 已发布 skill 的名字/触发词的。
    别的话不往下看。判断只凭字眼，会漏也会误判；所以提醒里写明了「会员其实没卡住就不用管」。
    初始化三道闸没走完时，会员亲口说「先不弄了」先记暂缓——拦收尾那一道会放这一轮。
    """
    prompt = payload.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        return ""
    home = Path.home()
    if not setup_complete(home) and POSTPONE.search(prompt):
        setup_postpone(home, prompt)
    if not about_mmb(repo, str(payload.get("cwd") or ""), prompt):
        return ""  # 跟 MMB 无关的对话：不往下看
    if STUCK.search(prompt):
        return STUCK_NOTE
    if PRAISE.search(prompt):
        return PRAISE_NOTE
    return ""


def read_event() -> bytes:
    """读宿主递来的信息。宿主不关标准输入时最多等 INPUT_WAIT_SECONDS 秒。"""
    box: list[bytes] = []
    reader = threading.Thread(target=lambda: box.append(sys.stdin.buffer.read()), daemon=True)
    reader.start()
    reader.join(INPUT_WAIT_SECONDS)
    return box[0] if box else b""


def says_not_done(text: str) -> bool:
    """这段话是不是在说事情没做成。只看 AI 自己说的话——它贴出来的命令输出、代码不算；只看在陈述「现在」的分句。"""
    prose = QUOTED.sub(" ", text)
    now = (clause for clause in CLAUSE.findall(prose) if not any(word in clause for word in ASIDES))
    return any(NOT_DONE.search(clause) for clause in now)


def closing(repo: Path, payload: dict[str, Any]) -> str:
    """Claude Code 在一轮对话结束时递来这一轮最后的一段话：该拦就返回说给 AI 的理由，不该就返回空字符串。

    先拦「初始化三道闸没走完就谎称装好」的收尾：只认跟 MMB 有关的对话；
    会员这一轮亲口说过「先不弄了」（监工在他的消息里亲眼看到并记下）就放这一轮，下一轮照拦。
    再按老规矩拦「像是在说没做成」的收尾。判断只凭字眼，会漏也会误判；所以理由里写明了例外。
    """
    if payload.get("stop_hook_active"):
        return ""  # 这一轮已经因为收尾提醒续跑过：只拦一次，不来回拉锯
    last = payload.get("last_assistant_message")
    if not isinstance(last, str) or not last.strip():
        return ""
    cwd = str(payload.get("cwd") or "")
    home = Path.home()
    if not setup_complete(home):
        if not about_mmb(repo, cwd, last):
            return ""  # 跟 MMB 无关的对话：不拦
        if setup_consume_postpone(home):
            return ""  # 本人亲口说过先不弄：放这一轮（只放一轮），下轮照拦
        return SETUP_STOP_NOTE.format(items="；".join(setup_pending(home)))
    if not about_mmb(repo, cwd, last):
        return ""  # 跟 MMB 无关的对话：不拦
    return STOP_NOTE if says_not_done(last) else ""


def watch(repo: Path, args: list[str]) -> int:
    """`install.py watch` 的全部：AI 软件每收到会员的一句话、新开一次对话、或者一轮对话结束，就调用一次。

    参数怎么写都不管（宿主哪天多递、少递什么也不能出错）。无论发生什么，退出码都是 0、不留任何东西。
    """
    try:
        event = args[args.index("--event") + 1] if "--event" in args else ""
        if event == "start":
            home = Path.home()
            text = update.greet_on_start(home, repo)
            left = setup_pending(home)
            if left:
                text += SETUP_START_NOTE.format(items="；".join(left))
        else:
            payload = json.loads(read_event() or b"{}")
            if not isinstance(payload, dict):
                return 0
            if event == "stop":
                reason = closing(repo, payload)
                if reason:
                    # 拦的法子（Claude Code 的规矩）：退出 0，标准输出上单独一个 JSON 对象
                    verdict = {"decision": "block", "reason": reason}
                    sys.stdout.buffer.write(json.dumps(verdict, ensure_ascii=False).encode("utf-8"))
                return 0
            text = reminder(repo, payload)
        if text:
            sys.stdout.buffer.write(text.encode("utf-8"))
    except Exception:  # noqa: BLE001 —— 监工出了任何错都安静退出，绝不妨碍会员正常对话
        pass
    return 0
