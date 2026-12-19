"""复盘的第二条通道：授权读取（抖音官方 CLI 主力，小红书 / 视频号浏览器只读补充）。

只测对外行为——启动脚本的输出、大脑里内容记录的时间线、交付物目录里出现了什么。
一律在假的家目录里跑；CLI 用假的可执行夹具（Python 脚本，输出固定 JSON），不联网、不碰真实账号。
Playwright 只打开本机 file:// 夹具；没装 Playwright 或没有浏览器时跳过那一条。
"""

from __future__ import annotations

import importlib
import json
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, shouquan
from mmb.shipin import DataPoint

SCRIPT = REPO_ROOT / "skills" / "fupan" / "mmb-fupan" / "scripts" / "fupan.py"
SKILL = REPO_ROOT / "skills" / "fupan" / "mmb-fupan"
BRAIN = Path(".mmb") / "brain"
DELIVERABLES = Path(".mmb") / "deliverables"
REPORT_DELIVERABLES = DELIVERABLES / "mmb-baogao"

# 假 CLI：把调用记进 calls.log，按 auth status / 其它命令读两份固定的 JSON。
FAKE_CLI = """\
import json, pathlib, sys

here = pathlib.Path(__file__).resolve().parent
with (here / "calls.log").open("a", encoding="utf-8") as handle:
    handle.write(" ".join(sys.argv[1:]) + "\\n")
crash = here / "crash.txt"
if crash.is_file():
    # Windows GBK/cp1252 控制台下写中文会炸编码；直接按 UTF-8 写字节，MMB 那边也按 UTF-8 读。
    sys.stderr.buffer.write(crash.read_text(encoding="utf-8").encode("utf-8"))
    sys.stderr.buffer.flush()
    raise SystemExit(1)
name = "status.json" if sys.argv[1:3] == ["auth", "status"] else "list.json"
sys.stdout.buffer.write(
    (json.dumps(json.loads((here / name).read_text(encoding="utf-8")), ensure_ascii=False) + "\\n").encode("utf-8")
)
sys.stdout.buffer.flush()
"""

STATUS_OK = {"ok": True, "data": {"logged_in": True}}
LIST_OK = {
    "ok": True,
    "data": {
        "item_list": [
            {
                "item_id": "7001000000000000001",
                "title": "小店主用 AI 对进货账",
                "create_time": 1765300000000,
                "statistics": {
                    "play_count": 1200,
                    "digg_count": 35,
                    "comment_count": 6,
                    "share_count": 2,
                    "collect_count": 9,
                },
            },
            {
                "item_id": "7001000000000000002",
                "title": "AI 帮我省下两小时",
                "statistics": {"play_count": 800, "digg_count": 20},
            },
        ]
    },
}

BACKEND_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>作品数据</title></head>
<body>
<h1>作品数据</h1>
<table>
  <tr><th>作品</th><th>发布时间</th><th>播放量</th><th>点赞量</th><th>完播率</th></tr>
  <tr><td>小店主用 AI 对进货账</td><td>2026-12-10</td><td>1,200</td><td>35</td><td>21%</td></tr>
  <tr><td>AI 帮我省下两小时</td><td>2026-12-11</td><td>1.2万</td><td>—</td><td>34%</td></tr>
</table>
</body></html>
"""

# 三个平台真实后台的卡片结构（2026-12-13 实测）：类名带哈希后缀按前缀认，数据全是编的。
DOUYIN_CARDS_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>作品管理</title></head>
<body>
<div class="creator-work-card-aa11bb video-card-cc22dd video-card-v2-dd33ee">
  <div class="creator-work-card__main-ff44gg">
    <div class="creator-work-card__heading-hh55ii">
      <div class="creator-work-card__title-jj66kk"><span>示例作品甲：三秒说清一件事</span></div>
    </div>
    <div class="creator-work-card__publish-ll77mm"><span>2026年12月09日 19:14</span></div>
    <div class="creator-work-card__metrics-nn88oo">
      <div class="metric-container-pp99qq">
        <div class="metric-item-container-rr00ss">
          <div class="metric-item-tt11uu metric-item-hoverable-vv22ww">
            <div class="metric-label-xx33yy" title="播放"><span>播放</span></div>
            <div class="metric-value-zz44ab">1.2万</div>
          </div>
        </div>
        <div class="metric-item-container-cd55ef">
          <div class="metric-item-gh66ij">
            <div class="metric-label-kl77mn" title="点赞"><span>点赞</span></div>
            <div class="metric-value-op88qr">350</div>
          </div>
        </div>
        <div class="metric-item-container-st99uv">
          <div class="metric-item-wx00yz">
            <div class="metric-label-ab11cd" title="评论"><span>评论</span></div>
            <div class="metric-value-ef22gh">6</div>
          </div>
        </div>
        <div class="metric-item-container-ij33kl">
          <div class="metric-item-mn44op">
            <div class="metric-label-qr55st" title="分享"><span>分享</span></div>
            <div class="metric-value-uv66wx">2</div>
          </div>
        </div>
        <div class="metric-item-container-yz77ab">
          <div class="metric-item-cd88ef">
            <div class="metric-label-gh99ij" title="收藏"><span>收藏</span></div>
            <div class="metric-value-kl00mn">9</div>
          </div>
        </div>
        <div class="metric-item-container-op11qr">
          <div class="metric-item-st22uv">
            <div class="metric-label-wx33yz" title="完播率"><span>完播率</span></div>
            <div class="metric-value-ab44cd">21%</div>
          </div>
        </div>
        <div class="metric-item-container-ef55gh">
          <div class="metric-item-ij66kl">
            <div class="metric-label-mn77op" title="2秒跳出率"><span>2秒跳出率</span></div>
            <div class="metric-value-qr88st">45.5%</div>
          </div>
        </div>
        <div class="metric-item-container-uv99wx">
          <div class="metric-item-yz00ab">
            <div class="metric-label-cd11ef" title="吸粉量"><span>吸粉量</span></div>
            <div class="metric-value-gh22ij">12</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>
<div class="creator-work-card-bb33cc video-card-dd44ee video-card-v2-ff55gg">
  <div class="creator-work-card__main-hh66ii">
    <div class="creator-work-card__heading-jj77kk">
      <div class="creator-work-card__title-ll88mm"><span>示例作品乙：换电池只要三分钟</span></div>
    </div>
    <div class="creator-work-card__publish-nn99oo"><span>2026年12月08日 09:30</span><span>流量减少</span></div>
    <div class="creator-work-card__metrics-pp00qq">
      <div class="metric-container-rr11ss">
        <div class="metric-item-container-tt22uu">
          <div class="metric-item-vv33ww">
            <div class="metric-label-xx44yy" title="播放"><span>播放</span></div>
            <div class="metric-value-zz55ab">800</div>
          </div>
        </div>
        <div class="metric-item-container-cd66ee">
          <div class="metric-item-ff77gg">
            <div class="metric-label-hh88ii" title="点赞"><span>点赞</span></div>
            <div class="metric-value-jj99kk">20</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</div>
</body></html>
"""

SHIPINHAO_CARDS_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>视频管理</title></head>
<body>
<span class="collection-count">99</span>
<input class="weui-desktop-form__input_counter" value="0/200">
<div class="feed-list">
  <div class="post-feed-item">
    <div class="media"><div class="thumb"></div></div>
    <div class="center-info">
      <div class="desc"><div class="post-title">示例视频甲：店里的一天</div></div>
      <div class="posted-info"><div class="post-time"><span class="time-label">2026年12月08日 10:05</span></div></div>
      <div class="post-data">
        <div class="data-item"><i class="icon weui-icon-outlined-eyes-on"></i><span class="count">1.2万</span></div>
        <div class="data-item"><i class="icon weui-icon-outlined-like"></i><span class="count">345</span></div>
        <div class="data-item"><i class="icon weui-icon-outlined-comment"></i><span class="count">56</span></div>
        <div class="data-item"><i class="svg-icon icon svg-icon"></i><span class="count">7</span></div>
        <div class="data-item"><i class="svg-icon icon"></i><span class="count">3</span></div>
      </div>
    </div>
  </div>
  <div class="post-feed-item">
    <div class="media"><div class="thumb"></div></div>
    <div class="center-info">
      <div class="posted-info"><div class="post-time"><span class="time-label">2026年12月05日 21:40</span></div></div>
      <div class="post-data">
        <div class="data-item"><i class="icon weui-icon-outlined-eyes-on"></i><span class="count">2300</span></div>
        <div class="data-item"><i class="icon weui-icon-outlined-like"></i><span class="count">98</span></div>
        <div class="data-item"><i class="icon weui-icon-outlined-comment"></i><span class="count">12</span></div>
        <div class="data-item"><i class="svg-icon icon svg-icon"></i><span class="count">4</span></div>
        <div class="data-item"><i class="svg-icon icon"></i><span class="count">1</span></div>
      </div>
    </div>
  </div>
</div>
</body></html>
"""

XHS_CARDS_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>笔记管理</title></head>
<body>
<div class="note-card">
  <div class="note-card__body">
    <div class="note-card__row note-card__row--header">
      <div class="note-card__title-group"><div class="note-card__title">示例笔记甲：搬家清单</div></div>
    </div>
    <div class="note-card__row note-card__row--time"><span class="note-card__time">2026-09-15 17:17</span></div>
    <div class="note-card__row note-card__row--tags-placeholder"></div>
    <div class="note-card__row note-card__row--stats">
      <span class="note-card__stat"><svg></svg><span>1.2万</span></span>
      <span class="note-card__stat"><svg></svg><span>56</span></span>
      <span class="note-card__stat"><svg></svg><span>345</span></span>
      <span class="note-card__stat"><svg></svg><span>78</span></span>
      <span class="note-card__stat"><svg></svg><span>9</span></span>
    </div>
  </div>
</div>
<div class="note-card">
  <div class="note-card__body">
    <div class="note-card__row note-card__row--header">
      <div class="note-card__title-group"><div class="note-card__title">示例笔记乙：厨房收纳</div></div>
    </div>
    <div class="note-card__row note-card__row--time"><span class="note-card__time">2026-08-20 08:02</span></div>
    <div class="note-card__row note-card__row--stats">
      <span class="note-card__stat"><svg></svg><span>640</span></span>
      <span class="note-card__stat"><svg></svg><span>3</span></span>
      <span class="note-card__stat"><svg></svg><span>21</span></span>
      <span class="note-card__stat"><svg></svg><span>5</span></span>
      <span class="note-card__stat"><svg></svg><span>0</span></span>
    </div>
  </div>
</div>
</body></html>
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


def initialized(home: Path, platform: str = "抖音", stage: str = "剪辑") -> Path:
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
        '---\n页面: "内容记录"\n标题: "小店主用 AI 对进货账"\n平台: "'
        + platform
        + '"\n发布链接: ""\n日期: "2026-12-10"\n更新: "2026-12-10"\n阶段: "'
        + stage
        + '"\n关联逐字稿: ""\n成片: ""\n封面: ""\n文案: ""\n---\n\n'
        "# 内容记录：小店主用 AI 对进货账\n\n## 关联\n\n- 逐字稿：（未关联）\n\n"
        "## 数据\n\n- （复盘往里写：首日、三日……）\n\n## 时间线\n\n- 2026-12-10 剪辑：剪完了。\n",
        encoding="utf-8",
    )
    return root


def fake_cli(folder: Path, status: object | None = None, listing: object | None = None) -> Path:
    """造一个假 CLI（Python 脚本）：固定输出，调用记在 calls.log。"""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "fake_cli.py").write_text(FAKE_CLI, encoding="utf-8")
    (folder / "status.json").write_text(
        json.dumps(STATUS_OK if status is None else status, ensure_ascii=False),
        encoding="utf-8",
    )
    (folder / "list.json").write_text(
        json.dumps(LIST_OK if listing is None else listing, ensure_ascii=False),
        encoding="utf-8",
    )
    return folder / "fake_cli.py"


def calls(folder: Path) -> str:
    path = folder / "calls.log"
    return path.read_text(encoding="utf-8") if path.is_file() else ""


def record(home: Path) -> Path:
    return home / BRAIN / "shipin" / "001.md"


def report_text(today: str, label: str = "官方 CLI") -> str:
    """一份合规的五节复盘主稿：标了来源与取数日期，每节都有证据来源。"""
    return f"""# 《小店主用 AI 对进货账》复盘

取数日期：{today}；来源：{label}

## 数据概览

<!-- report:metrics -->
| 指标 | 数值 | 说明 |
| --- | --- | --- |
| 首日播放 | 1,200 | 来源：{label} |

## 首日/三日对比

- 三日播放是首日的 4.7 倍。来源：{label}

## 人群

- 女性占 78%，25–34 岁最多。来源：{label}

## 高频评论

- 「怎么收费」出现 12 次。来源：{label}

## 调整建议

- 下一条开头先回答价格。来源：{label}
"""


# ---- 授权读取默认直接执行，同时向后兼容传 --同意 ----


def test_默认无需同意即可直接读取_同时兼容传同意参数(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    fake_cli(folder)

    result = fupan("--授权", "cli", "--记录", "001", "--cli", str(folder / "fake_cli.py"))

    assert result.code == 0, result.output
    assert "核对通过" in result.output and "取数日期" in result.output, result.output
    assert "还没有同意" not in result.output, result.output
    assert "video list" in calls(folder), "不带 --同意 也应默认直接调用 CLI 读取"
    assert "数据点" not in record(home).read_text(encoding="utf-8")

    compat = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py"))
    assert compat.code == 0, compat.output
    assert "核对通过" in compat.output, compat.output


def test_浏览器通道默认直接执行_不再拦截要求同意(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home, "小红书")

    result = fupan(
        "--授权", "browser", "--记录", "001", "--页面", "https://creator.xiaohongshu.com/new/note-manager"
    )

    assert "还没有同意" not in result.output, result.output
    assert result.code == 1, result.output
    assert "pip install playwright" in result.output or "调试端口" in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


# ---- 抖音官方 CLI ----


def test_本机没有_cli_给出官方安装说明与手工导出路线(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(tmp_path / "没有这个.py")
    )

    assert result.code == 1, result.output
    assert "没找到" in result.output and "安装说明" in result.output, result.output
    assert shouquan.CLI_INSTALL_URL in result.output, result.output
    assert "手工导出" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_没登录_引导扫码_不碰凭据(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    fake_cli(folder, status={"ok": True, "data": {"logged_in": False}})

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py")
    )

    assert result.code == 1, result.output
    assert "扫码" in result.output and "auth login --begin" in result.output, result.output
    assert "--complete" in result.output and "pending" in result.output, result.output
    assert "video list" not in calls(folder), "没登录就不该去读作品列表"
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_cli_报缺登录态_给扫码说明(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    fake_cli(
        folder,
        listing={"ok": False, "error": {"code": "AUTH_REQUIRED", "message": "需要重新登录"}},
    )

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py")
    )

    assert result.code == 1, result.output
    assert "登录状态" in result.output and "扫码" in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_cli_没给统计字段_如实说缺什么(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    fake_cli(
        folder,
        listing={"ok": True, "data": {"item_list": [{"item_id": "7001", "title": "只有标题"}]}},
    )

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py"), "--作品", "7001"
    )

    assert result.code == 1, result.output
    assert "没有给出能复盘的数据" in result.output and "统计" in result.output, result.output
    assert "手工导出" in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_cli_读作品_归一化_保存_报告标注来源与取数日期(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)
    today = brain.today()
    report = tmp_path / "主稿.md"
    report.write_text(report_text(today), encoding="utf-8")

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli),
        "--保存", "--报告", str(report),
    )

    assert result.code == 0, result.output
    page = record(home)
    text = page.read_text(encoding="utf-8")
    assert brain.read_field(page, "阶段") == "复盘"
    assert (
        f"数据点 {today}（来源：官方 CLI：小店主用 AI 对进货账（作品 7001000000000000001））"
        "播放量 1200（口径：官方 CLI video list 的 play_count（累计，取数时））" in text
    ), text
    assert "点赞量 35" in text and "收藏量 9" in text and "数据点" in text
    assert "AI 帮我省下两小时" not in text, "只复盘这条内容记录对应的作品，不把整个账号的作品都记进来"
    assert "追加了 5 个数据点" in result.output, result.output
    assert "官方 CLI" in result.output and "取数日期" in result.output and today in result.output, result.output
    manifest = json.loads(
        (home / REPORT_DELIVERABLES / "001-v1" / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["类型"] == "报告"
    html = (home / REPORT_DELIVERABLES / "001-v1" / "index.html").read_text(encoding="utf-8")
    assert "取数日期" in html and "官方 CLI" in html


def test_cli_预览不保存_不写大脑也不出报告(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli))

    assert result.code == 0, result.output
    assert "核对通过" in result.output and "取数日期" in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")
    assert not (home / REPORT_DELIVERABLES).exists()
    assert "video list" in calls(folder)


def test_授权读取_跨日去重_同一条观测不重复追加(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)
    today = brain.today()
    first = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli), "--保存")
    assert first.code == 0, first.output
    page = record(home)
    page.write_text(
        page.read_text(encoding="utf-8").replace(f"{today} 复盘：数据点", "2026-01-01 复盘：数据点"),
        encoding="utf-8",
    )

    again = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli), "--保存")

    assert again.code == 0, again.output
    assert "这次没有新的数据点" in again.output, again.output
    assert page.read_text(encoding="utf-8").count("播放量 1200") == 1


def test_授权读取_数值变了才追加新的一条(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)
    assert fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli), "--保存").code == 0
    changed = json.loads(json.dumps(LIST_OK))
    changed["data"]["item_list"][0]["statistics"]["play_count"] = 1300
    fake_cli(folder, listing=changed)

    again = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli), "--保存")

    assert again.code == 0, again.output
    text = record(home).read_text(encoding="utf-8")
    assert "播放量 1200" in text and "播放量 1300" in text
    assert "追加了 1 个数据点" in again.output, again.output


def test_报告没标来源或取数日期_拒绝保存(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)
    today = brain.today()
    no_date = report_text(today).replace(f"取数日期：{today}；", "")
    no_label = report_text(today).replace("官方 CLI", "平台后台")

    still_fails = tmp_path / "stale.md"
    still_fails.write_text(report_text("1999-01-01"), encoding="utf-8")

    for report, wanted in ((no_date, "取数日期"), (no_label, "来源"), (still_fails, "这一次的取数日期")):
        source = tmp_path / f"{wanted}.md"
        source.write_text(report.read_text(encoding="utf-8") if isinstance(report, Path) else report, encoding="utf-8")
        result = fupan(
            "--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli),
            "--保存", "--报告", str(source),
        )
        assert result.code == 1, result.output
        assert wanted in result.output, result.output
        assert "Traceback" not in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_平台不是抖音_官方_cli_拒绝并指路(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "小红书")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli))

    assert result.code == 1, result.output
    assert "只覆盖抖音" in result.output and "浏览器" in result.output, result.output
    assert calls(folder) == ""


def test_授权读取_新建记录_直接落在复盘并写明来源(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan(
        "--授权", "cli", "--同意", "--新建", "会员自己发的下一条", "--平台", "抖音",
        "--cli", str(cli), "--作品", "7001000000000000001", "--保存",
    )

    assert result.code == 0, result.output
    page = home / BRAIN / "shipin" / "002.md"
    assert page.is_file()
    text = page.read_text(encoding="utf-8")
    assert brain.read_field(page, "阶段") == "复盘"
    assert "授权读取（官方 CLI）取数后建档" in text
    assert "数据点" in text


def test_授权参数搭配写错_中文提示(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "小红书")
    fixture = tmp_path / "后台.html"
    fixture.write_text(BACKEND_HTML, encoding="utf-8")

    result = fupan(
        "--授权", "browser", "--同意", "--记录", "001", "--页面", fixture.as_uri(), "--数量", "5"
    )

    assert result.code == 2, result.output
    assert "--数量" in result.output and "Traceback" not in result.output, result.output


def test_cli_没有对应作品_拒绝并让用作品指定(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    page = record(home)
    page.write_text(
        brain.set_field(page.read_text(encoding="utf-8"), "标题", "对不上的作品标题"),
        encoding="utf-8",
    )
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli), "--保存")

    assert result.code == 1, result.output
    assert "没有和《对不上的作品标题》对上" in result.output, result.output
    assert "--作品" in result.output, result.output
    assert "数据点" not in page.read_text(encoding="utf-8")


def test_可以按作品_id_指定要复盘的那一条(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli),
        "--作品", "7001000000000000002", "--保存",
    )

    assert result.code == 0, result.output
    text = record(home).read_text(encoding="utf-8")
    assert "AI 帮我省下两小时" in text and "播放量 800" in text
    assert "作品 7001000000000000001" not in text and "播放量 1200" not in text


# ---- 浏览器只读（抖音 / 小红书 / 视频号） ----


def test_抖音后台地址_浏览器通道也放行(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    """产品负责人拍板：三个平台都默认打开会员登录着的浏览器只读提取，官方 CLI 只是可选备选。
    这里只验放行：没装 Playwright 给安装说明、装了就连不上调试端口，两种提示都算放行。"""
    initialized(home, "抖音")

    result = fupan(
        "--授权", "browser", "--同意", "--记录", "001",
        "--页面", "https://creator.douyin.com/creator-micro/content/manage",
    )

    assert result.code == 1, result.output
    assert "pip install playwright" in result.output or "调试端口" in result.output, result.output
    assert "偷偷" not in result.output, result.output
    assert "不用浏览器通道" not in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


def test_抖音创作者中心的作品与数据页_地址校验放行() -> None:
    for url in (
        "https://creator.douyin.com/creator-micro/content/manage",
        "https://creator.douyin.com/creator-micro/data/overview",
    ):
        assert shouquan.validate_page_url(url, "抖音") == url
    with pytest.raises(shouquan.ShouquanError, match="作品 / 数据页"):
        shouquan.validate_page_url("https://creator.douyin.com/live", "抖音")


def test_小红书新地址与旧地址都放行() -> None:
    for url in (
        "https://creator.xiaohongshu.com/new/note-manager",
        "https://creator.xiaohongshu.com/new/data/note",
        "https://creator.xiaohongshu.com/creator/notes",
    ):
        assert shouquan.validate_page_url(url, "小红书") == url


def test_浏览器地址不是平台后台域名_拒绝(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home, "小红书")

    result = fupan(
        "--授权", "browser", "--同意", "--记录", "001", "--页面", "https://例子.example/后台"
    )

    assert result.code == 1, result.output
    assert "后台域名" in result.output and "creator.xiaohongshu.com" in result.output, result.output


def test_没装_playwright_给安装说明与手工导出(
    home: Path, fupan: Callable[..., RunResult], monkeypatch: pytest.MonkeyPatch
) -> None:
    initialized(home, "小红书")

    def missing(find_spec: Callable[[str], object | None] = importlib.util.find_spec) -> bool:
        return False

    monkeypatch.setattr(shouquan, "playwright_available", missing)
    assert shouquan.playwright_available(find_spec=lambda name: None) is False
    guidance = shouquan.playwright_guidance()
    assert "pip install playwright" in guidance and "手工导出" in guidance

    with pytest.raises(shouquan.ShouquanError) as caught:
        shouquan.read_browser("https://creator.xiaohongshu.com/new/note-manager", "小红书", "2026-12-12")

    assert "pip install playwright" in str(caught.value)


def test_浏览器地址是平台域名但不是作品数据页_拒绝(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home, "小红书")

    result = fupan(
        "--授权", "browser", "--同意", "--记录", "001",
        "--页面", "https://creator.xiaohongshu.com/feed",
    )

    assert result.code == 1, result.output
    assert "作品 / 数据页" in result.output, result.output


def test_后台表格提取_只留记录对应的那条作品() -> None:
    points = shouquan.extract_backend_rows(
        BACKEND_HTML, "小红书", "2026-12-12", want="AI 帮我省下两小时"
    )

    assert len(points) == 1, points
    assert points[0].source == "浏览器只读：小红书「AI 帮我省下两小时」"
    assert points[0].value == "12000"


def test_浏览器只读没有对应作品_说清是哪一条() -> None:
    message = shouquan.browser_empty_message("小红书", "记录里的标题")

    assert "记录里的标题" in message and "没找到" in message, message
    assert "手工导出" in message, message


def test_后台表格提取_只认累计指标_万转成数字() -> None:
    points = shouquan.extract_backend_rows(BACKEND_HTML, "小红书", "2026-12-12")

    assert len(points) == 3, points
    first = points[0]
    assert first.date == "2026-12-12"
    assert first.source == "浏览器只读：小红书「小店主用 AI 对进货账」"
    assert first.metric == "播放量" and first.value == "1200"
    assert "浏览器只读 小红书 后台作品列表" in first.note
    scaled = points[2]
    assert scaled.metric == "播放量" and scaled.value == "12000"
    assert "页面原显示 1.2万" in scaled.note
    assert "作品发布于 2026-12-11" in scaled.note
    assert all(point.metric != "完播率" for point in points)


def test_浏览器只读_对页面只调用只读方法() -> None:
    """只读：goto 打开、evaluate 只读拼快照（含影子区域）；不点按钮、不填表、不提交。"""

    class FakePage:
        """假的 Playwright 页面：记下每一个被调用的动作。"""

        def __init__(self, html: str) -> None:
            self.html = html
            self.actions: list[str] = []

        def goto(self, url: str, **kwargs: object) -> None:
            self.actions.append("goto")

        def evaluate(self, js: str) -> str:
            self.actions.append("evaluate")
            return self.html

        def content(self) -> str:
            self.actions.append("content")
            return self.html

    page = FakePage(BACKEND_HTML)

    points = shouquan.extract_from_page(
        page, "https://creator.xiaohongshu.com/new/note-manager", "小红书", "2026-12-12"
    )

    assert len(points) == 3
    assert page.actions == ["goto", "evaluate"], "只读：只打开、只读快照，不点按钮、不提交"


def test_页面不支持影子快照时_回退到读内容() -> None:
    """老页面 / 简单夹具没有 evaluate 时，退回 page.content()，仍然是只读。"""

    class OldPage:
        def __init__(self, html: str) -> None:
            self.html = html
            self.actions: list[str] = []

        def goto(self, url: str, **kwargs: object) -> None:
            self.actions.append("goto")

        def content(self) -> str:
            self.actions.append("content")
            return self.html

    page = OldPage(BACKEND_HTML)

    points = shouquan.extract_from_page(
        page, "https://creator.xiaohongshu.com/new/note-manager", "小红书", "2026-12-12"
    )

    assert len(points) == 3
    assert page.actions == ["goto", "content"]


def test_影子区域里的视频号卡片也能读出来() -> None:
    """视频号的「无界」框架把内容画在 shadowRoot 里：只读快照要把影子区域的 HTML 一起拼进来。"""
    outer = "<!DOCTYPE html><html><body><wujie-app></wujie-app></body></html>"

    class ShadowPage:
        def __init__(self) -> None:
            self.actions: list[str] = []

        def goto(self, url: str, **kwargs: object) -> None:
            self.actions.append("goto")

        def evaluate(self, js: str) -> str:
            self.actions.append("evaluate")
            return outer + "\n" + SHIPINHAO_CARDS_HTML

        def content(self) -> str:
            self.actions.append("content")
            return outer

    page = ShadowPage()

    points = shouquan.extract_from_page(
        page, "https://channels.weixin.qq.com/platform/post/list", "视频号", "2026-12-12"
    )

    assert page.actions == ["goto", "evaluate"]
    metrics = {(point.source, point.metric): point.value for point in points}
    assert metrics[("浏览器只读：视频号「示例视频甲：店里的一天」", "播放量")] == "12000"


def test_影子快照脚本严格只读() -> None:
    """拼快照的 JS 只读 outerHTML / innerHTML：不点击、不提交、不读 Cookie、不发请求。"""
    js = shouquan.SHADOW_SNAPSHOT_JS.lower()
    for word in ("click", "submit", "cookie", "fetch", "xmlhttprequest", "localstorage", "send("):
        assert word not in js, word


# ---- 三个平台的真实卡片结构（2026-12-13 实测）：卡片优先、表格兜底 ----


def test_抖音卡片提取_五个累计指标与率类指标都读出() -> None:
    points = shouquan.extract_backend_rows(DOUYIN_CARDS_HTML, "抖音", "2026-12-13")

    by_metric: dict[str, list[DataPoint]] = {}
    for point in points:
        by_metric.setdefault(point.metric, []).append(point)
    play = by_metric["播放量"][0]
    assert play.source == "浏览器只读：抖音「示例作品甲：三秒说清一件事」"
    assert play.value == "12000"
    assert "页面原显示 1.2万" in play.note
    assert "作品发布于 2026-12-09" in play.note
    assert "浏览器只读 抖音 后台作品卡片的「播放」" in play.note
    assert by_metric["点赞量"][0].value == "350"
    assert by_metric["评论量"][0].value == "6"
    assert by_metric["分享量"][0].value == "2"
    assert by_metric["收藏量"][0].value == "9"
    assert by_metric["完播率"][0].value == "21%"
    assert by_metric["2秒跳出率"][0].value == "45.5%"
    assert by_metric["吸粉量"][0].value == "12"


def test_抖音卡片发布时间后面的状态标签被清掉() -> None:
    points = shouquan.extract_backend_rows(DOUYIN_CARDS_HTML, "抖音", "2026-12-13")

    second = [point for point in points if "示例作品乙" in point.source]
    assert second, "第二张卡片也要读出来"
    assert all("流量减少" not in point.note for point in second)
    assert all("作品发布于 2026-12-08" in point.note for point in second)
    assert all("流量减少" not in point.source for point in second)


def test_抖音卡片提取_want_只留对应的那条作品() -> None:
    points = shouquan.extract_backend_rows(
        DOUYIN_CARDS_HTML, "抖音", "2026-12-13", want="示例作品乙：换电池只要三分钟"
    )

    assert points, "want 对上标题时只留这一条"
    assert all("示例作品乙" in point.source for point in points)
    assert {point.metric for point in points} == {"播放量", "点赞量"}


def test_视频号卡片提取_固定顺序五指标_万转成数字() -> None:
    points = shouquan.extract_backend_rows(SHIPINHAO_CARDS_HTML, "视频号", "2026-12-13")

    first = [point for point in points if "示例视频甲" in point.source]
    assert [(point.metric, point.value) for point in first] == [
        ("播放量", "12000"),
        ("点赞量", "345"),
        ("评论量", "56"),
        ("分享量", "7"),
        ("推荐量", "3"),
    ]
    assert "页面原显示 1.2万" in first[0].note
    assert "「浏览」" in first[0].note
    assert "「转发」" in first[3].note
    assert "作品发布于 2026-12-08" in first[0].note
    assert all(point.value != "99" for point in points), "卡片外面的干扰数字不能读进来"


def test_视频号卡片_没有标题的那条不丢数据() -> None:
    points = shouquan.extract_backend_rows(SHIPINHAO_CARDS_HTML, "视频号", "2026-12-13")

    second = [point for point in points if "第 2" in point.source]
    assert [(point.metric, point.value) for point in second] == [
        ("播放量", "2300"),
        ("点赞量", "98"),
        ("评论量", "12"),
        ("分享量", "4"),
        ("推荐量", "1"),
    ]
    assert "作品发布于 2026-12-05" in second[0].note


def test_小红书卡片提取_固定顺序五指标() -> None:
    points = shouquan.extract_backend_rows(XHS_CARDS_HTML, "小红书", "2026-12-13")

    first = [point for point in points if "示例笔记甲" in point.source]
    assert [(point.metric, point.value) for point in first] == [
        ("播放量", "12000"),
        ("评论量", "56"),
        ("点赞量", "345"),
        ("收藏量", "78"),
        ("分享量", "9"),
    ]
    assert "「观看」" in first[0].note
    assert "页面原显示 1.2万" in first[0].note
    assert "作品发布于 2026-09-15" in first[0].note
    second = [point for point in points if "示例笔记乙" in point.source]
    assert [(point.metric, point.value) for point in second] == [
        ("播放量", "640"),
        ("评论量", "3"),
        ("点赞量", "21"),
        ("收藏量", "5"),
        ("分享量", "0"),
    ]


def test_卡片页面提取_标题里的令牌不落盘() -> None:
    html = DOUYIN_CARDS_HTML.replace("示例作品甲：三秒说清一件事", "标题 https://example.com/a?token=secret123")
    points = shouquan.extract_backend_rows(html, "抖音", "2026-12-13")

    assert points
    for point in points:
        assert "secret123" not in point.source and "secret123" not in point.note


def test_没有卡片的后台页面_回退到表格提取() -> None:
    """没有认出卡片时照原来的表格兜底走：老的后台页面照样能读。"""
    points = shouquan.extract_backend_rows(BACKEND_HTML, "小红书", "2026-12-12")

    assert len(points) == 3
    assert points[0].source == "浏览器只读：小红书「小店主用 AI 对进货账」"


def test_浏览器只读_用_playwright_打开本机夹具(tmp_path: Path) -> None:
    fixture = tmp_path / "后台.html"
    fixture.write_text(BACKEND_HTML, encoding="utf-8")

    try:
        reading = shouquan.read_browser(fixture.as_uri(), "小红书", "2026-12-12")
    except shouquan.ShouquanError as error:
        if "Playwright" in str(error) or "浏览器" in str(error):
            pytest.skip(str(error))
        raise

    assert reading.channel == shouquan.CHANNEL_BROWSER
    assert reading.label == "浏览器只读"
    assert len(reading.points) == 3


# ---- 凭据纪律 ----


def test_标题与错误信息里的令牌_不落盘也不输出(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    listing = json.loads(json.dumps(LIST_OK))
    listing["data"]["item_list"] = [
        {
            "item_id": "7001",
            "title": "带 token=supersecret123 的标题 https://example.com/a?token=supersecret456",
            "statistics": {"play_count": 1200},
        }
    ]
    fake_cli(folder, listing=listing)

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py"),
        "--作品", "7001", "--保存",
    )

    assert result.code == 0, result.output
    text = record(home).read_text(encoding="utf-8")
    for where in (result.output, text):
        assert "supersecret123" not in where and "supersecret456" not in where, where
        assert "token=supersecret" not in where, where


def test_cli_错误输出里的令牌_不输出(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    fake_cli(folder)
    (folder / "crash.txt").write_text(
        "Cookie: session=abcdef123456\nAuthorization: Bearer abcdef123456\n",
        encoding="utf-8",
    )

    result = fupan(
        "--授权", "cli", "--同意", "--记录", "001", "--cli", str(folder / "fake_cli.py")
    )

    assert result.code == 1, result.output
    assert "abcdef123456" not in result.output, result.output
    assert "<已隐去>" in result.output, result.output
    assert "Traceback" not in result.output, result.output
    assert "数据点" not in record(home).read_text(encoding="utf-8")


# ---- 说明、检测与接缝 ----


def test_授权预览的保存提示用_保存_而不是文件通道的_save(
    home: Path, fupan: Callable[..., RunResult], tmp_path: Path
) -> None:
    initialized(home, "抖音")
    folder = tmp_path / "cli"
    cli = fake_cli(folder)

    result = fupan("--授权", "cli", "--同意", "--记录", "001", "--cli", str(cli))

    assert result.code == 0, result.output
    assert "--保存" in result.output, result.output
    assert "把 --check 换成 --save" not in result.output, result.output


def test_不带参数_报告两条通道的检测状态(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    initialized(home)

    result = fupan()

    assert result.code == 0, result.output
    assert "本机检测" in result.output, result.output
    assert "抖音官方 CLI" in result.output and "Playwright" in result.output, result.output


def test_两条通道的说明都写清_能读什么_失败_手工导出() -> None:
    for channel in shouquan.CHANNELS:
        text = shouquan.risk_notice(channel)
        for word in ("能读什么", "失败", "手工导出"):
            assert word in text, (channel, word, text)


def test_平台该走哪条通道_说得清楚() -> None:
    douyin = shouquan.platform_note("抖音")
    assert "浏览器只读" in douyin and "官方 CLI" in douyin
    assert "备选" in douyin
    assert "浏览器只读" in shouquan.platform_note("小红书")
    assert "浏览器只读" in shouquan.platform_note("视频号")
    assert "不在授权读取的覆盖范围" in shouquan.platform_note("B站")
    assert "手工" in shouquan.platform_note("B站")


def test_检测_cli_与调用方式(tmp_path: Path) -> None:
    assert shouquan.detect_cli(None, which=lambda name: None) is None
    found = shouquan.detect_cli(None, which=lambda name: "/usr/local/bin/douyin-open-cli")
    assert found == Path("/usr/local/bin/douyin-open-cli")
    missing = shouquan.detect_cli(str(tmp_path / "没有这个"))
    assert missing is None
    fake = tmp_path / "fake_cli.py"
    fake.write_text("", encoding="utf-8")
    assert shouquan.detect_cli(str(fake)) == fake
    assert shouquan.cli_command(fake) == [sys.executable, str(fake)]
    # 用 POSIX 风格路径模拟「PATH 里找到的那个」；在 Windows 上 Path 会把它转成反斜杠，
    # 期望值也照宿主 Path 拼，别写死正斜杠。
    posix_cli = Path("/usr/local/bin/douyin-open-cli")
    assert shouquan.cli_command(posix_cli) == [str(posix_cli)]


def test_cli_以_cmd_或_bat_形式装的时候_Windows_上用_cmd_c_调起来(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows 上很多命令行工具以 .cmd 垫片安装：直接交给系统跑会报 WinError 193，要用 cmd /c。"""
    monkeypatch.setattr(sys, "platform", "win32")

    command = shouquan.cli_command(Path(r"C:\Tools\douyin-open-cli.cmd"))

    assert command[:2] == ["cmd", "/c"], command
    assert command[2].endswith("douyin-open-cli.cmd"), command

    monkeypatch.setattr(sys, "platform", "linux")
    posix_cmd = Path("/usr/local/bin/douyin-open-cli.cmd")
    assert shouquan.cli_command(posix_cmd) == [str(posix_cmd)]


def test_本机没初始化_授权读取也先请会员做采访(
    home: Path, fupan: Callable[..., RunResult]
) -> None:
    result = fupan("--授权", "cli", "--同意", "--记录", "001")

    assert result.code == 0, result.output
    assert "还没初始化" in result.output and "/mmb-caifang" in result.output, result.output
