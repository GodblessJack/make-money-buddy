"""审查页与内容记录：行的拼法、页面的自包含、交付物的写法、brain/shipin/ 的页面结构。

一律在假的家目录里跑，不碰真实的 ~/.mmb；不发网络请求。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from copy_guard import assert_copy_clean, visible_text

from mmb import brain, deliverable, edl, shencha, shipin

KEEPS = [(0.0, 2.0), (4.6, 8.0)]
REMOVED = [
    {"from": 4.0, "to": 4.5, "kind": "重复", "text": "我们能把"},
    {"from": 8.0, "to": 10.0, "kind": "长停顿", "text": ""},
]
SEGMENTS = [
    [edl.Word(0.0, 1.0, "今天聊"), edl.Word(1.0, 2.0, "进货账")],
    [edl.Word(4.0, 4.5, "我们能把"), edl.Word(5.0, 6.0, "账理好")],
]


def test_行_留着的能定位_剪掉的划线带原因_不带字的删除也占一行() -> None:
    page_rows = shencha.rows(SEGMENTS, KEEPS, REMOVED, 1.0)

    assert [(row.kept, row.text) for row in page_rows] == [
        (True, "今天聊进货账"),
        (False, "我们能把"),
        (True, "账理好"),
        (False, "（长停顿，2.0 秒）"),
    ]
    kept = page_rows[0]
    assert kept.out == pytest.approx(0.5)  # 第一个词的中间落进成片的位置
    removed = page_rows[1]
    assert removed.kind == "重复" and removed.out is None
    wordless = page_rows[3]
    assert wordless.kind == "长停顿"  # 停顿里没有词，照剪辑表也摆给会员看


def _render(tmp_path: Path) -> str:
    page_rows = shencha.rows(SEGMENTS, KEEPS, REMOVED, 1.0)
    return shencha.render(
        title="《进货账》剪口播审查",
        serial="001",
        version=1,
        source_name=str(tmp_path / "口播.mp4"),
        source_duration=10.0,
        cut_duration=7.5,
        removed_summary=["重复 1 段共 0.5 秒"],
        page_rows=page_rows,
        project=tmp_path / "口播_剪辑",
        script=tmp_path / "repo" / "scripts" / "jianji.py",
    )


def test_页面_自包含_视频走同目录的大件(tmp_path: Path) -> None:
    html = _render(tmp_path)

    assert deliverable.self_contained(html, ["成片.mp4", "index.html"], local_apis=shencha.LOCAL_APIS) == []
    assert '<video controls preload="metadata" src="成片.mp4"></video>' in html
    assert "<del>我们能把</del>" in html  # 剪掉的段落划线标出
    assert 'data-t="0.5"' in html  # 留着的行带着成片时间（点行定位靠它）
    assert 'class="w" data-from="0.0" data-to="1.0"' in html  # 词级时间戳（划词标错靠它）
    assert "该剪没剪" in html and "别剪这段" in html and "复制回改指令" in html
    assert "提交给 AI 补剪" not in html and "/api/shencha/marks" not in html
    assert "复制回改指令" in html
    assert "amend" in html  # 回改指令对应剪辑表的修改命令


def test_页面_转写与路径里的每一个字都转义过(tmp_path: Path) -> None:
    nasty = shencha.rows(
        [[edl.Word(0.0, 1.0, '<script>alert("x")</script>')]],
        [(0.0, 2.0)],
        [],
        1.0,
    )
    html = shencha.render(
        title='<img src="x">',
        serial="001",
        version=1,
        source_name="素材",
        source_duration=2.0,
        cut_duration=2.0,
        removed_summary=[],
        page_rows=nasty,
        project=tmp_path / "工程",
        script=tmp_path / "s.py",
    )

    assert "<script>alert" not in html
    assert "&lt;script&gt;" in html
    assert '<img src="x">' not in html
    assert deliverable.self_contained(html, ["成片.mp4", "index.html"], local_apis=shencha.LOCAL_APIS) == []


def _write(home: Path, tmp_path: Path, version_note: str = "") -> tuple[Path, str, int]:
    cut = tmp_path / "cut.mp4"
    cut.write_bytes(b"fake video bytes")
    return shencha.write(
        home,
        project=tmp_path / "口播_剪辑",
        script=tmp_path / "scripts" / "jianji.py",
        title="《进货账》剪口播审查",
        source_name=str(tmp_path / "口播.mp4"),
        source_duration=10.0,
        cut_duration=7.5,
        removed_summary=["重复 1 段共 0.5 秒"],
        page_rows=shencha.rows(SEGMENTS, KEEPS, REMOVED, 1.0),
        cut_file=cut,
        brain_pages=None,
        qa_note=version_note,
    )


def test_写成交付物_成片随页进目录_同一个工程再写是下一版(home: Path, tmp_path: Path) -> None:
    placed, serial, version = _write(home, tmp_path)

    assert (serial, version) == ("001", 1)
    assert placed == home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1"
    assert (placed / "index.html").is_file() and (placed / "成片.mp4").read_bytes() == b"fake video bytes"
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["类型"] == "审查页" and manifest["编号"] == "001" and manifest["版本"] == 1
    assert manifest["大脑页面"] == ["brain/shipin/001.md"]
    assert manifest["工程"] == str(tmp_path / "口播_剪辑")

    again, serial2, version2 = _write(home, tmp_path)  # 重剪后再出：同一编号下一版，旧的一版不动
    assert (serial2, version2) == ("001", 2)
    assert (home / ".mmb" / "deliverables" / "mmb-jianji-koubo" / "001-v1" / "index.html").is_file()
    assert again.name == "001-v2"


def test_内容记录_建起来_字段照设计稿_问问读得到阶段(home: Path) -> None:
    brain.make_skeleton(home)
    path = shipin.create(
        home,
        serial="001",
        title="进货账口播",
        platform="抖音",
        stage="剪辑",
        video="deliverables/mmb-jianji-koubo/001-v1/成片.mp4",
        timeline="2026-12-12 剪口播：剪完《进货账口播》，审查页第 1 版。",
    )

    assert path == home / ".mmb" / "brain" / "shipin" / "001.md"
    assert brain.read_field(path, "阶段") == "剪辑"  # 问问读的就是这个字段
    assert brain.read_field(path, "标题") == "进货账口播"
    assert brain.read_field(path, "平台") == "抖音"
    assert brain.read_field(path, "发布链接") == ""
    assert brain.read_field(path, "成片") == "deliverables/mmb-jianji-koubo/001-v1/成片.mp4"
    assert brain.read_field(path, "关联逐字稿") == ""

    shipin.update(path, {"成片": "deliverables/mmb-jianji-koubo/001-v2/成片.mp4"}, "2026-12-12 剪口播：重剪，审查页第 2 版。")
    assert brain.read_field(path, "成片") == "deliverables/mmb-jianji-koubo/001-v2/成片.mp4"
    text = path.read_text(encoding="utf-8")
    assert text.count("剪口播：") == 2  # 时间线只追加
    assert shipin.next_serial(home) == "002"


def test_内容记录_阶段不在六格里_不建(home: Path) -> None:
    brain.make_skeleton(home)
    with pytest.raises(shipin.ShipinError, match="六格"):
        shipin.create(home, serial="001", title="t", platform="抖音", stage="随便", video="v", timeline="x")


def test_内容记录_同一编号已经在了_不覆盖(home: Path) -> None:
    brain.make_skeleton(home)
    shipin.create(home, serial="001", title="第一条", platform="抖音", stage="剪辑", video="v", timeline="x")
    with pytest.raises(shipin.ShipinError, match="已经在了"):
        shipin.create(home, serial="001", title="另一条", platform="抖音", stage="剪辑", video="v", timeline="x")


def test_审查页_音频模式_对比统计筛选栏_原片片段试听(home: Path, tmp_path: Path) -> None:
    """只有纯音频预览时就能出音频版审查页，带顶部对比统计、三种视图筛选，以及被剪行的原片试听音频。"""
    cut_audio = tmp_path / "cut-audio.m4a"
    cut_audio.write_bytes(b"fake cut audio")
    src_audio = tmp_path / "source-audio.m4a"
    src_audio.write_bytes(b"fake source audio")
    page_rows = shencha.rows(SEGMENTS, KEEPS, REMOVED, 1.0)

    placed, serial, version = shencha.write(
        home,
        project=tmp_path / "口播_剪辑",
        script=tmp_path / "scripts" / "jianji.py",
        title="《进货账》剪口播审查",
        source_name=str(tmp_path / "口播.mp4"),
        source_duration=10.0,
        cut_duration=7.5,
        removed_summary=["重复 1 段共 0.5 秒", "长停顿 1 段共 2.0 秒"],
        page_rows=page_rows,
        cut_file=cut_audio,
        brain_pages=None,
        qa_note="音频快审通过",
        media_mode="audio",
        source_audio=src_audio,
    )

    assert (serial, version) == ("001", 1)
    assert (placed / "剪后音频.m4a").read_bytes() == b"fake cut audio"
    assert (placed / "原片音频.m4a").read_bytes() == b"fake source audio"
    assert not (placed / "成片.mp4").exists()
    html = (placed / "index.html").read_text(encoding="utf-8")
    assert '<audio controls preload="metadata" src="剪后音频.m4a"></audio>' in html
    assert 'src="原片音频.m4a"' in html
    assert "全部对比" in html and "只看保留" in html and "只看已剪" in html
    assert "共剪掉 2 处" in html and "2.5 秒" in html
    assert "试听原片" in html
    manifest = json.loads((placed / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["模式"] == "音频"
    assert manifest["本地接口"] == []



def test_审查页新视觉_共享设计系统自包含_可见文字通过文案守卫(tmp_path: Path) -> None:
    html = _render(tmp_path)
    text = visible_text(html)
    assert_copy_clean(text, "审查页")
    for wanted in ("#4E6A1C", "#E8B02E", "#F4EFDF", "Smiley Sans", "data:font/woff2;base64,", "dlv-bar", "Make Money Buddy"):
        assert wanted in html, wanted
    assert "#0969da" not in html and "#1f2328" not in html
    assert "离线" not in html and "页面" not in html
    assert deliverable.self_contained(html, ["成片.mp4", "index.html"], local_apis=shencha.LOCAL_APIS) == []
