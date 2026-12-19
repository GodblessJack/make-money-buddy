"""自动发布：能力矩阵、文案转填表参数、浏览器填表（不点发布）、发布后回写内容记录。

只测对外行为与纯逻辑；浏览器一律用假页面 / 假 launcher，**绝不连真实浏览器、绝不联网**。
启动脚本测试先把「今天查过了」的更新记录写好，再封住 git 网络传输。
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from helpers import REPO_ROOT, RunResult, run_python

from mmb import brain, fabu, fabuwenan

SCRIPT = REPO_ROOT / "skills" / "jianji" / "mmb-fabu" / "scripts" / "fabu.py"
BRAIN = Path(".mmb") / "brain"
LINK = "https://www.douyin.com/video/7123456789012345678"


# ---- 假的大脑与文案 ----


def initialize(home: Path, stage: str = "剪辑") -> Path:
    """造一个已经初始化过的大脑，和一条阶段为 stage 的内容记录。"""
    root = home / BRAIN
    (root / "zhanghao").mkdir(parents=True, exist_ok=True)
    (root / "USER.md").write_text(
        '---\n页面: "画像"\n初始化: "已完成"\n更新: "2026-12-12"\n---\n\n# 画像\n\n## 时间线\n\n- 2026-12-12 初始化完成。\n',
        encoding="utf-8",
    )
    (root / "shipin").mkdir(parents=True, exist_ok=True)
    page = root / "shipin" / "001.md"
    page.write_text(
        '---\n页面: "内容记录"\n标题: "小老板用AI省人力"\n平台: "抖音"\n发布链接: ""\n'
        '日期: "2026-12-12"\n更新: "2026-12-12"\n阶段: "' + stage + '"\n'
        '关联逐字稿: ""\n成片: "deliverables/mmb-jianji-koubo/001-v1/成片.mp4"\n'
        '封面: "（还没有）"\n文案: "（还没有）"\n---\n\n'
        "# 内容记录：小老板用AI省人力\n\n一条制作中的视频。\n\n## 时间线\n\n- 2026-12-12 建立。\n",
        encoding="utf-8",
    )
    return page


def version(platform: str, **changes: object) -> dict[str, object]:
    data: dict[str, object] = {
        "平台": platform,
        "标题": "小老板AI省人力",
        "首句": "还在手工算账？",
        "正文": "还在手工算账？三件小事交给 AI，一天省两小时。想学的评论区扣 1",
        "标签": ["AI", "个人IP", "开店"],
        "置顶评论候选": ["你店里哪件事最费时间？"],
    }
    data.update(changes)
    return data


def write_copy(folder: Path) -> Path:
    """一份 mmb-fabuwenan 格式的文案文件。"""
    data: dict[str, object] = {
        "标题": "小老板用AI省人力",
        "CTA": "想学的评论区扣 1",
        "内容记录": "001",
        "平台版本": [version("小红书"), version("抖音")],
        "备注": "来源：小红书搜索页（2026-12-14 查看）",
    }
    path = folder / "文案.json"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


# ---- 能力矩阵 ----


def test_没装官方CLI_能力矩阵说三平台走浏览器辅助() -> None:
    cap = fabu.capability(find_tool=lambda _name: None)

    assert cap.cli is None
    assert cap.cli_publishes is False
    text = "\n".join(fabu.capability_lines(cap))
    assert "没找到 douyin-open-cli" in text
    assert "没有 publish / upload" in text
    assert "浏览器辅助" in text
    for platform in ("抖音", "小红书", "视频号"):
        assert f"- {platform}：浏览器辅助发布" in text


def test_装了CLI但help里没有发布命令_如实说走浏览器() -> None:
    def help_text(_cli: str) -> str:
        return "auth login\nauth status\nvideo list\nvideo text\nuser favorites\nself update\nhelp\n"

    cap = fabu.capability(find_tool=lambda _name: "/opt/douyin-open-cli", help_reader=help_text)

    assert cap.cli == "/opt/douyin-open-cli"
    assert cap.cli_publishes is False
    text = "\n".join(fabu.capability_lines(cap))
    assert "这一版没有发布 / 上传命令" in text
    assert "抖音也走浏览器辅助" in text


def test_CLI的help里出现发布命令_说可以交给CLI() -> None:
    def help_text(_cli: str) -> str:
        return "auth login\nvideo list\nvideo publish --file <路径>\n"

    cap = fabu.capability(find_tool=lambda _name: "/opt/douyin-open-cli", help_reader=help_text)

    assert cap.cli_publishes is True
    text = "\n".join(fabu.capability_lines(cap))
    assert "抖音可以交给官方 CLI 发" in text
    assert "MMB 不猜" in text


def test_help里没有发布相关字样() -> None:
    assert fabu.help_mentions_publish("video list\nuser favorites") is False
    assert fabu.help_mentions_publish("video upload --file x") is True
    assert fabu.help_mentions_publish("作品发布") is True


def test_平台识别与上传页地址() -> None:
    assert fabu.platform_key("发到抖音") == "抖音"
    assert fabu.platform_key("小红书") == "小红书"
    assert fabu.platform_key("微信视频号") == "视频号"
    assert fabu.upload_url("抖音") == "https://creator.douyin.com/creator-micro/content/upload"
    assert fabu.upload_url("小红书") == "https://creator.xiaohongshu.com/publish/publish"
    assert fabu.upload_url("视频号") == "https://channels.weixin.qq.com/platform/post/create"
    with pytest.raises(fabu.FabuError, match="只认"):
        fabu.upload_url("快手")


# ---- 文案 JSON → 填表参数 ----


def test_文案转填表参数_按平台取那一版(home: Path) -> None:
    copy = fabuwenan.read_copy(str(write_copy(home)))

    small_red = fabu.params_from_copy(copy, "小红书")
    douyin = fabu.params_from_copy(copy, "抖音")

    assert small_red.platform == "小红书"
    assert small_red.title == "小老板AI省人力"
    assert small_red.tags == ("AI", "个人IP", "开店")
    assert small_red.cta == "想学的评论区扣 1"
    assert small_red.caption.startswith("还在手工算账？")
    assert small_red.caption.endswith("#AI #个人IP #开店")
    assert douyin.platform == "抖音"


def test_视频号没有单独一版_沿用抖音版并提醒(home: Path) -> None:
    copy = fabuwenan.read_copy(str(write_copy(home)))

    params = fabu.params_from_copy(copy, "视频号")

    assert params.platform == "视频号"
    assert params.title == "小老板AI省人力"
    assert params.warnings
    assert "沿用抖音版" in params.warnings[0]


def test_文案文件读不出来_中文报错(home: Path) -> None:
    with pytest.raises(fabu.FabuError, match="发布文案文件读不出来"):
        fabu.read_params(str(home / "没有这份.json"), "抖音")


def test_标题超上限_填表前提醒(home: Path) -> None:
    params = fabu.FillParams(platform="小红书", title="一" * 21, body="正文", tags=("AI",))

    notes = fabu.param_notes(params)

    assert any("超过常见的 20 字上限" in note for note in notes)


# ---- 浏览器填表：只填，不点发布 ----


class FakeElement:
    """一个假的页面元素：记下被填的文字 / 文件。"""

    def __init__(self) -> None:
        self.value: str | None = None
        self.files: str | None = None

    def fill(self, text: str) -> None:
        self.value = text

    def set_input_files(self, path: str) -> None:
        self.files = path


class FakePage:
    """一个假的上传页：按选择器给出三个元素，并记录 goto / 点击。"""

    def __init__(self, blank: bool = False) -> None:
        self.blank = blank
        self.urls: list[tuple[str, dict[str, object]]] = []
        self.clicks: list[str] = []
        self.file_input = FakeElement()
        self.title_input = FakeElement()
        self.body_input = FakeElement()

    def goto(self, url: str, **kwargs: object) -> None:
        self.urls.append((url, kwargs))

    def query_selector(self, selector: str) -> FakeElement | None:
        if self.blank:
            return None
        if 'type="file"' in selector:
            return self.file_input
        if "标题" in selector:
            return self.title_input
        if "contenteditable" in selector or "描述" in selector or "正文" in selector:
            return self.body_input
        return None

    def click(self, selector: str) -> None:
        self.clicks.append(selector)


def filled_params() -> fabu.FillParams:
    return fabu.FillParams(platform="抖音", title="小老板AI省人力", body="正文第一句。想学的评论区扣 1", tags=("AI", "个人IP"))


def test_填表_填好标题正文标签与视频_绝不点发布(tmp_path: Path) -> None:
    video = tmp_path / "成片.mp4"
    video.write_bytes(b"fake")
    page = FakePage()

    report = fabu.fill_form(page, filled_params(), video)

    assert page.urls and page.urls[0][0] == fabu.upload_url("抖音")
    assert page.file_input.files == str(video)
    assert page.title_input.value == "小老板AI省人力"
    assert page.body_input.value == "正文第一句。想学的评论区扣 1\n\n#AI #个人IP"
    assert set(report.filled) == {"视频文件", "标题", "正文与标签"}
    assert report.missing == ()
    assert page.clicks == []  # 绝不点任何按钮，尤其不点发布


def test_填表_选择器对不上_逐条说没填上但不崩(tmp_path: Path) -> None:
    video = tmp_path / "成片.mp4"
    video.write_bytes(b"fake")
    page = FakePage(blank=True)

    report = fabu.fill_form(page, filled_params(), video)

    assert report.filled == ()
    assert any("视频文件" in item for item in report.missing)
    assert any("标题" in item for item in report.missing)
    assert any("正文与标签" in item for item in report.missing)
    assert page.clicks == []


def test_成片不存在_中文报错(tmp_path: Path) -> None:
    with pytest.raises(fabu.FabuError, match="找不到要发布的视频文件"):
        fabu.fill_form(FakePage(), filled_params(), tmp_path / "没有.mp4")


def test_打开并填表_可注入假launcher_全离线(tmp_path: Path) -> None:
    video = tmp_path / "成片.mp4"
    video.write_bytes(b"fake")
    page = FakePage()
    seen: list[int] = []

    @contextmanager
    def launcher(port: int) -> Iterator[FakePage]:
        seen.append(port)
        yield page

    report = fabu.open_and_fill(filled_params(), video, port=9333, launcher=launcher)

    assert seen == [9333]
    assert report.platform == "抖音"
    assert page.clicks == []


# ---- 发布之后：内容记录 ----


def test_记录发布_阶段推进已发布_链接与时间线_工作日志(home: Path) -> None:
    page = initialize(home, stage="剪辑")

    said = fabu.record_publish(home, "001", "抖音", LINK)

    assert "已记录发布" in said
    assert brain.read_field(page, "阶段") == "已发布"
    assert brain.read_field(page, "发布链接") == LINK
    text = page.read_text(encoding="utf-8")
    assert "发布：已在抖音发布" in text
    assert LINK in text
    log = brain.log_page(home).read_text(encoding="utf-8")
    assert "发布：" in log and "小老板用AI省人力" in log


def test_记录发布_已经复盘不倒退(home: Path) -> None:
    page = initialize(home, stage="复盘")

    fabu.record_publish(home, "001", "小红书", LINK)

    assert brain.read_field(page, "阶段") == "复盘"
    assert brain.read_field(page, "发布链接") == LINK


def test_记录发布_没有链接也记已发布_说清拿到后再补(home: Path) -> None:
    page = initialize(home)

    said = fabu.record_publish(home, "001", "视频号")

    assert brain.read_field(page, "阶段") == "已发布"
    assert "链接还没拿到" in said
    assert "链接还没拿到" in page.read_text(encoding="utf-8")


def test_记录发布_同一个链接不重复写时间线(home: Path) -> None:
    page = initialize(home)

    fabu.record_publish(home, "001", "抖音", LINK)
    fabu.record_publish(home, "001", "抖音", LINK)

    assert page.read_text(encoding="utf-8").count("发布：已在抖音发布") == 1


def test_记录发布_编号不在_中文报错(home: Path) -> None:
    initialize(home)

    with pytest.raises(fabu.FabuError, match="没有编号 009 的内容记录"):
        fabu.record_publish(home, "009", "抖音", LINK)


def test_记录发布_编号不是数字_中文报错(home: Path) -> None:
    initialize(home)

    with pytest.raises(fabu.FabuError, match="记录编号要写成数字"):
        fabu.record_publish(home, "第一条", "抖音", LINK)


# ---- 启动脚本（真实入口，全离线） ----


@pytest.fixture
def fabu_cli(home: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., RunResult]:
    """在假的家目录里运行真身仓库里的自动发布启动脚本；封住 git 网络、跳过更新检查。"""
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    (home / ".mmb").mkdir(exist_ok=True)
    (home / ".mmb" / "update-check").touch()

    def run(*args: str) -> RunResult:
        return run_python(SCRIPT, *args, cwd=REPO_ROOT)

    return run


def test_启动脚本_不带参数_摆出能力矩阵与下一步(fabu_cli: Callable[..., RunResult]) -> None:
    result = fabu_cli()

    assert result.code == 0, result.output
    assert "官方 CLI 的现状" in result.output
    assert "浏览器辅助" in result.output
    assert "--记录发布" in result.output
    assert "Traceback" not in result.output


def test_启动脚本_记录发布_写进内容记录(home: Path, fabu_cli: Callable[..., RunResult]) -> None:
    page = initialize(home)

    result = fabu_cli("--记录发布", "001", "--平台", "抖音", "--链接", LINK)

    assert result.code == 0, result.output
    assert "已记录发布" in result.output
    assert brain.read_field(page, "阶段") == "已发布"
    assert brain.read_field(page, "发布链接") == LINK


def test_启动脚本_成片不存在_中文报错且不开浏览器(home: Path, fabu_cli: Callable[..., RunResult]) -> None:
    copy = write_copy(home)

    result = fabu_cli("--打开", "抖音", "--视频", str(home / "没有.mp4"), "--文案", str(copy))

    assert result.code == 1, result.output
    assert "找不到要发布的视频文件" in result.output
    assert "Traceback" not in result.output


def test_启动脚本_不认识的平台_中文报错(home: Path, fabu_cli: Callable[..., RunResult]) -> None:
    initialize(home)

    result = fabu_cli("--记录发布", "001", "--平台", "快手", "--链接", LINK)

    assert result.code == 1, result.output
    assert "不认识的平台" in result.output


def test_启动脚本_打开缺参数_中文用法错误(fabu_cli: Callable[..., RunResult]) -> None:
    result = fabu_cli("--打开", "抖音")

    assert result.code == 2
    assert "--视频" in result.output and "--文案" in result.output
