"""大脑记录浏览：只读扫描 ~/.mmb/brain/ 下各域的页面，渲染列表与详情的自包含 HTML。

测试只调纯函数与渲染结果：假的家目录里造大脑页面，绝不联网、绝不写真实家目录。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from mmb import brainview


def put_page(root: Path, domain: str, name: str, text: str) -> Path:
    """在假的大脑里写出一页。"""
    folder = root / domain
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


SAMPLE = """---
页面: "逐字稿"
稿号: "001"
版本: "2"
标题: "进货账"
阶段: "草稿"
平台: "抖音"
日期: "2026-12-11"
标签: "开店、进货"
---

# 逐字稿：进货账

第 2 版 · 草稿 · 2026-12-11。

## 正文

第一段话。
第二段话。

## 时间线

- 2026-12-10 逐字稿：写了第 1 版（草稿）。
- 2026-12-11 逐字稿：写了第 2 版（草稿）。
"""


def test_域的显示名映射_已知的用中文名_没列出的原样显示() -> None:
    assert brainview.DOMAIN_NAMES["shipin"] == "我的视频"
    assert brainview.DOMAIN_NAMES["duibiao"] == "对标库"
    assert brainview.DOMAIN_NAMES["zhanghao"] == "账号档案"
    assert brainview.DOMAIN_NAMES["shengyi"] == "我的生意"
    assert brainview.DOMAIN_NAMES["pinwei"] == "我的品味"
    assert brainview.DOMAIN_NAMES["huaxiang"] == "会员画像"
    assert brainview.DOMAIN_NAMES["xuanti"] == "选题"
    assert brainview.DOMAIN_NAMES["zhuizigao"] == "逐字稿"
    assert brainview.DOMAIN_NAMES["ziliao"] == "飞书资料"
    assert brainview.DOMAIN_NAMES["sucai"] == "视频素材"
    assert brainview.DOMAIN_NAMES["rizhi"] == "工作日志"
    assert brainview.DOMAIN_NAMES["fankui"] == "反馈记录"
    assert brainview.domain_label("log") == "工作日志"
    assert brainview.domain_label("meiyoude") == "meiyoude"  # 没列出的原样显示，不漏


def test_扫描各域_只列有markdown页面的目录_按显示名排序(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhuizigao", "001-v1.md", SAMPLE)
    put_page(root, "shipin", "2026-12-10-进货账.md", "# 我的视频\n\n一条。\n")
    (root / "fankui").mkdir(parents=True)  # 空目录不列出
    (root / "ziliao").mkdir(parents=True)
    (root / "ziliao" / "说明.txt").write_text("不是 md", encoding="utf-8")  # 没有 md 的目录不列出

    domains = brainview.scan_domains(home)

    assert [one["目录"] for one in domains] == ["shipin", "zhuizigao"]
    assert domains[0]["名称"] == "我的视频" and domains[0]["条数"] == 1
    assert domains[1]["名称"] == "逐字稿" and domains[1]["条数"] == 1


def test_大脑还不存在时_扫描返回空列表(home: Path) -> None:
    assert brainview.scan_domains(home) == []


def test_列出某域的页面_读出常见字段与摘要(home: Path) -> None:
    root = brainview.brain_root(home)
    older = put_page(root, "zhuizigao", "001-v1.md", SAMPLE.replace("版本: \"2\"", "版本: \"1\""))
    put_page(root, "zhuizigao", "001-v2.md", SAMPLE)
    note = put_page(root, "zhuizigao", "杂记.md", "# 没有字段的一页\n\n就一句话。\n")
    # 修改时间是列表排序的依据：钉死它，排序才测得准
    import os

    os.utime(older, (1000000000, 1000000000))
    os.utime(note, (1000000000, 1000000000))  # 与 v1 同一时间：平手时按文件名排，稳定

    pages = brainview.list_pages(home, "zhuizigao")

    assert [one["文件"] for one in pages] == ["001-v2.md", "001-v1.md", "杂记.md"]  # 新的（修改时间）在前
    first = pages[0]
    assert first["标题"] == "进货账"
    assert first["状态"] == "草稿"
    assert first["平台"] == "抖音"
    assert first["日期"] == "2026-12-11"
    assert first["标签"] == "开店、进货"
    assert "第一段话" in first["摘要"] and "时间线" not in first["摘要"]
    assert first["地址"] == "/brain/page/zhuizigao/001-v2.md"
    last = pages[-1]
    assert last["标题"] == "没有字段的一页"  # 没字段时从正文的第一个标题取
    assert last["状态"] == "" and last["摘要"] == "就一句话。"


def test_未知域_列出来也是空的(home: Path) -> None:
    assert brainview.list_pages(home, "meiyoude") == []


def test_域的名字不合规矩_直接拒绝(home: Path) -> None:
    for bad in ("..", "a/b", "a\\b", "", ".", "zhuizigao/../brain"):
        with pytest.raises(brainview.BrainViewError):
            brainview.list_pages(home, bad)


def test_读详情_防路径穿越_只认大脑里的md文件(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhuizigao", "001-v1.md", SAMPLE)

    page = brainview.read_page(home, "zhuizigao", "001-v1.md")
    assert page["标题"] == "进货账"
    assert page["字段"]["稿号"] == "001" and page["字段"]["阶段"] == "草稿"
    assert "第一段话" in page["正文"]
    assert page["时间线"] == ["2026-12-10 逐字稿：写了第 1 版（草稿）。", "2026-12-11 逐字稿：写了第 2 版（草稿）。"]

    for evil in ("../USER.md", "..%2FUSER.md", "/etc/passwd", "a/../../b.md", "001-v1.txt", "001-v1.md/x"):
        with pytest.raises(brainview.BrainViewError):
            brainview.read_page(home, "zhuizigao", evil)
    with pytest.raises(brainview.BrainViewError):  # 域的名字不合规矩
        brainview.read_page(home, "..", "001-v1.md")
    with pytest.raises(brainview.BrainViewError):  # 文件不存在
        brainview.read_page(home, "zhuizigao", "999-v1.md")


def test_详情页_时间线不进正文_没有时间线时是空列表(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "shipin", "一条.md", "# 我的视频\n\n正文。\n")

    page = brainview.read_page(home, "shipin", "一条.md")

    assert page["时间线"] == [] and "正文" in page["正文"]


def test_列表页渲染_自包含且转义(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "shipin", "坏标题.md", SAMPLE.replace("进货账", '<script>alert("x")</script>'))

    html = brainview.render_list(home, "shipin")

    assert html.startswith("<!DOCTYPE html>") and '<meta charset="utf-8">' in html
    assert '<script>alert("x")</script>' not in html  # 标题被转义，不会当成脚本执行
    assert "&lt;script&gt;" in html
    assert "我的视频" in html and "/brain/page/shipin/" in html
    assert "fetch(" not in html.replace("/api/", "")  # 列表页自己不发请求（跳转走 <a>）


def test_列表页渲染_搜索筛选排序的脚本全部内联(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhuizigao", "001-v1.md", SAMPLE)

    html = brainview.render_list(home, "zhuizigao")

    assert "http://" not in html and "https://" not in html and "src=" not in html
    assert "草稿" in html  # 筛选用的状态值摆进了页面


def test_详情页渲染_自包含_字段卡片与时间线_全部转义(home: Path) -> None:
    root = brainview.brain_root(home)
    evil = SAMPLE.replace("第一段话", '<img src=x onerror="alert(1)">\n第一段话')
    put_page(root, "zhuizigao", "001-v2.md", evil)

    html = brainview.render_page(home, "zhuizigao", "001-v2.md")

    assert html.startswith("<!DOCTYPE html>")
    assert 'onerror="alert(1)"' not in html  # 正文里的 HTML 被转义，不会执行
    assert "&lt;img" in html
    assert "稿号" in html and "001" in html  # 顶部字段卡片
    assert "时间线" in html and "2026-12-11 逐字稿" in html  # 时间线区块
    assert "返回" in html and "/brain/list/zhuizigao" in html  # 返回列表按钮
    assert "http://" not in html and "https://" not in html


def test_详情页渲染_markdown正文排出结构(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhuizigao", "001-v2.md", SAMPLE)

    html = brainview.render_page(home, "zhuizigao", "001-v2.md")

    assert "<h1" in html and "逐字稿：进货账" in html  # 一级标题
    assert "<h2" in html and "正文" in html  # 小节标题
    assert "<p>" in html and "第一段话" in html  # 段落


def test_详情页渲染_读不了的页报中文错(home: Path) -> None:
    with pytest.raises(brainview.BrainViewError) as caught:
        brainview.render_page(home, "zhuizigao", "999-v1.md")
    assert "找不到" in str(caught.value) or "没有" in str(caught.value)


def test_符号链接逃逸被拒绝(home: Path, tmp_path: Path) -> None:
    root = brainview.brain_root(home)
    folder = root / "zhuizigao"
    folder.mkdir(parents=True)
    outside = tmp_path / "secret.md"
    outside.write_text("# 秘密\n", encoding="utf-8")
    link = folder / "偷看.md"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("这台机器建不了符号链接")

    with pytest.raises(brainview.BrainViewError):
        brainview.read_page(home, "zhuizigao", "偷看.md")
    # 指到外面的那一页也不列出来；指到大脑里面的照常列
    put_page(root, "zhuizigao", "正常.md", "# 正常\n")
    inside_link = folder / "别名.md"
    inside_link.symlink_to(folder / "正常.md")
    assert [one["文件"] for one in brainview.list_pages(home, "zhuizigao")] == ["别名.md", "正常.md"]
    assert brainview.read_page(home, "zhuizigao", "别名.md")["标题"] == "正常"


def test_隐藏件_大写后缀_带怪字符的名字_不列也点不开(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "shipin", "正常.md", "# 正常\n")
    put_page(root, "shipin", ".隐藏.md", "# 隐藏\n")
    put_page(root, "shipin", "大写.MD", "# 大写\n")
    (root / "shipin" / ".回收站").mkdir()
    put_page(root, "shipin", ".回收站/删掉的.md", "# 删掉\n")

    assert [one["文件"] for one in brainview.list_pages(home, "shipin")] == ["正常.md"]
    for bad in (".隐藏.md", "大写.MD", ".回收站/删掉的.md", "a\\b.md", "c:盘符.md", "x\x00y.md", "/etc/passwd", "a//b.md"):
        with pytest.raises(brainview.BrainViewError):
            brainview.read_page(home, "shipin", bad)


def test_约定的域之外_带空格括号的目录_照样列出点得开_不漏(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "我的笔记 (旧)", "一条.md", "# 一条\n")

    domains = brainview.scan_domains(home)

    assert domains == [{"目录": "我的笔记 (旧)", "名称": "我的笔记 (旧)", "条数": 1}]  # 没有中文名映射：原样显示
    page = brainview.read_page(home, "我的笔记 (旧)", "一条.md")
    assert page["标题"] == "一条"


def test_状态码分类_名字不规矩是400_想往外跑是403_没有这一页是404(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhuizigao", "001-v1.md", SAMPLE)

    with pytest.raises(brainview.BadName):
        brainview.render_list(home, "../zhuizigao")
    with pytest.raises(brainview.NotFound):
        brainview.render_list(home, "meiyoude")
    with pytest.raises(brainview.Forbidden):
        brainview.read_page(home, "zhuizigao", "../../USER.md")
    with pytest.raises(brainview.NotFound):
        brainview.read_page(home, "zhuizigao", "999-v1.md")


def test_菜单数据_各域名称与条数(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "duibiao", "账号-老王.md", "# 对标账号\n\n老王。\n")
    put_page(root, "duibiao", "视频-一条.md", "# 对标视频\n\n一条。\n")

    menu = brainview.menu_data(home)

    assert menu == [{"目录": "duibiao", "名称": "对标库", "条数": 2}]


def test_域排序_我的视频与对标库排最前(home: Path) -> None:
    root = brainview.brain_root(home)
    put_page(root, "zhanghao", "main.md", "# 账号\n")
    put_page(root, "duibiao", "老王.md", "# 对标\n")
    put_page(root, "shipin", "001.md", "# 视频\n")

    domains = brainview.scan_domains(home)

    assert [one["目录"] for one in domains] == ["shipin", "duibiao", "zhanghao"]


def test_子目录页面_列表地址与详情读取一致(home: Path) -> None:
    root = brainview.brain_root(home)
    nested = root / "duibiao" / "账号" / "老王.md"
    nested.parent.mkdir(parents=True)
    nested.write_text('---\n标题: "开店老王"\n平台: "抖音"\n---\n\n# 开店老王\n\n拆解要点。\n', encoding="utf-8")

    pages = brainview.list_pages(home, "duibiao")

    assert len(pages) == 1
    assert pages[0]["文件"] == "账号/老王.md"
    assert pages[0]["地址"].startswith("/brain/page/duibiao/")
    detail = brainview.read_page(home, "duibiao", "账号/老王.md")
    assert detail["标题"] == "开店老王" and "拆解要点" in detail["正文"]

