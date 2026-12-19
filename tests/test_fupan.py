"""复盘（会员交付通道）：会员给的后台截图或表格，得到复盘报告页。

只测对外行为——启动脚本的输出、大脑里内容记录的时间线、交付物目录里出现了什么。
一律在假的家目录里跑：绝不碰真实的 ~/.mmb、~/.claude；测试不发网络请求
（启动脚本开头的「顺手查更新」照老规矩封住）。

截图用合成的 1×1 PNG（不含任何真实人物），表格用合成的小 CSV/TSV。
"""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, deliverable

SCRIPT = REPO_ROOT / "skills" / "fupan" / "mmb-fupan" / "scripts" / "fupan.py"
WENWEN_SCRIPT = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "scripts" / "wenwen.py"
SKILL = "mmb-fupan"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables"
REPORT_DELIVERABLES = DELIVERABLES / "mmb-baogao"

# 合成的 1×1 PNG：只有文件头与一个像素，不含任何真实人物。
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)

REPORT = """# 《小店主用 AI 对进货账》复盘

## 数据概览

<!-- report:metrics -->
| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 首日播放 | 1,200 | 来源：首日.csv 第 2 行 |
| 三日播放 | 5,600 | 来源：首日.csv 第 3 行 |

## 首日/三日对比

- 三日播放是首日的 4.7 倍。来源：首日.csv 第 2、3 行
- 完播率从 21% 回到 34%。来源：三日.csv 第 2 行

## 人群

- 女性占 78%，25–34 岁最多。来源：人群截图.png

## 高频评论

- 「怎么收费」出现 12 次，其次是「能不能代做」。来源：评论截图.png

## 调整建议

- 下一条开头先回答价格，再讲怎么省时间。来源：高频评论
- 封面大字写「一张进货单」，跟这条最受欢迎的钩子对齐。来源：首日.csv 第 2 行
"""


@pytest.fixture
def fupan(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的复盘启动脚本。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")  # 封住 git 的网络传输
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()  # 今天查过更新了：启动脚本不会去问 GitHub

    def run(*args: str, cwd: Path | None = None) -> RunResult:
        return run_python(SCRIPT, *args, cwd=cwd or REPO_ROOT)

    return run


def initialized(home: Path, stage: str = "剪辑") -> Path:
    """造一个已经初始化过的大脑：账号档案与一条内容记录。"""
    root = home / BRAIN
    brain.make_skeleton(home)
    user = root / "USER.md"
    brain.write(user, brain.set_field(user.read_text(encoding="utf-8"), "初始化", "已完成"))
    (root / "zhanghao").mkdir(exist_ok=True)
    (root / "zhanghao" / "main.md").write_text(
        '---\n页面: "账号档案"\n平台: "抖音"\n品牌名: "阿珍"\n定位: "帮小店主用 AI 省时间"\n更新: "2026-12-12"\n---\n\n'
        "# 账号档案\n\n## 档案\n\n- 主做小店主能用上的 AI 工具。\n\n## 时间线\n\n- 2026-12-12 初始化。\n",
        encoding="utf-8",
    )
    (root / "shipin").mkdir(exist_ok=True)
    (root / "shipin" / "001.md").write_text(
        '---\n页面: "内容记录"\n标题: "小店主用 AI 对进货账"\n平台: "抖音"\n发布链接: ""\n'
        '日期: "2026-12-10"\n更新: "2026-12-10"\n阶段: "'
        + stage
        + '"\n关联逐字稿: ""\n成片: ""\n封面: ""\n文案: ""\n---\n\n'
        "# 内容记录：小店主用 AI 对进货账\n\n## 关联\n\n- 逐字稿：（未关联）\n\n"
        "## 数据\n\n- （复盘往里写：首日、三日……）\n\n## 时间线\n\n- 2026-12-10 剪辑：剪完了。\n",
        encoding="utf-8",
    )
    return root


def table(path: Path, rows: list[list[str]], headers: list[str] | None = None) -> Path:
    """写一张合成的小表格（CSV）。"""
    lines = [",".join(headers or ["日期", "指标", "数值", "口径"])]
    lines += [",".join(row) for row in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def data_file(path: Path, points: list[dict[str, object]]) -> Path:
    path.write_text(json.dumps({"数据点": points}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def png(path: Path) -> Path:
    path.write_bytes(PNG)
    return path


def record(home: Path) -> Path:
    return home / BRAIN / "shipin" / "001.md"


# ---- 不带参数：摆出内容记录与输入方式 ----


def test_大脑还没初始化_如实说_请会员先运行采访_且不写任何东西(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    result = fupan()

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
    assert not (home / BRAIN / "shipin").exists(), "复盘不替会员建大脑——初始化是采访的事"
    assert not (home / DELIVERABLES).exists(), "还没初始化就不该生成报告"


def test_已初始化_摆出内容记录_两种输入与内容记录编号(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home)

    result = fupan()

    assert result.code == 0, result.output
    assert "001" in result.output and "小店主用 AI 对进货账" in result.output, result.output
    assert "剪辑" in result.output, result.output
    assert "CSV" in result.output and "截图" in result.output, result.output
    assert "--记录" in result.output and "--报告" in result.output, result.output


# ---- 验收：表格与截图 → 复盘报告页 ----


def test_表格_csv_保存_数据点追加进时间线_阶段推进到复盘_报告进工作台(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(
        tmp_path / "首日.csv",
        [
            ["2026-12-11", "播放量", "1200", "作品列表里的播放量"],
            ["2026-12-11", "完播率", "21%", "后台数据页的完播率"],
        ],
    )
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert result.code == 0, result.output
    page = record(home)
    text = page.read_text(encoding="utf-8")
    assert brain.read_field(page, "阶段") == "复盘"
    assert "2026-10-10 剪辑：剪完了" not in text  # 旧的时间线只追加，不改
    assert "2026-12-10 剪辑：剪完了" in text
    assert "数据点 2026-12-11（来源：首日.csv）播放量 1200（口径：作品列表里的播放量）" in text
    assert "数据点 2026-12-11（来源：首日.csv）完播率 21%（口径：后台数据页的完播率）" in text
    assert "阶段从「剪辑」推进到「复盘」" in text
    assert any("复盘" in entry and "001" in entry for entry in brain.recent_log_entries(home))
    manifest_path = home / REPORT_DELIVERABLES / "001-v1" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["类型"] == "报告"
    assert manifest["skill"] == "mmb-baogao"
    assert "brain/shipin/001.md" in manifest["大脑页面"]
    html = (home / REPORT_DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert deliverable.self_contained(html) == [], deliverable.self_contained(html)
    assert "首日/三日对比" in html and "女性占 78%" in html and "怎么收费" in html
    assert "报告" in result.output, result.output


def test_内容记录带_BOM_照样读得出来_存回去不带_BOM(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    """会员用记事本存过的页面可能带 UTF-8 BOM：不能因此报「这一页被改坏了」。"""
    initialized(home)
    page = record(home)
    page.write_bytes(b"\xef\xbb\xbf" + page.read_bytes())
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表里的播放量"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert result.code == 0, result.output
    assert brain.read_field(page, "阶段") == "复盘"
    assert not page.read_bytes().startswith(b"\xef\xbb\xbf"), "MMB 写出来的页面不带 BOM"


def test_截图_校验文件并把路径摆给_agent_亲眼看(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    shot = png(tmp_path / "人群截图.png")

    result = fupan("--图片", str(shot))

    assert result.code == 0, result.output
    assert "人群截图.png" in result.output or str(shot) in result.output, result.output
    assert "看图" in result.output or "亲眼看" in result.output, result.output
    assert "数据" in result.output and "--save" in result.output, result.output


def test_截图与_json_保存_来源记进时间线_原图不复制进大脑(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    shot = png(tmp_path / "评论截图.png")
    source = data_file(
        tmp_path / "数据.json",
        [
            {"日期": "2026-12-11", "来源": "评论截图.png", "指标": "评论数", "数值": "86", "口径": "评论区总数"},
        ],
    )
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--save", str(source), "--记录", "001", "--图片", str(shot), "--报告", str(report))

    assert result.code == 0, result.output
    text = record(home).read_text(encoding="utf-8")
    assert "数据点 2026-12-11（来源：评论截图.png）评论数 86（口径：评论区总数）" in text
    assert "看过的截图：评论截图.png" in text
    assert not (home / BRAIN / "shipin" / "评论截图.png").exists(), "原图不复制进大脑"


def test_tsv_与来源列_照每一行认来源(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = tmp_path / "导出.tsv"
    source.write_text(
        "日期\t指标\t数值\t来源\t口径\n2026-12-11\t播放量\t1200\t首日截图.png\t作品列表\n",
        encoding="utf-8",
    )
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert result.code == 0, result.output
    assert "（来源：首日截图.png）播放量 1200" in record(home).read_text(encoding="utf-8")


# ---- 只追加、只前进 ----


def test_阶段只前进_已经是复盘就不重复推进(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, stage="复盘")
    source = table(tmp_path / "三日.csv", [["2026-12-13", "播放量", "5600", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert result.code == 0, result.output
    page = record(home)
    assert brain.read_field(page, "阶段") == "复盘"
    text = page.read_text(encoding="utf-8")
    assert "推进到「复盘」" not in text
    assert "数据点 2026-12-13（来源：三日.csv）播放量 5600" in text


def test_数据点只追加_重复运行不重复追加_旧条目一个字不动(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")
    assert fupan("--save", str(source), "--记录", "001", "--报告", str(report)).code == 0
    before = record(home).read_text(encoding="utf-8")

    again = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert again.code == 0, again.output
    after = record(home).read_text(encoding="utf-8")
    assert before.split("## 时间线")[0] == after.split("## 时间线")[0]
    assert after.count("数据点 2026-12-11（来源：首日.csv）播放量 1200") == 1
    assert "这次没有新的数据点" in again.output, again.output


def test_换一天再运行_同样的数据点也不重复追加(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    """去重看的是数据点本身（日期/来源/指标/数值/口径），不是「哪天追加的」。"""
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")
    assert fupan("--save", str(source), "--记录", "001", "--报告", str(report)).code == 0
    page = record(home)
    text = page.read_text(encoding="utf-8")
    page.write_text(text.replace(f"{brain.today()} 复盘：数据点", "2026-01-01 复盘：数据点"), encoding="utf-8")

    again = fupan("--save", str(source), "--记录", "001", "--报告", str(report))

    assert again.code == 0, again.output
    assert "这次没有新的数据点" in again.output, again.output
    assert page.read_text(encoding="utf-8").count("数据点 2026-12-11（来源：首日.csv）播放量 1200") == 1


# ---- 校验的拒绝路径 ----


def test_check_只核对不写_说清数据点_阶段与报告(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan("--check", str(source), "--记录", "001", "--报告", str(report))

    assert result.code == 0, result.output
    assert "核对通过" in result.output and "播放量 1200" in result.output, result.output
    assert "推进到「复盘」" in result.output, result.output
    assert "五节与证据来源都齐了" in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")  # 时间线还是原样
    assert brain.read_field(record(home), "阶段") == "剪辑"
    assert not (home / REPORT_DELIVERABLES).exists()


def test_xlsx_读不了_说清另存为_csv(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = tmp_path / "后台导出.xlsx"
    source.write_bytes(b"PK\x03\x04 xlsx")

    result = fupan("--save", str(source), "--记录", "001")

    assert result.code == 1, result.output
    assert "xlsx" in result.output and "CSV" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert brain.read_field(record(home), "阶段") == "剪辑"


def test_表格缺列_说清缺了哪一列(home: Path, fupan: Callable[..., RunResult], tmp_path: Path) -> None:
    initialized(home)
    source = table(tmp_path / "缺列.csv", [["2026-12-11", "播放量"]], headers=["日期", "指标"])

    result = fupan("--save", str(source), "--记录", "001")

    assert result.code == 1, result.output
    assert "数值" in result.output and "日期、指标、数值" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_表格日期不对_说清第几行该怎么写(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "日期不对.csv", [["首日", "播放量", "1200", "作品列表"]])

    result = fupan("--save", str(source), "--记录", "001")

    assert result.code == 1, result.output
    assert "第 2 行" in result.output and "首日" in result.output and "2026-12-11" in result.output, result.output


def test_json_缺字段与不认识字段_都说清楚(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    missing = data_file(
        tmp_path / "缺口径.json",
        [{"日期": "2026-12-11", "来源": "首日.png", "指标": "播放量", "数值": "1200"}],
    )
    unknown = data_file(
        tmp_path / "写错.json",
        [{"日期": "2026-12-11", "来源": "首日.png", "指标名": "播放量", "数值": "1200", "口径": "作品列表"}],
    )
    array = tmp_path / "数组.json"
    array.write_text(
        json.dumps([{"日期": "2026-12-11", "来源": "首日.png", "指标": "播放量", "数值": "1200", "口径": "作品列表"}], ensure_ascii=False),
        encoding="utf-8",
    )

    for source, wanted in ((missing, "口径"), (unknown, "不认识的项"), (array, "对象")):
        result = fupan("--save", str(source), "--记录", "001")
        assert result.code == 1, result.output
        assert wanted in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert brain.read_field(record(home), "阶段") == "剪辑"


def test_报告缺小节或缺证据来源_拒绝并且不写数据(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    missing_section = tmp_path / "缺节.md"
    missing_section.write_text(REPORT.replace("## 人群", "## 人群画像"), encoding="utf-8")
    no_evidence = tmp_path / "缺证据.md"
    no_evidence.write_text(
        REPORT.replace("- 女性占 78%，25–34 岁最多。来源：人群截图.png", "- 女性占 78%，25–34 岁最多。"),
        encoding="utf-8",
    )
    one_unsourced = tmp_path / "有一条没来源.md"
    one_unsourced.write_text(
        REPORT.replace(
            "- 女性占 78%，25–34 岁最多。来源：人群截图.png",
            "- 女性占 78%，25–34 岁最多。来源：人群截图.png\n- 年轻妈妈更爱看。",
        ),
        encoding="utf-8",
    )

    for report, wanted in ((missing_section, "人群"), (no_evidence, "证据来源"), (one_unsourced, "有一条结论")):
        result = fupan("--save", str(source), "--记录", "001", "--报告", str(report))
        assert result.code == 1, result.output
        assert wanted in result.output, result.output
        assert "Traceback" not in result.output, result.output
        assert brain.read_field(record(home), "阶段") == "剪辑"
    assert not (home / REPORT_DELIVERABLES).exists()


def test_内容记录不存在_说清先列出来或新建一条(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])

    result = fupan("--save", str(source), "--记录", "999")

    assert result.code == 1, result.output
    assert "999" in result.output and "--新建" in result.output, result.output


def test_新建内容记录_再追加数据点(home: Path, fupan: Callable[..., RunResult], tmp_path: Path) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")

    result = fupan(
        "--save", str(source), "--新建", "会员自己发的下一条", "--平台", "抖音", "--报告", str(report)
    )

    assert result.code == 0, result.output
    page = home / BRAIN / "shipin" / "002.md"
    assert page.is_file()
    assert brain.read_field(page, "标题") == "会员自己发的下一条"
    assert brain.read_field(page, "阶段") == "复盘"
    assert "数据点 2026-12-11（来源：首日.csv）播放量 1200" in page.read_text(encoding="utf-8")


def test_没给报告_数据照样追加_并提示补上报告(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])

    result = fupan("--save", str(source), "--记录", "001")

    assert result.code == 0, result.output
    assert "数据点" in record(home).read_text(encoding="utf-8")
    assert "--报告" in result.output and "报告" in result.output, result.output
    assert not (home / REPORT_DELIVERABLES).exists()


def test_不是图片的_png_拒绝(home: Path, fupan: Callable[..., RunResult], tmp_path: Path) -> None:
    initialized(home)
    fake = tmp_path / "假的.png"
    fake.write_text("这不是图片", encoding="utf-8")

    result = fupan("--图片", str(fake))

    assert result.code == 1, result.output
    assert "不是一张" in result.output or "对不上" in result.output, result.output
    assert "Traceback" not in result.output, result.output


# ---- 跟其它 skill 的接缝 ----


def test_问问读得到复盘阶段(home: Path, fupan: Callable[..., RunResult], tmp_path: Path) -> None:
    initialized(home)
    source = table(tmp_path / "首日.csv", [["2026-12-11", "播放量", "1200", "作品列表"]])
    report = tmp_path / "报告.md"
    report.write_text(REPORT, encoding="utf-8")
    assert fupan("--save", str(source), "--记录", "001", "--报告", str(report)).code == 0

    result = run_python(WENWEN_SCRIPT, cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "shipin/001.md" in result.output and "复盘" in result.output, result.output


def test_写错参数_提示是中文的_不甩_traceback(home: Path, fupan: Callable[..., RunResult]) -> None:
    initialized(home)

    result = fupan("--乱来")

    assert result.code == 2, result.output
    assert "不认识" in result.output or "参数" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_链接进宿主之后_它的启动脚本找得到这份仓库(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home)
    entry = home / ".claude" / "skills" / "mmb-fupan"
    entry.parent.mkdir(parents=True)
    from helpers import make_link

    make_link(REPO_ROOT / "skills" / "fupan" / "mmb-fupan", entry)

    result = run_python(entry / "scripts" / "fupan.py", cwd=REPO_ROOT)

    assert result.code == 0, result.output
    assert "小店主用 AI 对进货账" in result.output, result.output
