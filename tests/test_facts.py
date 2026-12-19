from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import brain, brain_engine, facts, workbench_pages


class FactsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)
        self.source = facts.create_source(
            self.home,
            "内容交付手册",
            "# 内容交付手册\n\n## 检查\n\n交付之前必须检查三遍布局。\n\n## 选题\n\n每期视频只讲一个核心问题。\n",
            origin="工作坊资料",
            date="2026-12-01",
            acquired_at="2026-12-16",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def evidence(self, *, source_id: str = "", title: str = "", location: str = "", snippet: str = "", date: str = "") -> facts.Evidence:
        return facts.Evidence(
            source_id=source_id,
            title=title,
            location=location,
            snippet=snippet,
            date=date,
            acquired_at="2026-12-16",
        )

    def test_one_document_creates_independent_facts_and_remains_a_source(self) -> None:
        source_id = f"ziliao/{self.source.id}"
        first = facts.create_fact(
            self.home,
            "内容交付前必须检查三遍布局。",
            topics=("交付", "质量检查"),
            acquired_at="2026-12-16",
            sources=[
                self.evidence(
                    source_id=source_id,
                    title="内容交付手册",
                    location="检查",
                    snippet="交付之前必须检查三遍布局。",
                    date="2026-12-01",
                )
            ],
        )
        second = facts.create_fact(
            self.home,
            "每期视频只讲一个核心问题。",
            topics=("选题",),
            acquired_at="2026-12-16",
            sources=[self.evidence(source_id=source_id, title="内容交付手册", location="选题", snippet="每期视频只讲一个核心问题。", date="2026-12-01")],
        )

        self.assertEqual([item.id for item in facts.list_facts(self.home)], [first.id, second.id])
        self.assertEqual([item.id for item in facts.list_sources(self.home)], [self.source.id])
        self.assertIn("交付之前必须检查三遍布局", self.source.path.read_text(encoding="utf-8"))
        self.assertEqual(first.sources[0].date, "2026-12-01")
        self.assertEqual(first.sources[0].acquired_at, "2026-12-16")

    def test_multiple_sources_merge_without_duplicating_and_conflicting_claims_stay_separate(self) -> None:
        first = facts.create_fact(self.home, "短视频要在三秒内说清主题。", sources=[self.evidence(title="来源甲", location="第 2 段", snippet="三秒内说清主题。")])
        same = facts.add_sources(
            self.home,
            first.id,
            [self.evidence(title="来源乙", location="01:12", snippet="短视频开场三秒就交代主题。")],
        )
        again = facts.add_sources(self.home, first.id, [self.evidence(title="来源乙", location="01:12", snippet="短视频开场三秒就交代主题。")])
        conflict = facts.create_fact(
            self.home,
            "短视频可以到第五秒才交代主题。",
            topics=("开场",),
            sources=[self.evidence(title="来源丙", location="第三节", snippet="主题可以第五秒出现。")],
        )

        self.assertEqual(len(same.sources), 2)
        self.assertEqual(len(again.sources), 2)
        self.assertEqual(len(facts.list_facts(self.home)), 2)
        self.assertIn("第五秒", conflict.statement)

    def test_unknown_dates_and_sources_stay_empty_instead_of_being_invented(self) -> None:
        item = facts.create_fact(self.home, "这是一条来源尚未补齐的事实。")

        self.assertEqual(item.acquired_at, "")
        self.assertEqual(item.sources, ())
        detail = workbench_pages.render_ziliao_detail(self.home, f"facts/{item.id}.md")
        self.assertIn("来源未记录", detail)

    def test_workbench_distinguishes_facts_from_source_documents(self) -> None:
        item = facts.create_fact(
            self.home,
            "每期视频只讲一个核心问题。",
            topics=("选题",),
            acquired_at="2026-12-16",
            sources=[self.evidence(source_id=f"ziliao/{self.source.id}", title="内容交付手册", location="选题", snippet="每期视频只讲一个核心问题。", date="2026-12-01")],
        )

        listing = workbench_pages.render_ziliao(self.home)
        detail = workbench_pages.render_ziliao_detail(self.home, f"facts/{item.id}.md")
        source_detail = workbench_pages.render_ziliao_detail(self.home, f"{self.source.id}.md")

        self.assertIn("每期视频只讲一个核心问题", listing)
        self.assertIn("来源资料 · 尚未抽成事实", listing)
        self.assertIn("已整理 1 条事实 · 1 份来源资料", listing)
        self.assertIn("内容交付手册", detail)
        self.assertIn("检查", source_detail)
        self.assertIn("来源资料", source_detail)

    def test_unified_search_finds_fact_by_statement_topic_and_source(self) -> None:
        item = facts.create_fact(
            self.home,
            "每期视频只讲一个核心问题。",
            topics=("选题结构",),
            acquired_at="2026-12-16",
            sources=[self.evidence(source_id=f"ziliao/{self.source.id}", title="内容交付手册", location="选题", snippet="每期视频只讲一个核心问题。", date="2026-12-01")],
        )

        for query in ("核心问题", "选题结构", "内容交付手册", "选题"):
            found = brain_engine.search(self.home, query)
            self.assertTrue(any(row["id"] == f"ziliao/facts/{item.id}" for row in found), (query, found))

    def test_explicit_relation_has_evidence_and_remains_readable(self) -> None:
        first = facts.create_fact(self.home, "每期视频只讲一个核心问题。")
        second = facts.create_fact(self.home, "一个核心问题通常可以拆成三步讲清。")

        relation = facts.link(self.home, first.id, f"ziliao/facts/{second.id}", "两者在选题会上一起出现。")
        related = facts.related_records(self.home, facts.get_fact(self.home, first.id))
        checked = brain_engine.validate(self.home)

        self.assertEqual(relation["relation"], "参考")
        self.assertTrue(any(row["target"] == f"ziliao/facts/{second.id}" for row in related))
        self.assertTrue(checked["ok"], checked["issues"])


if __name__ == "__main__":
    unittest.main()
