from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from mmb import associations, brain, brain_engine, facts, insights, knowledge, source_candidates, workbench_pages


class UnifiedSearchAndLinksTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)
        self.store = self.home / ".mmb" / "candidates" / "history.json"
        self.store.parent.mkdir(parents=True)
        self._candidate("c1", "以后每份内容都要先检查布局。", "2026-12-06T10:00:00Z")
        self._candidate("c2", "交付前都要反复检查，直到布局没有问题。", "2026-12-10T10:00:00Z")
        self._candidate("c3", "页面宽度统一用同一套尺寸。", "2026-12-11T10:00:00Z")
        self.source = facts.create_source(
            self.home,
            "口播手册",
            "# 口播手册\n\n短视频开场三秒就交代主题。\n\n第二个结论也在这里。\n",
            origin="培训资料",
            date="2026-12-01",
            acquired_at="2026-12-16",
        )
        self.fact = facts.create_fact(
            self.home,
            "短视频要在三秒内交代主题。",
            topics=("开场结构",),
            acquired_at="2026-12-16",
            sources=[
                facts.Evidence(
                    source_id=f"ziliao/{self.source.id}",
                    title="口播手册",
                    location="第一节",
                    snippet="短视频开场三秒就交代主题。",
                    date="2026-12-01",
                    acquired_at="2026-12-16",
                ),
                facts.Evidence(title="课程录音", location="01:12", snippet="三秒内让观众知道主题。", date="2026-12-02", acquired_at="2026-12-16"),
            ],
        )
        self.insight = insights.create_from_candidates(self.home, "交付前反复检查并修正布局。", ["c1", "c2"])

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _candidate(self, ident: str, text: str, timestamp: str) -> None:
        data: dict[str, Any] = json.loads(self.store.read_text(encoding="utf-8")) if self.store.exists() else {"version": 1, "candidates": {}}
        item = source_candidates.Candidate(
            id=ident,
            source="Codex",
            source_id="session.jsonl",
            message_id=ident,
            text=text,
            observed_at=timestamp,
            date=timestamp[:10],
            location=f"session.jsonl:{ident}",
            fingerprint=f"fp-{ident}",
            kind="历史消息",
            first_seen=timestamp,
            updated_at=timestamp,
        )
        candidates = data["candidates"]
        assert isinstance(candidates, dict)
        candidates[ident] = item.stored()
        self.store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def _find(self, query: str) -> list[dict[str, object]]:
        return brain_engine.search(self.home, query, limit=30)

    def test_search_finds_facts_and_insights_by_statement_origin_quote_count_and_time(self) -> None:
        fact_id = f"ziliao/facts/{self.fact.id}"
        insight_id = f"dongcha/{self.insight.id}"

        fact_queries = ("开场结构", "口播手册", "课程录音", "来源数", "2026-12-16")
        for query in fact_queries:
            found = self._find(query)
            self.assertTrue(any(row["id"] == fact_id for row in found), (query, found))

        insight_queries = ("交付前反复检查", "每份内容都要", "出现次数", "反复出现", "2026-12-10")
        for query in insight_queries:
            found = self._find(query)
            self.assertTrue(any(row["id"] == insight_id for row in found), (query, found))
        only_insights = brain_engine.search(self.home, "出现次数", types=["我的洞察"])
        self.assertTrue(only_insights)
        self.assertTrue(all(row["type"] == "我的洞察" for row in only_insights))

    def test_unified_read_returns_structured_fact_and_insight_metadata(self) -> None:
        fact = brain_engine.read_record(self.home, f"ziliao/facts/{self.fact.id}")
        insight = brain_engine.read_record(self.home, f"dongcha/{self.insight.id}")
        assert fact is not None and insight is not None

        self.assertEqual(fact["form"], "事实")
        self.assertEqual(len(fact["metadata"]["来源"]), 2)
        self.assertEqual(fact["metadata"]["主题"], ["开场结构"])
        self.assertEqual(insight["form"], "整理洞察")
        self.assertEqual(insight["metadata"]["出现次数"], "2")
        self.assertEqual(len(insight["metadata"]["出现记录"]), 2)
        self.assertEqual(insight["metadata"]["状态"], "反复出现")

    def test_backfill_does_not_invent_a_topic_for_a_curated_insight(self) -> None:
        before = {row.serial for row in knowledge.list_relations(self.home, active_only=True)}

        knowledge.backfill(self.home, notify=False)

        after = knowledge.list_relations(self.home, active_only=True)
        self.assertFalse(any(row.source == f"dongcha/{self.insight.id}" and row.serial not in before for row in after))

    def test_fact_and_insight_links_keep_evidence_and_show_in_workbench(self) -> None:
        fact_id = f"ziliao/facts/{self.fact.id}"
        insight_id = f"dongcha/{self.insight.id}"

        saved = associations.link(self.home, fact_id, insight_id, evidence="用户在同一轮要求开场三秒交代主题。")
        fact_view = workbench_pages.render_ziliao_detail(self.home, f"facts/{self.fact.id}.md")
        insight_view = workbench_pages.render_dongcha_detail(self.home, f"{self.insight.id}.md")
        related = brain_engine.related(self.home, fact_id, direction="out")

        self.assertEqual(saved["relation"], "关联")
        self.assertEqual(related[0]["evidence"], ["用户在同一轮要求开场三秒交代主题。"])
        self.assertIn("用户在同一轮要求开场三秒交代主题", fact_view)
        self.assertIn("用户在同一轮要求开场三秒交代主题", insight_view)
        self.assertTrue(brain_engine.validate(self.home)["ok"])

    def test_merge_moves_links_before_removing_old_insight_and_removed_targets_are_pruned(self) -> None:
        other = insights.create_from_candidates(self.home, "页面宽度统一。", ["c3"], confirmed=True)
        associations.link(
            self.home,
            f"dongcha/{other.id}",
            f"ziliao/facts/{self.fact.id}",
            evidence="同一套交付规则。",
        )

        merged = insights.merge_insights(self.home, self.insight.id, other.id)
        active = knowledge.list_relations(self.home, active_only=True)

        self.assertTrue(any(row.source == f"dongcha/{merged.id}" and row.target == f"ziliao/facts/{self.fact.id}" for row in active))
        self.assertFalse(any(row.source == f"dongcha/{other.id}" for row in active))
        self.assertTrue(brain_engine.validate(self.home)["ok"])

        fact_path = self.fact.path
        fact_path.unlink()
        maintained = brain_engine.maintain(self.home)
        self.assertTrue(maintained["ok"], maintained["issues"])
        self.assertFalse(any(row.target == f"ziliao/facts/{self.fact.id}" for row in knowledge.list_relations(self.home, active_only=True)))


if __name__ == "__main__":
    unittest.main()
