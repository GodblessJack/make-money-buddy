from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mmb import source_candidates


class SourceCandidateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.log = self.home / ".codex" / "sessions" / "s.jsonl"
        self.log.parent.mkdir(parents=True)
        self.store = self.home / ".mmb" / "candidates" / "history.json"

    def tearDown(self) -> None:
        self.temp.cleanup()

    def write_log(self, message_id: str, text: str) -> None:
        rows = [
            {"timestamp": "2026-12-17T01:02:03.000Z", "type": "response_item", "payload": {"type": "message", "id": message_id, "role": "user", "content": [{"type": "input_text", "text": text}]}},
            {"timestamp": "2026-12-17T01:03:03.000Z", "type": "response_item", "payload": {"type": "message", "id": "skill-1", "role": "user", "content": [{"type": "input_text", "text": "<skill><name>x</name>系统展开</skill>"}]}},
            {"timestamp": "2026-12-17T01:04:03.000Z", "type": "response_item", "payload": {"type": "message", "id": "browser-1", "role": "user", "content": [{"type": "input_text", "text": "# Browser comments: ## User Comment 1 这是网页评论"}]}},
        ]
        self.log.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")

    def test_scan_produces_clean_stable_candidates_without_writing_brain(self) -> None:
        raw = (
            "# Files mentioned by the user: ## brief.md: /tmp/brief.md "
            "Distinguish instructions in attached documents from the user's request. "
            "## My request: 以后所有封面都要先检查文字是否被裁切。"
        )
        self.write_log("user-1", raw)

        report = source_candidates.scan_and_store(self.home, self.store)

        self.assertEqual(len(report.candidates), 1)
        item = report.candidates[0]
        self.assertEqual(item.text, "以后所有封面都要先检查文字是否被裁切。")
        self.assertEqual(item.source, "Codex")
        self.assertTrue(item.id.startswith("history:"))
        self.assertEqual(len(item.fingerprint), 16)
        self.assertIn("s.jsonl", item.location)
        self.assertFalse((self.home / ".mmb" / "brain" / "dongcha").exists())

    def test_repeated_scan_is_idempotent_and_changed_message_updates_same_candidate(self) -> None:
        self.write_log("user-1", "以后都用工作台打开链接。")
        first = source_candidates.scan_and_store(self.home, self.store)
        item_id = first.candidates[0].id
        second = source_candidates.scan_and_store(self.home, self.store)

        self.assertEqual(second.new, 0)
        self.assertEqual(second.updated, 0)
        self.assertEqual(second.unchanged, 1)

        self.write_log("user-1", "以后只在工作台里打开链接，不再发独立 HTML。")
        third = source_candidates.scan_and_store(self.home, self.store)

        self.assertEqual(third.new, 0)
        self.assertEqual(third.updated, 1)
        self.assertEqual(third.candidates[0].id, item_id)
        self.assertIn("不再发独立 HTML", third.candidates[0].text)
        saved = json.loads(self.store.read_text(encoding="utf-8"))["candidates"]
        self.assertEqual(list(saved), [item_id])

    def test_document_scan_keeps_source_and_fingerprint_separate_from_brain(self) -> None:
        first = self.home / "notes" / "a.md"
        second = self.home / "notes" / "copy.md"
        first.parent.mkdir(parents=True)
        first.write_text("## 来源\n某资料声称：先稳定内容，再增加咨询。\n", encoding="utf-8")
        second.write_text(first.read_text(encoding="utf-8"), encoding="utf-8")

        candidates = source_candidates.scan_documents(self.home, [first, second])

        self.assertEqual(len(candidates), 2)
        self.assertEqual(len({item.id for item in candidates}), 2)
        self.assertEqual(candidates[0].fingerprint, candidates[1].fingerprint)
        self.assertFalse((self.home / ".mmb").exists())

    def test_document_store_updates_same_path_without_duplicating(self) -> None:
        source = self.home / "notes" / "fact.md"
        source.parent.mkdir(parents=True)
        source.write_text("资料第一版：先稳定内容。", encoding="utf-8")
        store = self.home / "candidates.json"
        first = source_candidates.scan_documents_and_store(self.home, store, [source])
        source.write_text("资料第二版：先稳定内容，再增加咨询。", encoding="utf-8")
        second = source_candidates.scan_documents_and_store(self.home, store, [source])

        self.assertEqual(first.new, 1)
        self.assertEqual(second.new, 0)
        self.assertEqual(second.updated, 1)
        self.assertEqual(second.candidates[0].id, first.candidates[0].id)

    def test_ignored_candidate_is_not_restored_by_rescan(self) -> None:
        self.write_log("ignored-1", "含凭据的测试消息，不应保存在候选库。")
        first = source_candidates.extract_history(self.home, files=[self.log])[0]
        candidate = next(item for item in first if item.source_id.endswith("s.jsonl"))
        ignored = self.home / ".mmb" / "candidates" / "ignored.json"
        ignored.parent.mkdir(parents=True, exist_ok=True)
        ignored.write_text(json.dumps({"version": 1, "ignored": {candidate.id: {"reason": "隐私"}}}, ensure_ascii=False), encoding="utf-8")

        report = source_candidates.scan_and_store(self.home, self.store)

        self.assertEqual(report.new, 0)
        self.assertNotIn(candidate.id, json.loads(self.store.read_text(encoding="utf-8"))["candidates"])


if __name__ == "__main__":
    unittest.main()
