"""飞书资料读取：会员发来飞书文档链接，MMB 经飞书官方的 lark CLI 读进来，存进大脑的资料页。

只测对外行为——采访启动脚本的输出与退出码、假家目录里 brain/ziliao/ 下的文件内容。一律离线：
lark-cli 用 PATH 上一个假的（Python 脚本），绝不调用这台电脑上真装着的那个；测试前先把「今天查过更新」
的记录写好、封住 git 的网络传输。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest

from helpers import REPO_ROOT, RunResult, fake_lark, lark_ok, no_lark, run_python, write_lark_replies

SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-caifang" / "scripts" / "caifang.py"
BRAIN = Path(".mmb") / "brain"
ZILIAO = BRAIN / "ziliao"

# 假的飞书租户与几份文档的 token（都是 20–30 位的字母数字，跟真 token 一个样子）。
HOST = "mmbtest.feishu.cn"
DOCX_TOKEN = "Q4grwLw0BoxGzEdvlwkcXUb5nf"
DOCX = f"https://{HOST}/docx/{DOCX_TOKEN}"
WIKI_TOKEN = "A1b2C3d4E5f6G7h8I9j0KlMnOp"
WIKI = f"https://{HOST}/wiki/{WIKI_TOKEN}"
DOCS_TOKEN = "doccn0123456789abcdefghij"
DOCS = f"https://{HOST}/docs/{DOCS_TOKEN}"
BARE = "Zx9Yv8Wu7Ts6Rq5Po4Nm3LkJiH"  # 会员直接发来的一个文档 token

# 照 lark CLI 真实返回的样子抄的一份正文：标题标签、callout 标签、标题井号、图片链接都有。
REAL_CONTENT = (
    '<title>野蛮姐｜官网首页图文方案（简版）</title>\n\n<callout emoji="🌿">\n**简版原则**：一屏说清是谁、做什么、能帮谁。\n</callout>\n\n'
    "# 首页设计长图\n\n![首页长图](https://feishu.cn/file/abc123)\n"
)


def today() -> str:
    return datetime.now().strftime("%Y-%m-%d")


class Lark:
    """测试里的「这台电脑上的 lark-cli」：一个假的，放在 PATH 最前面。"""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.replies: dict[str, object] = {}

    def answers(self, doc: str, reply: object) -> None:
        """让假的 lark-cli 对这一份 --doc 回这段东西。"""
        self.replies[doc] = reply
        write_lark_replies(self.folder, self.replies)


@pytest.fixture
def lark(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Lark:
    return Lark(fake_lark(tmp_path / "假的lark-cli", monkeypatch))


@pytest.fixture
def caifang(home: Path, lark: Lark, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的采访启动脚本；PATH 上永远先是一个假的 lark-cli。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def test_回答里夹着飞书文档链接_读进来_存成资料页_说清读到了哪份_约多少字_存在哪(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(DOCX, lark_ok("<title>小店主的一周排期</title>\n\n周一拍口播\n周二剪片\n", "docx-001"))

    result = caifang("feishu", f"素材都在这份文档里：{DOCX} 你看看")

    assert result.code == 0, result.output
    assert "小店主的一周排期" in result.output and "约 9 字" in result.output, result.output
    assert f"ziliao/飞书-文档-{DOCX_TOKEN}.md" in result.output, result.output
    assert "Traceback" not in result.output, result.output

    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    assert sorted(path.name for path in (home / ZILIAO).glob("*.md")) == [page.name], "一份文档一页"
    text = page.read_text(encoding="utf-8")
    assert (
        f'---\n页面: "资料"\n来源: "飞书"\n标题: "小店主的一周排期"\n链接: "{DOCX}"\n类型: "文档"\n'
        f'版本: "123"\n取回日期: "{today()}"\n文档ID: "docx-001"\n---\n'
    ) in text, text
    assert "<title>小店主的一周排期</title>\n\n周一拍口播\n周二剪片\n" in text, text  # 正文是飞书给的 markdown，原样
    timeline = text.split("## 时间线")[-1]
    assert timeline.strip() == f"- {today()} 采访：经 lark CLI 取回飞书文档，约 9 字。", timeline


def test_同一份文档再读一次_更新正文和字段_时间线只追加_不另起页(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(DOCX, lark_ok("<title>小店主的一周排期</title>\n\n周一拍口播\n周二剪片\n", "docx-001", revision_id=1))
    assert caifang("feishu", DOCX).code == 0
    lark.answers(DOCX, lark_ok("<title>小店主的一周排期（改）</title>\n\n周一拍口播\n周二剪片\n周三发出去\n", "docx-001", revision_id=2))

    again = caifang("feishu", DOCX)

    assert again.code == 0, again.output
    assert "（更新）" in again.output and "（新建）" not in again.output, again.output
    assert "约 14 字" in again.output, again.output
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    assert [path.name for path in (home / ZILIAO).glob("*.md")] == [page.name], "同一份文档不另起页"
    text = page.read_text(encoding="utf-8")
    assert '标题: "小店主的一周排期（改）"\n链接: "' + DOCX + '"\n类型: "文档"\n版本: "2"\n' in text, text
    assert "# 资料：小店主的一周排期（改）" in text and "小店主的一周排期</title>" not in text, text  # 标题跟着文档改
    assert "<title>小店主的一周排期（改）</title>\n\n周一拍口播\n周二剪片\n周三发出去\n" in text, text  # 正文换成新的，原样
    timeline = text.split("## 时间线")[-1].strip().splitlines()
    assert timeline == [
        f"- {today()} 采访：经 lark CLI 取回飞书文档，约 9 字。",
        f"- {today()} 采访：经 lark CLI 取回飞书文档，约 14 字。",
    ], timeline  # 只追加：原来那一行还在


def test_飞书文档里自带一个时间线小节_页面的时间线认最底下那一个_正文原样不动(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    """正文是原样存的飞书 markdown，里面什么都可能有：文档自己的「## 时间线」小节不能被塞进 MMB 的记录。"""
    first = "<title>项目计划</title>\n\n## 时间线\n\n- 三月开工\n\n## 预算\n\n一万块\n"
    lark.answers(DOCX, lark_ok(first, "docx-001", revision_id=1))
    assert caifang("feishu", DOCX).code == 0
    second = first + "\n## 风险\n\n没风险\n"
    lark.answers(DOCX, lark_ok(second, "docx-001", revision_id=2))

    again = caifang("feishu", DOCX)

    assert again.code == 0, again.output
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    text = page.read_text(encoding="utf-8")
    assert second.rstrip() + "\n\n## 时间线\n\n" in text, text  # 正文原样，MMB 的记录没塞进文档自己的小节
    entries = text.rsplit("## 时间线", 1)[-1].strip().splitlines()
    assert entries == [
        f"- {today()} 采访：经 lark CLI 取回飞书文档，约 12 字。",
        f"- {today()} 采访：经 lark CLI 取回飞书文档，约 17 字。",
    ], entries  # 数的是字：标题的井号、列表的横线这些排版记号不算


def test_知识库链接与旧版文档链接_各存一页_正文里的飞书标签和图片链接原样保留_查询参数不落盘(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(WIKI, lark_ok(REAL_CONTENT, "docx-002", revision_id=7))
    old = f"https://{HOST}/docs/{DOCS_TOKEN}"
    lark.answers(old, lark_ok("<title>旧版的说明</title>\n\n老文档\n", DOCS_TOKEN))

    result = caifang("feishu", f"方案在 {WIKI}?from=from_copylink 这一份里；旧版的说明在 {old} 也看一下")

    assert result.code == 0, result.output
    assert "野蛮姐｜官网首页图文方案（简版）" in result.output and "约 30 字" in result.output, result.output
    assert "飞书知识库页面" in result.output and "飞书旧版文档" in result.output, result.output
    pages = {path.name: path.read_text(encoding="utf-8") for path in (home / ZILIAO).glob("*.md")}
    assert sorted(pages) == [f"飞书-旧版文档-{DOCS_TOKEN}.md", f"飞书-知识库-{WIKI_TOKEN}.md"], sorted(pages)
    wiki_page = pages[f"飞书-知识库-{WIKI_TOKEN}.md"]
    assert f'链接: "{WIKI}"\n类型: "知识库"\n版本: "7"\n' in wiki_page, wiki_page  # 版本是飞书给的 revision_id
    assert REAL_CONTENT.rstrip() in wiki_page, wiki_page  # 正文原样：callout 标签、图片链接都没动
    assert '类型: "旧版文档"' in pages[f"飞书-旧版文档-{DOCS_TOKEN}.md"]
    for page in (home / BRAIN).rglob("*.md"):
        assert "from_copylink" not in page.read_text(encoding="utf-8"), page  # 查询参数不落盘


def test_整个参数就是一个文档_token_也认_在一段话里的裸_token_不猜(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(BARE, lark_ok("<title>只给了 token 的文档</title>\n\n正文\n", "docx-003"))

    result = caifang("feishu", f"  {BARE}\n")

    assert result.code == 0, result.output
    assert "只给了 token 的文档" in result.output, result.output
    page = home / ZILIAO / f"飞书-文档-{BARE}.md"
    text = page.read_text(encoding="utf-8")
    assert f'链接: "{BARE}"\n类型: "文档"' in text, text

    guess = caifang("feishu", f"我的文档 token 是 {BARE} 你看着办")

    assert guess.code == 0, guess.output  # 没找到链接不报错，但也什么都不读
    assert "没找到飞书链接" in guess.output, guess.output
    assert [path.name for path in (home / ZILIAO).glob("*.md")] == [page.name]


def test_飞书的三个域名都认_带不带协议都认(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    links = (
        "https://a.feishu.cn/docx/AAAAAAAAAAAAAAAAAAAAAAAA",
        "b.feishu.com/docx/BBBBBBBBBBBBBBBBBBBBBBBB",  # 不带协议
        "https://c.larksuite.com/docx/CCCCCCCCCCCCCCCCCCCCCCCC",
    )
    for link in links:
        lark.answers(link if link.startswith("http") else "https://" + link, lark_ok("<title>域名测试</title>\n\n正文\n", "x"))

    result = caifang("feishu", "、".join(links))

    assert result.code == 0, result.output
    assert [path.name for path in sorted((home / ZILIAO).glob("*.md"))] == [
        "飞书-文档-AAAAAAAAAAAAAAAAAAAAAAAA.md",
        "飞书-文档-BBBBBBBBBBBBBBBBBBBBBBBB.md",
        "飞书-文档-CCCCCCCCCCCCCCCCCCCCCCCC.md",
    ]


# ---- 读不了的时候：如实说清原因，飞书给的说明原样转给会员 ----

NOT_LOGGED_IN: dict[str, object] = {
    "ok": False,
    "identity": "user",
    "error": {
        "type": "auth",
        "code": 99901663,
        "message": "Not logged in. Run `lark-cli auth login` to authenticate first.",
        "troubleshooter": "排查建议查看(Troubleshooting suggestions): https://open.feishu.cn/search?keyword=99901663",
    },
}


@pytest.mark.parametrize(
    "reply, said",
    (
        (None, "Invalid document_id or document not found. Verify the document_id exists and accessible."),  # 文档不存在（没登记过的）
        (NOT_LOGGED_IN, "Not logged in. Run `lark-cli auth login` to authenticate first."),  # 没登录
    ),
)
def test_飞书不让读_把它给的说明原样转给会员_退出码是_1_什么都没存(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, reply: object, said: str
) -> None:
    if reply is not None:
        lark.answers(DOCX, reply)

    result = caifang("feishu", f"素材在 {DOCX}")

    assert result.code == 1, result.output
    assert "飞书没让读这份文档，下面是飞书给的说明：" in result.output, result.output
    assert said in result.output, result.output  # 飞书自己的话，一个字不改
    assert "排查建议查看(Troubleshooting suggestions): https://open.feishu.cn/search?" in result.output, result.output
    assert "原样转告" in result.output, result.output  # 提醒 AI：别替飞书编一套怎么办
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md")) if (home / ZILIAO).is_dir() else True, "没读到就不存"
    assert not (home / BRAIN / "log").exists() or not list((home / BRAIN / "log").glob("*.md")), "一份都没读到：工作日志不记"


def test_飞书只给了错误码没给说明_也如实说_不自己编原因(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, {"ok": False, "error": {"type": "api", "subtype": "forbidden", "code": 1770032}})

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "飞书没有说明原因（错误类型：api，代码：1770032）" in result.output, result.output


def test_说明写在错误输出_退出码也不是_0_照样以_json_里的_ok_为准(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, monkeypatch: pytest.MonkeyPatch
) -> None:
    """lark-cli 1.0.98 的说明写的是：出错时说明写到错误输出、退出码不是 0；交接时实测到的却是退出码 0、写在标准输出。两种都得认。"""
    monkeypatch.setenv("MMB_FAKE_LARK_MODE", "stderr")
    lark.answers(WIKI, lark_ok("<title>退出码不是 0 也读得到</title>\n\n正文\n", "w1"))

    read = caifang("feishu", WIKI)
    missing = caifang("feishu", DOCX)

    assert read.code == 0 and "退出码不是 0 也读得到" in read.output, read.output  # ok 是 true 就算读到，不看退出码
    assert missing.code == 1, missing.output
    assert "Invalid document_id or document not found." in missing.output, missing.output  # 说明在错误输出里也原样带给会员
    assert "Traceback" not in missing.output, missing.output


def test_这台电脑没装_lark_cli_说清是怎么回事_给出官方入口与安装命令_什么都没存(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gates_done: None
) -> None:
    no_lark(tmp_path / "空目录", monkeypatch)  # PATH 上一个 lark-cli 都没有（这台电脑上真装着的那个也挡在外面）
    lark.answers(DOCX, lark_ok("<title>装了才读得到</title>\n\n正文\n", "d1"))

    result = caifang("feishu", f"素材在 {DOCX}")

    assert result.code == 1, result.output
    assert "这台电脑还没装飞书的命令行工具" in result.output and "lark CLI" in result.output, result.output
    assert "https://github.com/larksuite/cli" in result.output, result.output  # 官方入口
    assert "npx @larksuite/cli@latest install" in result.output and "Node.js" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md")), "工具不在就不会去读，什么都没存"


def test_等飞书返回等到头了_如实说等了多少秒_不把会员一直卡着(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, monkeypatch: pytest.MonkeyPatch
) -> None:
    """默认等 60 秒；测试里用环境变量把等待调成 2 秒（假的 lark-cli 要 6 秒后才回话），不然这条测试要白等一分钟。"""
    monkeypatch.setenv("MMB_FAKE_LARK_MODE", "hang")
    monkeypatch.setenv("MMB_FAKE_LARK_HANG", "6")
    monkeypatch.setenv("MMB_LARK_TIMEOUT", "2")
    lark.answers(DOCX, lark_ok("<title>等不到的文档</title>\n\n正文\n", "d1"))

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "等飞书返回等了 2 秒没等到" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md")), "没等到就不存"


def test_lark_cli_回的不是_json_如实说看不懂_只附上头几百个字(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MMB_FAKE_LARK_MODE", "garbage")
    monkeypatch.setenv("MMB_FAKE_LARK_SAYS", "开头的一句话。" + "中间一大段看不懂的话。" * 60 + "结尾的一句话。")

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "飞书的工具回了一段看不懂的内容" in result.output, result.output
    assert "开头的一句话。" in result.output and "…（已截短）" in result.output, result.output
    assert "结尾的一句话。" not in result.output, result.output  # 只附上头几百个字
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md"))


# ---- 认得出来、但现在读不了的：表格 / 多维表格 / 妙记；短链不展开 ----


def test_表格_多维表格_妙记的链接_认得出来_如实说这一类现在只会读文档_不去读(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gates_done: None
) -> None:
    no_lark(tmp_path / "空目录", monkeypatch)  # 连工具都不给它：这几类本来就不该去调 lark-cli
    said = (
        "数据在 https://mmbtest.feishu.cn/sheets/SHTcnAAAAAAAAAAAAAAAAAAAA 里，"
        "客户表在 https://mmbtest.feishu.cn/base/BAScnBBBBBBBBBBBBBBBBBBBB，"
        "会议记录在 https://mmbtest.feishu.cn/minutes/obcnCCCCCCCCCCCCCC"
    )

    result = caifang("feishu", said)

    assert result.code == 1, result.output
    assert "这次认出 3 处：读到了 0 处，没读到 3 处" in result.output, result.output
    for kind in ("表格", "多维表格", "妙记"):
        assert f"飞书{kind}的链接：这一类现在只会读文档" in result.output, (kind, result.output)
    assert "还没装" not in result.output, result.output  # 跟装没装工具无关：这几类是现在不读
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md"))


def test_认不出的飞书链接_可能是短链_不展开_请会员发完整链接(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    result = caifang("feishu", "文档在这 https://feishu.cn/short/ZxcvBnm1k2J3h4 看一下")

    assert result.code == 1, result.output
    assert "MMB 认不出这个飞书链接是哪一类" in result.output, result.output
    assert "https://feishu.cn/short/ZxcvBnm1k2J3h4" in result.output, result.output  # 把认不出的那个链接原样指给会员
    assert "MMB 不展开短链" in result.output and "完整链接" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert not list((home / ZILIAO).glob("*.md"))


def test_没找到飞书链接时_什么都没读_说清认得哪些样子(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    result = caifang("feishu", "素材在桌面的「口播素材」文件夹里，官网是 https://www.feishu.cn/ 这个不算")

    assert result.code == 0, result.output  # 没有可读的东西，不算出错
    assert "没找到飞书链接" in result.output, result.output
    assert "/docx/" in result.output and "/docs/" in result.output and "/wiki/" in result.output, result.output
    assert "短链" in result.output and "表格" in result.output, result.output
    assert not (home / ZILIAO).exists() or not list((home / ZILIAO).glob("*.md"))


def test_别处的网址里带着_feishu_cn_字样的_不当成飞书文档(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    """只认飞书自己的域名：别处的地址里哪怕写着 feishu.cn/docx/…，也不是会员的飞书文档，绝不拿去读。"""
    impostors = (
        "https://evil.example.com/feishu.cn/docx/Q4grwLw0BoxGzEdvlwkcXUb5nf",
        "https://tenant.feishu.cn.evil.example/docx/Q4grwLw0BoxGzEdvlwkcXUb5nf",
        "https://notfeishu.cn/docx/Q4grwLw0BoxGzEdvlwkcXUb5nf",
    )

    result = caifang("feishu", " ".join(impostors))

    assert "没找到飞书链接" in result.output, result.output
    assert not (home / ZILIAO).exists() or not list((home / ZILIAO).glob("*.md"))


def test_一段话里有好几处_读到的和没读到的逐条摆出来(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(WIKI, lark_ok("<title>读得到的那份</title>\n\n正文\n", "w1"))

    result = caifang("feishu", f"先看 {WIKI}，再看 {DOCX}，数据在 https://{HOST}/sheets/SHTcnAAAAAAAAAAAAAAAAAAAA")

    assert result.code == 1, result.output
    assert "这次认出 3 处：读到了 1 处，没读到 2 处" in result.output, result.output
    read, missed = result.output.split("没读到：", 1)
    assert "《读得到的那份》" in read and "读得到的那份" not in missed, result.output  # 读到的归读到的
    assert "Invalid document_id or document not found." in missed, result.output  # 没读到的逐条说原因
    assert "飞书表格的链接：这一类现在只会读文档" in missed, result.output
    assert [path.name for path in (home / ZILIAO).glob("*.md")] == [f"飞书-知识库-{WIKI_TOKEN}.md"]


# ---- 一键同步：把读过的飞书资料全部重读一遍 ----


def read_two(caifang: Callable[..., RunResult], lark: Lark) -> None:
    """先读进来两份飞书资料：一份文档、一份知识库页面。"""
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第一版\n", "d1"))
    lark.answers(WIKI, lark_ok("<title>乙页面</title>\n\n第一版\n", "w1"))
    result = caifang("feishu", f"{DOCX} 和 {WIKI}")
    assert result.code == 0, result.output


def test_同步_把读过的飞书资料全部重读_更新内容与时间线_不另起页(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    read_two(caifang, lark)
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第二版\n", "d1", revision_id=2))
    lark.answers(WIKI, lark_ok("<title>乙页面</title>\n\n第二版\n", "w1", revision_id=5))

    result = caifang("feishu", "--sync")

    assert result.code == 0, result.output
    assert "把读过的飞书资料重读了一遍。共 2 份：更新了 2 份" in result.output, result.output
    pages = {path.name: path.read_text(encoding="utf-8") for path in (home / ZILIAO).glob("*.md")}
    assert sorted(pages) == [f"飞书-文档-{DOCX_TOKEN}.md", f"飞书-知识库-{WIKI_TOKEN}.md"], "同步不另起页"
    for name, version in ((f"飞书-文档-{DOCX_TOKEN}.md", "2"), (f"飞书-知识库-{WIKI_TOKEN}.md", "5")):
        text = pages[name]
        assert "第二版" in text and "第一版</title>" not in text, text  # 正文换成新的
        assert f'版本: "{version}"' in text, text
        entries = text.split("## 时间线")[-1].strip().splitlines()
        assert len(entries) == 2 and "第一版" not in "".join(entries), entries  # 时间线只追加


def test_同步里有没读到的_说清是哪份_为什么_退出码是_1(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    read_two(caifang, lark)
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第二版\n", "d1"))
    del lark.replies[WIKI]
    write_lark_replies(lark.folder, lark.replies)  # 知识库那份现在读不了了（删掉了、没权限……）

    result = caifang("feishu", "--sync")

    assert result.code == 1, result.output
    assert "共 2 份：更新了 1 份，没读到 1 份" in result.output, result.output
    assert "《乙页面》" in result.output and f"ziliao/飞书-知识库-{WIKI_TOKEN}.md" in result.output, result.output  # 认出是哪份
    assert "Invalid document_id or document not found." in result.output, result.output  # 原因原样
    text = (home / ZILIAO / f"飞书-知识库-{WIKI_TOKEN}.md").read_text(encoding="utf-8")
    assert "第一版" in text, "没读到的那一份原样留着，不动它"


def test_同步时还没有读过飞书资料_如实说没什么可重读的(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("feishu", "--sync")

    assert result.code == 0, result.output
    assert "还没有读过的飞书资料" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_同步不碰资料目录里会员自己的页面_只重读来源是飞书的(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    read_two(caifang, lark)
    mine = home / ZILIAO / "我自己的笔记.md"
    mine.write_text("# 我自己的笔记\n\n不是飞书读进来的。\n", encoding="utf-8")

    result = caifang("feishu", "--sync")

    assert result.code == 0, result.output
    assert "共 2 份" in result.output, result.output  # 会员自己的那一页不算
    assert mine.read_text(encoding="utf-8") == "# 我自己的笔记\n\n不是飞书读进来的。\n"


def test_同一份文档里会员在页面别处写的东西_重读时不动(
    home: Path, caifang: Callable[..., RunResult], lark: Lark
) -> None:
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第一版\n", "d1"))
    assert caifang("feishu", DOCX).code == 0
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    page.write_text(page.read_text(encoding="utf-8") + "\n## 我的笔记\n\n这条我下周用，别删。\n", encoding="utf-8")
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第二版\n", "d1"))

    again = caifang("feishu", DOCX)

    assert again.code == 0, again.output
    text = page.read_text(encoding="utf-8")
    assert "## 我的笔记\n\n这条我下周用，别删。" in text, text  # 会员写的原样留着
    assert "第二版" in text, text
    entries = text.rsplit("## 时间线", 1)[-1].split("## 我的笔记")[0].strip().splitlines()
    assert len(entries) == 2, entries  # 时间线仍然只追加，加在会员的笔记前面


def test_会员在正文前面加的笔记_重读时也原样留着(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第一版\n", "d1"))
    assert caifang("feishu", DOCX).code == 0
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    page.write_text(
        page.read_text(encoding="utf-8").replace("\n## 正文\n", "\n## 我想留一句\n\n这条别删。\n\n## 正文\n", 1),
        encoding="utf-8",
    )
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n第二版\n", "d1"))

    again = caifang("feishu", DOCX)

    assert again.code == 0, again.output
    text = page.read_text(encoding="utf-8")
    assert "## 我想留一句\n\n这条别删。" in text and "第二版" in text, text  # 正文外的笔记留着，正文换成新的


# ---- 工作日志：读到、重读都如实留一条 ----


def test_读进来之后工作日志里留一条_按月一页(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n正文\n", "d1"))

    assert caifang("feishu", DOCX).code == 0

    log = home / BRAIN / "log" / f"{today()[:7]}.md"
    said = log.read_text(encoding="utf-8")
    assert "采访" in said and "读进来 1 份飞书资料：《甲文档》" in said.split("## 时间线")[-1], said


def test_一份都没读到_工作日志不记(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("feishu", DOCX)  # 没登记过：读不到

    assert result.code == 1, result.output
    assert not (home / BRAIN / "log").exists() or not list((home / BRAIN / "log").glob("*.md"))


# ---- 用法写错了、工具回的形状不对、页面被改过：都说中文，不甩 traceback ----


def test_feishu_后面没跟东西_用中文说清该怎么写(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("feishu")

    assert result.code == 1, result.output
    assert "后面要跟飞书链接或一段话" in result.output and "python3 caifang.py feishu" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_feishu_sync_后面又跟了链接_说清是两种用法(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("feishu", "--sync", DOCX)

    assert result.code == 1, result.output
    assert "--sync" in result.output and "不用再跟链接" in result.output, result.output


def test_feishu_跟别的选项混用_说清它只管读飞书资料(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("feishu", "--answer", "随便")

    assert result.code == 1, result.output
    assert "只管读飞书资料" in result.output, result.output


def test_忘写_feishu_只写_sync_不悄悄开始采访_说清该怎么写(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("--sync")

    assert result.code == 1, result.output
    assert "feishu --sync" in result.output, result.output
    assert "第一次" not in result.output and "第 1 问" not in result.output, result.output  # 没有顺手开始初始化


def test_认不出的子命令_用中文提示(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    result = caifang("随便写点什么")

    assert result.code == 2, result.output
    assert "没有「随便写点什么」这个用法" in result.output and "feishu" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_没有标题标签的文档_叫未命名文档(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, lark_ok("没有标题标签的正文\n", "d1"))

    result = caifang("feishu", DOCX)

    assert result.code == 0, result.output
    assert "《未命名文档》" in result.output, result.output
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    assert '标题: "未命名文档"' in page.read_text(encoding="utf-8")


def test_标题里什么字符都有_frontmatter_还是合法的_YAML(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    import yaml

    title = '讲 "AI: 怎么帮" 小老板 # 赚钱 \\ 也发 https://example.com/a?b=1'
    lark.answers(DOCX, lark_ok(f"<title>{title}</title>\n\n正文\n", "d1"))

    assert caifang("feishu", DOCX).code == 0

    lines = (home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md").read_text(encoding="utf-8").splitlines()
    closing = lines.index("---", 1)
    fields = yaml.safe_load("\n".join(lines[1:closing]))
    assert fields["标题"] == title, fields
    assert fields["页面"] == "资料" and fields["来源"] == "飞书"


def test_标准输出只有空白_真说明在错误输出里_也附给会员(
    home: Path, caifang: Callable[..., RunResult], lark: Lark, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MMB_FAKE_LARK_MODE", "blank-stdout")
    monkeypatch.setenv("MMB_FAKE_LARK_SAYS", "真正的说明在错误输出里。")

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "看不懂的内容" in result.output and "真正的说明在错误输出里。" in result.output, result.output
    assert "什么都没回" not in result.output, result.output


def test_没给版本号时_版本留空_不编一个(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, {"ok": True, "data": {"document": {"content": "<title>没有版本</title>\n\n正文\n", "document_id": "d1"}}})

    result = caifang("feishu", DOCX)

    assert result.code == 0, result.output
    page = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    assert '版本: ""\n' in page.read_text(encoding="utf-8")


def test_说读到了但回的内容里没有正文_如实说看不懂(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    lark.answers(DOCX, {"ok": True, "data": {"document": {"document_id": "d1"}}})

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "看不懂的内容" in result.output and "没有正文" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_资料目录里已经有一页同名的_但不是飞书读进来的_不动它(home: Path, caifang: Callable[..., RunResult], lark: Lark) -> None:
    mine = home / ZILIAO / f"飞书-文档-{DOCX_TOKEN}.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("# 我自己写的\n\n不是飞书读进来的。\n", encoding="utf-8")
    lark.answers(DOCX, lark_ok("<title>甲文档</title>\n\n正文\n", "d1"))

    result = caifang("feishu", DOCX)

    assert result.code == 1, result.output
    assert "不是从飞书读进来的资料" in result.output and "没有动它" in result.output, result.output
    assert mine.read_text(encoding="utf-8") == "# 我自己写的\n\n不是飞书读进来的。\n"
