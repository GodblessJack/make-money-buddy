from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mmb import brain, brain_engine, facts, source_migration


class SourceMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)
        self.plain = brain.folder(self.home) / "ziliao" / "legacy.md"
        self.plain.parent.mkdir(parents=True, exist_ok=True)
        self.plain.write_text("# 旧资料\n\n交付前必须检查三遍布局。\n\n另一条保留原文。\n", encoding="utf-8")
        self.meta = brain.folder(self.home) / "ziliao" / "handbook.md"
        self.meta.write_text(
            brain.frontmatter({"页面": "资料", "标题": "工作手册", "来源": "团队资料"})
            + "\n\n# 工作手册\n\n每期视频只讲一个核心问题。\n",
            encoding="utf-8",
        )
        self.decisions = {
            "facts": [
                {
                    "key": "check-layout",
                    "statement": "交付前必须检查三遍布局。",
                    "topics": ["交付", "质量检查"],
                    "acquired_at": "2026-12-16",
                    "sources": [
                        {
                            "source_id": "ziliao/legacy",
                            "title": "旧资料",
                            "location": "第 1 段",
                            "snippet": "交付前必须检查三遍布局。",
                            "date": "",
                            "acquired_at": "2026-12-16",
                        }
                    ],
                }
            ]
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_register_marks_sources_without_changing_original_text_and_is_idempotent(self) -> None:
        result = source_migration.register_sources(self.home)

        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(result["registered"], 2)
        plain = self.plain.read_text(encoding="utf-8")
        meta = self.meta.read_text(encoding="utf-8")
        self.assertEqual(brain.read_field(self.plain, "记录形式"), "知识来源")
        self.assertEqual(brain.read_field(self.meta, "记录形式"), "知识来源")
        self.assertIn("# 旧资料\n\n交付前必须检查三遍布局。\n\n另一条保留原文。\n", plain)
        self.assertIn("# 工作手册\n\n每期视频只讲一个核心问题。\n", meta)
        self.assertTrue(Path(result["snapshot"]).is_file())

        before = {path: path.read_bytes() for path in (self.plain, self.meta)}
        again = source_migration.register_sources(self.home)

        self.assertFalse(again["changed"])
        self.assertEqual(before, {path: path.read_bytes() for path in (self.plain, self.meta)})

    def test_extraction_keeps_provenance_unextracted_sources_and_retry_idempotency(self) -> None:
        source_migration.register_sources(self.home)

        first = source_migration.apply_facts(self.home, self.decisions)
        second = source_migration.apply_facts(self.home, self.decisions)
        stored = facts.list_facts(self.home)
        state = source_migration.status(self.home)
        workbench = __import__("mmb.workbench_pages", fromlist=["render_ziliao"]).render_ziliao(self.home)

        self.assertTrue(first["ok"], first["issues"])
        self.assertTrue(first["changed"])
        self.assertFalse(second["changed"])
        self.assertEqual(len(stored), 1)
        self.assertEqual(stored[0].sources[0].source_id, "ziliao/legacy")
        self.assertEqual(stored[0].sources[0].date, "")
        self.assertEqual(stored[0].sources[0].location, "第 1 段")
        self.assertEqual(state["registered"], 2)
        self.assertEqual(state["extracted_sources"], 1)
        self.assertEqual(state["unextracted"], ["ziliao/handbook"])
        self.assertIn("已整理 1 条事实", workbench)
        self.assertIn("来源资料 · 尚未抽成事实", workbench)

    def test_undo_restores_each_batch_to_the_snapshot_before_it(self) -> None:
        registered = source_migration.register_sources(self.home)
        extracted = source_migration.apply_facts(self.home, self.decisions)

        undo_facts = source_migration.undo_last_run(self.home)

        self.assertTrue(undo_facts["ok"], undo_facts["issues"])
        self.assertEqual(facts.list_facts(self.home), [])
        self.assertEqual(brain.read_field(self.plain, "记录形式"), "知识来源")
        self.assertTrue(Path(extracted["snapshot"]).is_file())

        undo_register = source_migration.undo_last_run(self.home)

        self.assertTrue(undo_register["ok"], undo_register["issues"])
        self.assertIsNone(brain.read_field(self.plain, "记录形式"))
        self.assertTrue(Path(registered["snapshot"]).is_file())
        manifest = json.loads((self.home / ".mmb" / "migrations" / "sources" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["sources"], {})
        self.assertTrue(brain_engine.validate(self.home)["ok"])

    def test_origin_key_reuses_existing_fact_when_manifest_is_lost_midway(self) -> None:
        source_migration.register_sources(self.home)
        source_migration.apply_facts(self.home, self.decisions)
        manifest = self.home / ".mmb" / "migrations" / "sources" / "manifest.json"
        broken = json.loads(manifest.read_text(encoding="utf-8"))
        broken["facts"] = {}
        manifest.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")

        again = source_migration.apply_facts(self.home, self.decisions)

        self.assertEqual(len(facts.list_facts(self.home)), 1)
        self.assertTrue(again["changed"])
if __name__ == "__main__":
    unittest.main()
