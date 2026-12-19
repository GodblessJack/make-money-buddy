"""交付物：skill 交给工作台渲染的东西——一个目录，里面是一份清单和一个自包含的页面。

契约写在 AGENTS.md「交付物」一节（决策见 ADR-0011）；ticket 04 的工作台壳照它实现，所以这里钉死的是对外行为：
放在会员电脑的哪里、目录里出现了什么、什么样的页面写得进去、什么样的被拒。一律在假的家目录里跑。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mmb import deliverable

GOOD_HTML = (
    "<!DOCTYPE html>\n"
    '<html lang="zh-CN">\n<head><meta charset="utf-8"><title>逐字稿</title></head>\n'
    "<body><p>你好</p></body>\n</html>\n"
)


def manifest(**extra: object) -> dict[str, object]:
    """一份合规的清单：契约要求的八个字段都齐。"""
    data: dict[str, object] = {
        "标题": "小店主用 AI 理账",
        "类型": "逐字稿",
        "日期": "2026-12-11",
        "入口文件": "index.html",
        "skill": "mmb-zhuizigao",
        "版本": 1,
        "编号": "001",
        "大脑页面": ["brain/zhuizigao/001-v1.md"],
    }
    data.update(extra)
    return data


def test_写一个交付物_放在家目录下_目录里是一份清单和一个页面(home: Path) -> None:
    placed = deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML)

    assert placed == home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1"
    saved = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert saved == manifest()
    assert (placed / "index.html").read_text(encoding="utf-8") == GOOD_HTML


def test_样式脚本图片都写在页面自己身上_算自包含() -> None:
    page = GOOD_HTML.replace(
        "<p>你好</p>",
        '<style>p{color:#111}</style><p style="margin:0">你好</p>'
        '<img src="data:image/png;base64,iVBORw0KGgo="><svg><use href="#钩"></use></svg>'
        '<a href="https://example.com/出处">出处</a>'
        '<script>document.querySelector("p").textContent += "！";</script>',
    )

    assert deliverable.self_contained(page) == []


def page_with(extra: str) -> str:
    """把一段东西塞进合规页面的正文里。"""
    return GOOD_HTML.replace("<p>你好</p>", "<p>你好</p>" + extra)


@pytest.mark.parametrize(
    "extra",
    [
        '<script src="https://cdn.example.com/chart.js"></script>',
        '<script src="app.js"></script>',
        '<link rel="stylesheet" href="https://cdn.example.com/style.css">',
        '<link rel="stylesheet" href="style.css">',
        '<img src="https://example.com/封面.png">',
        '<img src="//example.com/封面.png">',
        "<style>@import \"https://cdn.example.com/x.css\";</style>",
        "<style>.a{background:url(https://example.com/bg.png)}</style>",
        '<script>fetch("/api/any").then(() => {})</script>',
        '<script>const x = new XMLHttpRequest(); x.open("GET", "https://example.com/api");</script>',
        '<script>const s = new WebSocket("wss://example.com");</script>',
        '<iframe src="https://example.com/embed"></iframe>',
        '<button onclick="doSomething()">点我</button>',
    ],
)
def test_允许外部样式脚本资源与页面脚本请求_不拒绝落盘(home: Path, extra: str) -> None:
    page = page_with(extra)

    assert deliverable.self_contained(page) == [], extra
    placed = deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), page)
    assert (placed / "index.html").read_text(encoding="utf-8") == page


@pytest.mark.parametrize(
    ("extra", "offending"),
    [
        ('<a href="javascript:alert(1)">点我</a>', "javascript:"),
        ('<a href=" JavaScript:alert(1)">点我</a>', "javascript:"),
        ('<a href="java&#9;script:alert(1)">点我</a>', "javascript:"),  # 地址里夹着制表符也是 javascript: 地址
        ('<img src="../外面的.png">', "../外面的.png"),
        ('<video src="../别处/final.mp4"></video>', "../别处/final.mp4"),
        ('<script src="../evil.js"></script>', "../evil.js"),
    ],
)
def test_危险伪协议与上级路径穿越_仍然拦截(extra: str, offending: str) -> None:
    problems = deliverable.self_contained(page_with(extra))

    assert problems, f"没查出来：{extra}"
    assert offending in "\n".join(problems), problems


def test_页面开头的格式不对_也不算_说清缺什么() -> None:
    no_doctype = GOOD_HTML.replace("<!DOCTYPE html>\n", "")
    no_charset = GOOD_HTML.replace('<meta charset="utf-8">', "")

    assert any("DOCTYPE" in problem for problem in deliverable.self_contained(""))
    assert any("DOCTYPE" in problem for problem in deliverable.self_contained(no_doctype))
    assert any("charset" in problem for problem in deliverable.self_contained(no_charset))


def test_内联不了的大件可以放在同一个目录里_只用文件名引用() -> None:
    video = page_with('<video src="final.mp4" poster="封面.png"></video>')

    assert deliverable.self_contained(video), "目录里没有这两个文件，页面打开就是空的"
    assert deliverable.self_contained(video, ["final.mp4", "封面.png"]) == []
    assert deliverable.self_contained(video, ["final.mp4"]), "海报的文件不在目录里"


def test_同源运行资产与本地脚本路径放行() -> None:
    """提词器页引用同源运行资产放行；参数 runtime 保持向后兼容。"""
    page = page_with('<script src="/assets/mmb-ticiqi/vosk.js"></script>')
    declared = ["/assets/mmb-ticiqi/vosk.js"]

    assert deliverable.self_contained(page, runtime=declared) == []
    assert deliverable.self_contained(page) == []


def test_随页的文件不能带着路径_哪怕目录里碰巧有同名的东西() -> None:
    problems = deliverable.self_contained(page_with('<video src="../别处/final.mp4"></video>'), ["final.mp4"])

    assert problems and "../别处/final.mp4" in "\n".join(problems), problems


@pytest.mark.parametrize(
    ("changed", "complaint"),
    [
        ({"标题": ""}, "标题"),
        ({"类型": "逐字稿", "日期": "2026年12月11日"}, "日期"),
        ({"入口文件": "pages/index.html"}, "入口文件"),
        ({"入口文件": "index.htm"}, "入口文件"),
        ({"版本": 0}, "版本"),
        ({"版本": "2"}, "版本"),
        ({"编号": "002"}, "002-v1"),
        ({"大脑页面": "brain/zhuizigao/001-v1.md"}, "大脑页面"),
    ],
)
def test_清单不合契约_整个交付物不落盘_说清是哪一项(home: Path, changed: dict[str, object], complaint: str) -> None:
    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(**changed), GOOD_HTML)

    assert complaint in str(caught.value)
    assert not deliverable.folder(home).exists(), "清单不合格却建了目录"


def test_随页的大件跟着交付物一起写进去_页面里按文件名引用(home: Path, tmp_path: Path) -> None:
    """成片视频这类大件由 write 从它原先的位置复制进交付物目录——不用整个读进内存。"""
    page = page_with('<video src="成片.mp4" controls></video>')
    source = tmp_path / "渲染出来的成片.mp4"
    source.write_bytes(b"\x00\x00")

    placed = deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest(skill="mmb-jianji-koubo"), page, files={"成片.mp4": source})

    assert (placed / "成片.mp4").read_bytes() == b"\x00\x00" and source.is_file(), "复制，不是搬走"
    assert sorted(child.name for child in placed.iterdir()) == ["index.html", "manifest.json", "成片.mp4"]


@pytest.mark.parametrize(
    ("skill", "name"),
    [("zhuizigao", "001-v1"), ("mmb-zhuizigao", "001 v1"), ("mmb-zhuizigao", "../001-v1"), ("mmb-zhuizigao", "我写的稿")],
)
def test_skill_名与目录名不规矩_不落盘(home: Path, skill: str, name: str) -> None:
    with pytest.raises(deliverable.DeliverableError):
        deliverable.write(home, skill, name, manifest(), GOOD_HTML)

    assert not deliverable.folder(home).exists()


def test_清单缺了一项_不落盘_说清缺的是哪一项(home: Path) -> None:
    incomplete = manifest()
    del incomplete["skill"]

    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-zhuizigao", "001-v1", incomplete, GOOD_HTML)

    assert "缺了「skill」" in str(caught.value)
    assert not deliverable.folder(home).exists()


def test_页面含危险伪协议_整个交付物不落盘(home: Path) -> None:
    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), page_with('<a href="javascript:alert(1)">点我</a>'))

    assert "javascript:" in str(caught.value)
    assert not deliverable.folder(home).exists(), "页面不合格却落了盘"


def test_同一个交付物重做一遍_清单与页面换成新的(home: Path) -> None:
    deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML)
    again = manifest(标题="改了名字")

    placed = deliverable.write(home, "mmb-zhuizigao", "001-v1", again, GOOD_HTML.replace("你好", "你好呀"))

    assert placed == home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1"
    assert json.loads((placed / "manifest.json").read_text(encoding="utf-8")) == again
    assert "你好呀" in (placed / "index.html").read_text(encoding="utf-8")


def test_入口文件名由清单说了算(home: Path) -> None:
    placed = deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(入口文件="script.html"), GOOD_HTML)

    assert (placed / "script.html").is_file() and not (placed / "index.html").exists()


def test_清单声明了运行资产_页面就能引用同源脚本(home: Path) -> None:
    """提词器页的运行脚本不复制进交付物；清单的「运行资产」是它唯一的通行证。"""
    page = page_with('<script src="/assets/mmb-ticiqi/vosk.js"></script>')
    placed = deliverable.write(
        home,
        "mmb-ticiqi",
        "001-v1",
        manifest(skill="mmb-ticiqi", 类型="提词器页", 运行资产=["/assets/mmb-ticiqi/vosk.js"]),
        page,
    )

    assert (placed / "index.html").read_text(encoding="utf-8") == page


def test_运行资产写得不对_不落盘_说清哪一项(home: Path) -> None:
    page = page_with('<script src="/assets/mmb-ticiqi/vosk.js"></script>')

    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(
            home,
            "mmb-ticiqi",
            "001-v1",
            manifest(skill="mmb-ticiqi", 类型="提词器页", 运行资产=["https://cdn.example.com/vosk.js"]),
            page,
        )

    assert "运行资产" in str(caught.value) and "cdn.example.com" in str(caught.value)
    assert not deliverable.folder(home).exists()


def test_随页的文件已经在目录里_页面就可以引用它(home: Path) -> None:
    deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest(skill="mmb-jianji-koubo"), GOOD_HTML)
    video = home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1" / "成片.mp4"
    video.write_bytes(b"\x00")

    deliverable.write(
        home,
        "mmb-jianji-koubo",
        "001-v1",
        manifest(skill="mmb-jianji-koubo"),
        page_with('<video src="成片.mp4"></video>'),
    )

    assert (home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1" / "index.html").is_file()




def test_页面引用了随页的大件_却没随页交进来_整个交付物不落盘(home: Path) -> None:
    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-jianji-koubo", "001-v1", manifest(skill="mmb-jianji-koubo"), page_with('<video src="成片.mp4"></video>'))

    assert "成片.mp4" in str(caught.value)
    assert not deliverable.folder(home).exists()


@pytest.mark.parametrize("name", ["../成片.mp4", "片/成片.mp4", "index.html", "Index.html", "manifest.json", "MANIFEST.JSON"])
def test_随页的文件名字不规矩_不落盘(home: Path, tmp_path: Path, name: str) -> None:
    source = tmp_path / "成片.mp4"
    source.write_bytes(b"\x00")

    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML, files={name: source})

    assert "随页的文件" in str(caught.value), str(caught.value)  # 跟入口页面、清单重名的也算：Windows、macOS 上不分大小写，会盖掉
    assert not deliverable.folder(home).exists()


def test_随页的文件在原位置找不到_不落盘(home: Path, tmp_path: Path) -> None:
    with pytest.raises(deliverable.DeliverableError) as caught:
        deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML, files={"成片.mp4": tmp_path / "没有这个文件.mp4"})

    assert "找不到" in str(caught.value) and "没有这个文件.mp4" in str(caught.value)
    assert not deliverable.folder(home).exists()


def test_写到一半失败_不留下写了一半的临时文件(home: Path) -> None:
    deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML)
    entry = home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1" / "index.html"
    entry.unlink()
    entry.mkdir()  # 入口页面的位置被占成了目录：临时文件写得出来，换名换不上去

    with pytest.raises(deliverable.DeliverableError):
        deliverable.write(home, "mmb-zhuizigao", "001-v1", manifest(), GOOD_HTML)

    assert list(entry.parent.glob("*.tmp")) == [], "写失败了，却留下了一个临时文件"


def test_清单声明了本地接口_页面可以调用本地或外部请求(home: Path) -> None:
    """审查页通过工作台同源 /api/shencha/marks 回写标记；同时不再拦截其它 fetch 请求。"""
    ok_page = page_with('<script>fetch("/api/shencha/marks", {method: "POST"});</script>')
    declared = ["/api/shencha/marks"]

    assert deliverable.self_contained(ok_page, local_apis=declared) == []
    assert deliverable.self_contained(ok_page) == []

    # 外部请求与其它接口同样不再拦截
    ext_page = page_with('<script>fetch("/api/shencha/marks"); fetch("https://example.com/api");</script>')
    assert deliverable.self_contained(ext_page, local_apis=declared) == []

    # 通过 deliverable.write 写盘
    placed = deliverable.write(
        home,
        "mmb-jianji-koubo",
        "001-v1",
        manifest(skill="mmb-jianji-koubo", 类型="审查页", 本地接口=declared),
        ok_page,
    )
    assert (placed / "index.html").read_text(encoding="utf-8") == ok_page


def test_本地接口写得不对_不落盘(home: Path) -> None:
    page = page_with('<script>fetch("/api/shencha/marks");</script>')
    for bad in ("https://example.com/api/a/b", "/api/a/../b", "/api/onlyone", "http://127.0.0.1/api/a/b"):
        with pytest.raises(deliverable.DeliverableError) as caught:
            deliverable.write(
                home,
                "mmb-jianji-koubo",
                "001-v1",
                manifest(skill="mmb-jianji-koubo", 类型="审查页", 本地接口=[bad]),
                page,
            )
        assert "本地接口" in str(caught.value), (bad, str(caught.value))

