from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mmb import benchmark_import, brain, creation


def add_report(project: Path, content_id: str, title: str, author: str = "阿明") -> Path:
    folder = project / "output" / "reports" / f"xiaohongshu-{content_id}"
    folder.mkdir(parents=True)
    model = {
        "title": title,
        "platform": "xiaohongshu",
        "platform_label": "小红书",
        "content_id": content_id,
        "source_url": f"https://www.xiaohongshu.com/explore/{content_id}",
        "meta": [
            {"label": "作者", "value": author},
            {"label": "时长", "value": "2 分 10 秒"},
        ],
        "metrics": [
            {"label": "点赞", "value": "1.2万"},
            {"label": "收藏", "value": "8000"},
        ],
        "verdict": "这条视频先给反常识判断，再给一套能照着执行的方法。",
        "hook": {
            "name": "反常识开场",
            "insight": "先用一个与常见做法相反的判断把注意力拉住。",
            "dimensions": [{"name": "口播钩", "weight": 40, "note": "前两句直接给判断"}],
        },
        "formula": ["反常识判断", "原因", "方法", "行动"],
        "beats": [
            {"time": "0–20s", "title": "开头", "text": "给出反常识判断"},
            {"time": "20–90s", "title": "方法", "text": "拆成三步"},
        ],
        "copyable": ["开头先给判断"],
        "avoid": ["照抄原句"],
        "scope": "单条内容拆解。",
    }
    (folder / "report-model-v1.json").write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
    (folder / "teardown-v1.html").write_text(
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>拆解报告</title></head>'
        f"<body><h1>{title}</h1><p>完整报告</p></body></html>",
        encoding="utf-8",
    )
    (folder / "teardown.md").write_text(
        "| 字段 | 记录 |\n| --- | --- |\n| 发布时间 | 2026-10-11 |\n| 标签主题 | AI、提示词 |\n",
        encoding="utf-8",
    )
    return folder


class BenchmarkImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        (self.home / "产品仓库").mkdir()
        brain.write(
            self.home / ".mmb" / "brain" / "USER.md",
            brain.frontmatter({"页面": "画像", "初始化": "已完成"}) + "\n\n# 画像\n\n## 时间线\n",
        )
        self.project = self.home / "内容项目"
        self.project.mkdir()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_video_import_creates_the_author_account_and_groups_same_author(self) -> None:
        add_report(self.project, "abc123", "第一条对标视频")
        first = benchmark_import.import_existing(self.home, self.project, self.home / "产品仓库")
        self.assertEqual([(r.action, r.author) for r in first.records], [("imported", "阿明")])

        accounts, videos = creation._load(self.home)
        self.assertEqual([(row.author, row.platform, row.count) for row in accounts], [("阿明", "小红书", 1)])
        self.assertEqual([(row.title, row.author) for row in videos], [("第一条对标视频", "阿明")])
        video_page = self.home / ".mmb" / "brain" / "duibiao" / "视频-xiaohongshu-abc123.md"
        self.assertEqual(brain.read_field(video_page, "对标账号"), "账号-xiaohongshu-阿明.md")
        self.assertTrue((self.home / ".mmb" / "brain" / "duibiao" / "账号-xiaohongshu-阿明.md").is_file())
        self.assertTrue(first.records[0].report and first.records[0].report.is_file())

        again = benchmark_import.import_existing(self.home, self.project, self.home / "产品仓库")
        self.assertEqual(len(again.imported), 0)
        self.assertEqual(len(again.unchanged), 1)

        add_report(self.project, "def456", "同一作者的第二条对标视频")
        benchmark_import.import_existing(self.home, self.project, self.home / "产品仓库")
        accounts, videos = creation._load(self.home)
        self.assertEqual(len(accounts), 1)
        self.assertEqual(accounts[0].author, "阿明")
        self.assertEqual(accounts[0].count, 2)
        self.assertEqual({row.author for row in videos}, {"阿明"})


if __name__ == "__main__":
    unittest.main()
