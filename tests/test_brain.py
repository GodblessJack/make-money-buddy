"""大脑（mmb/brain.py）的骨架约定：常驻三页 + 本体两页（我的生意 / 我的品味）+ 素材库目录。

只测对外行为：建出来什么目录、什么页面，已有的东西动不动。
"""

from __future__ import annotations

from pathlib import Path

from mmb import brain


def test_建骨架_新增本体两页与素材库目录(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    created = brain.make_skeleton(home)

    root = brain.folder(home)
    assert (root / "shengyi").is_dir(), "shengyi/ 没建"
    assert (root / "pinwei").is_dir(), "pinwei/ 没建"
    assert (root / "sucai").is_dir(), "sucai/ 没建"
    for domain in brain.DOMAINS:
        assert (root / domain).is_dir(), f"{domain}/ 没建"
    # 返回的「新建了哪些」里也如实带上
    assert "shengyi/" in created and "pinwei/" in created and "sucai/" in created

    shengyi = root / "shengyi" / "main.md"
    pinwei = root / "pinwei" / "main.md"
    for page in (shengyi, pinwei):
        assert page.is_file(), f"{page.name} 没建"
        said = page.read_text(encoding="utf-8")
        assert said.startswith("---"), said  # frontmatter 开头
        assert '占位: "是"' in said, said  # 还没有内容时标着占位
        assert "## 时间线" in said, said


def test_我的生意页_骨架字段_全是待确认(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    brain.make_skeleton(home)

    said = (brain.folder(home) / "shengyi" / "main.md").read_text(encoding="utf-8")

    assert "页面" in said and "我的生意" in said, said
    for field in ("卖什么", "怎么交付", "卖给谁", "凭什么由你讲", "最想让观众做的动作", "明确不做", "平台上的红线", "每周能投入的时间"):
        assert f"{field}：" in said, f"我的生意页缺了「{field}」一栏：\n{said}"
    assert "待确认" in said, said  # 骨架是采访从材料里猜出来之后要会员确认的


def test_我的品味页_骨架字段_带允许AI补什么(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    brain.make_skeleton(home)

    said = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")

    assert "我的品味" in said, said
    for field in ("语气", "口头禅", "套话黑名单", "题材禁区", "允许 AI 补什么", "不想显得像谁"):
        assert field in said, f"我的品味页缺了「{field}」一栏：\n{said}"
    assert "口吻特征" in said, said  # 逐字稿统计出来的口吻特征有地方放


def test_已有的大脑补齐新页_会员写过的一个字不动(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    root = brain.folder(home)
    root.mkdir(parents=True)
    (root / "SOUL.md").write_text("# 会员自己写的\n\n一个字不能动。\n", encoding="utf-8")
    shengyi = root / "shengyi" / "main.md"
    shengyi.parent.mkdir(parents=True)
    shengyi.write_text("# 我的生意\n\n会员自己填的。\n", encoding="utf-8")

    brain.make_skeleton(home)

    assert shengyi.read_text(encoding="utf-8") == "# 我的生意\n\n会员自己填的。\n"  # 已有的不盖
    assert (root / "SOUL.md").read_text(encoding="utf-8") == "# 会员自己写的\n\n一个字不能动。\n"
    assert (root / "pinwei" / "main.md").is_file()  # 缺的补上


def test_页面临摹函数_本体两页的单页模板() -> None:
    text = brain.domain_page("shengyi", {"卖什么": "口播课"}, ["2026-12-13 采访：从材料里猜的，待确认。"])

    assert text.startswith("---"), text
    assert "页面" in text and "我的生意" in text, text
    assert "卖什么" in text, text
    assert "## 时间线" in text and "待确认" in text, text

    with_pinwei = brain.domain_page("pinwei", {"语气": "直接"}, [])
    assert "我的品味" in with_pinwei, with_pinwei

    unknown = brain.domain_page("unknown-domain", {}, [])
    assert unknown.startswith("---"), unknown  # 认不出的域也给一个合法页面


def test_纠偏写回_单页更新字段并记时间线(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    brain.make_skeleton(home)

    page = brain.folder(home) / "shengyi" / "main.md"
    written = brain.correct(home, "shengyi", "卖什么", "口播剪辑代做，一条 300 起")

    said = page.read_text(encoding="utf-8")
    assert written == page
    assert "卖什么" in said and "口播剪辑代做" in said, said
    timeline = said.split("## 时间线")[-1]
    assert "纠偏" in timeline and "口播剪辑代做" in timeline, said  # 时间线只追加

    # 再纠偏一次同一个字段：正文换成新的，旧的留在时间线
    brain.correct(home, "shengyi", "卖什么", "口播剪辑代做，一条 500 起")
    said = page.read_text(encoding="utf-8")
    assert "一条 500 起" in said, said
    assert "一条 300 起" in said.split("## 时间线")[-1], said


def test_纠偏写回_品味页_没建的页也能写(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()

    page = brain.correct(home, "pinwei", "语气", "直接、毒舌、不端着")

    said = page.read_text(encoding="utf-8")
    assert "我的品味" in said, said
    assert "直接、毒舌、不端着" in said, said
    assert "## 时间线" in said, said


def test_纠偏写回_认不出的域_说清楚(tmp_path: Path) -> None:
    import pytest

    home = tmp_path / "home"
    home.mkdir()
    brain.make_skeleton(home)

    with pytest.raises(brain.BrainError) as found:
        brain.correct(home, "not-a-domain", "字段", "值")
    assert "not-a-domain" in str(found.value)


def test_口吻特征_写进品味页的口吻特征小节(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    brain.make_skeleton(home)

    brain.write_style(home, {"前三句平均字数": "12.3", "平均句长": "18.6", "高频连接词": "然后、就是、所以说"})

    said = (brain.folder(home) / "pinwei" / "main.md").read_text(encoding="utf-8")
    assert "前三句平均字数" in said and "12.3" in said, said
    assert "高频连接词" in said and "然后、就是、所以说" in said, said
    style = said.split("## 口吻特征")[-1].split("## 时间线")[0]
    assert "还没有" not in style, said  # 口吻特征小节被填上，占位的话没了
    assert "- 高频连接词：然后、就是、所以说" in said, said


def test_口吻特征_从逐字稿统计_前N句与连接词() -> None:
    transcripts = [
        "大家好，我是阿珍。今天讲怎么剪口播。剪口播第一步就是先听一遍。听完了再动手，然后就能下剪了。",
        "这条视频呢，我们说说选题。选题就是选你会讲的。所以说别选那些自己都不信的。",
    ]

    style = brain.analyze_style(transcripts)

    assert style["样本条数"] == "2"
    assert float(style["前三句平均字数"]) > 0
    assert float(style["平均句长"]) > 0
    assert "高频连接词" in style  # 口头禅/连接词统计出来了
    words = style["高频连接词"]
    assert any(word in words for word in ("就是", "然后", "所以说")), words
