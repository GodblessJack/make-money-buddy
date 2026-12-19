from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from mmb import insights, source_candidates, workbench_pages


class CuratedInsightTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.store = self.home / ".mmb" / "candidates" / "history.json"
        self.store.parent.mkdir(parents=True)
        self._put("c1", "以后每份内容都要多检查几次布局。", "2026-12-06T10:00:00Z")
        self._put("c2", "每次检查完都要继续优化，直到布局合理。", "2026-12-10T10:00:00Z")
        self._put("c3", "以后都用 CLI，不要用浏览器。", "2026-12-12T10:00:00Z")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _put(self, ident: str, text: str, timestamp: str) -> None:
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

    def test_repeated_candidates_form_one_insight_and_program_computes_statistics(self) -> None:
        first = insights.create_from_candidates(self.home, "内容交付前反复检查并修正布局。", ["c1"])
        self.assertEqual(first.status, "候选")
        self.assertEqual(first.occurrences[0].candidate_id, "c1")

        same = insights.add_occurrences(self.home, first.id, ["c2"])
        self.assertEqual(same.status, "反复出现")
        self.assertEqual(len(same.occurrences), 2)
        self.assertEqual(same.first_date, "2026-12-06")
        self.assertEqual(same.last_date, "2026-12-10")

    def test_confirmed_long_term_requirement_can_stand_once_and_tasks_are_excluded(self) -> None:
        confirmed = insights.create_from_candidates(
            self.home,
            "以后都通过 CLI 操作，不使用浏览器。",
            ["c3"],
            confirmed=True,
        )

        self.assertEqual(confirmed.status, "用户确认")
        insights.mark_tasks(self.home, ["c1"], reason="仅修改当前页面")
        with self.assertRaises(insights.CandidateUnavailable):
            insights.create_from_candidates(self.home, "一次性任务。", ["c1"])
        self.assertEqual([item.id for item in insights.list_insights(self.home)], [confirmed.id])

    def test_candidate_belongs_to_only_one_insight_and_merge_split_recompute(self) -> None:
        first = insights.create_from_candidates(self.home, "反复检查布局。", ["c1", "c2"])
        with self.assertRaises(insights.CandidateAlreadyAssigned):
            insights.create_from_candidates(self.home, "另一个要求。", ["c2"])
        other = insights.create_from_candidates(self.home, "使用 CLI。", ["c3"], confirmed=True)

        merged = insights.merge_insights(self.home, first.id, other.id, statement="反复检查布局并使用 CLI。")
        self.assertEqual(len(merged.occurrences), 3)
        self.assertEqual(merged.status, "用户确认")

        split = insights.split_insight(self.home, merged.id, ["c3"], statement="使用 CLI。")
        source = insights.get_insight(self.home, merged.id)
        self.assertEqual(split.status, "候选")
        self.assertEqual(len(split.occurrences), 1)
        self.assertEqual(len(source.occurrences), 2)
        self.assertEqual(source.last_date, "2026-12-10")

    def test_page_shows_curated_statement_counts_and_all_quotes(self) -> None:
        item = insights.create_from_candidates(self.home, "内容交付前反复检查并修正布局。", ["c1", "c2"])

        listing = workbench_pages.render_dongcha(self.home)
        detail = workbench_pages.render_dongcha_detail(self.home, f"{item.id}.md")

        self.assertIn("内容交付前反复检查并修正布局", listing)
        self.assertIn("出现 2 次", listing)
        self.assertIn("以后每份内容都要多检查几次布局", detail)
        self.assertIn("每次检查完都要继续优化", detail)
        self.assertNotIn("以后每份内容都要多检查几次布局。… · 我的洞察", detail)

    def test_same_source_and_content_only_count_once_and_operations_can_be_undone(self) -> None:
        first = insights.create_from_candidates(self.home, "反复检查布局。", ["c1"])
        data = json.loads(self.store.read_text(encoding="utf-8"))
        duplicate = dict(data["candidates"]["c1"])
        duplicate.update({"id": "c1-copy", "message_id": "another-message", "location": "session.jsonl:c1-copy"})
        data["candidates"]["c1-copy"] = duplicate
        self.store.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        same = insights.add_occurrences(self.home, first.id, ["c1-copy"])

        self.assertEqual(len(same.occurrences), 1)
        self.assertEqual(same.status, "候选")
        undone = insights.undo_last(self.home)
        self.assertTrue(undone["ok"])
        self.assertEqual(len(insights.get_insight(self.home, first.id).occurrences), 1)


if __name__ == "__main__":
    unittest.main()
