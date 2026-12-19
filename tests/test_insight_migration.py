from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mmb import brain, brain_engine, insight_migration, insights, knowledge


class InsightMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)
        self._legacy("001", "不要用浏览器，用 cli", "2026-12-04")
        self._legacy("002", "以后都通过 skill 操作，不要用浏览器", "2026-12-06")
        self._legacy("003", "所有链接都必须打开工作台显示", "2026-12-07")
        self._legacy("004", "把这一版视频第 11 秒画面换成新的", "2026-12-08")
        self._legacy("005", "呃，没问题。", "2026-12-09")
        self._legacy("006", "还没有纳入这次整理的一条旧记录", "2026-12-10")
        node = knowledge.ensure_node(self.home, title="Agent 操作方式")
        knowledge.connect(self.home, source="dongcha/001", relation="属于", target=node.id, evidence="原话：不要用浏览器，用 cli")
        self.decisions = {
            "groups": [
                {
                    "key": "cli-only",
                    "statement": "操作优先使用对应的 CLI 或 Skill，不使用浏览器。",
                    "confirmed": False,
                    "legacy_ids": ["001", "002"],
                },
                {
                    "key": "workbench-links",
                    "statement": "发送链接时直接打开工作台显示。",
                    "confirmed": True,
                    "legacy_ids": ["003"],
                },
            ],
            "tasks": [{"legacy_id": "004", "reason": "只修改当前作品"}],
            "ignored": ["005"],
        }

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _legacy(self, identifier: str, quote: str, date: str) -> None:
        path = brain.folder(self.home) / "dongcha" / f"{identifier}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = {
            "页面": "洞察",
            "编号": identifier,
            "标题": quote[:30],
            "原话": quote,
            "类别": "要求",
            "日期": date,
            "规则": "单次",
            "来源": "历史对话",
            "对话": f"Codex · {date} · 对话 test",
        }
        brain.write(path, brain.frontmatter(fields) + "\n\n# 洞察\n", sync=False)

    def test_plan_is_read_only_and_lists_pending_pages(self) -> None:
        before = {path.name: path.read_bytes() for path in (brain.folder(self.home) / "dongcha").glob("*.md")}

        plan = insight_migration.prepare_plan(self.home, self.decisions)

        self.assertEqual(len(plan["groups"]), 2)
        self.assertEqual(plan["pending"], ["006"])
        self.assertEqual(len(plan["tasks"]), 1)
        self.assertEqual(plan["ignored"][0]["legacy_id"], "005")
        after = {path.name: path.read_bytes() for path in (brain.folder(self.home) / "dongcha").glob("*.md")}
        self.assertEqual(before, after)

    def test_apply_groups_occurrences_archives_old_pages_moves_links_and_is_idempotent(self) -> None:
        result = insight_migration.apply_plan(self.home, self.decisions)
        curated = {item.origin_key: item for item in insights.list_insights(self.home)}

        self.assertTrue(result["ok"], result["issues"])
        self.assertEqual(set(curated), {"insight-migration:cli-only", "insight-migration:workbench-links"})
        cli = curated["insight-migration:cli-only"]
        self.assertEqual(len(cli.occurrences), 2)
        self.assertEqual(cli.status, "反复出现")
        self.assertEqual(cli.first_date, "2026-12-04")
        self.assertEqual(cli.last_date, "2026-12-06")
        self.assertEqual(curated["insight-migration:workbench-links"].status, "用户确认")
        folder = brain.folder(self.home) / "dongcha"
        self.assertTrue((folder / "006.md").is_file())
        for identifier in ("001", "002", "003", "004", "005"):
            self.assertFalse((folder / f"{identifier}.md").exists())
        run_dir = Path(result["snapshot"]).parent.parent / "migrations" / "insights" / result["run"]
        self.assertIn("不要用浏览器", (run_dir / "legacy" / "001.md").read_text(encoding="utf-8"))
        tasks = json.loads((self.home / ".mmb" / "candidates" / "tasks.json").read_text(encoding="utf-8"))["tasks"]
        self.assertIn("legacy:004", tasks)
        active = knowledge.list_relations(self.home, active_only=True)
        self.assertTrue(any(row.source == f"dongcha/{cli.id}" for row in active))
        self.assertFalse(any(row.source == "dongcha/001" for row in active))
        manifest = json.loads((self.home / ".mmb" / "migrations" / "insights" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["legacy"]["001"]["target"], f"dongcha/{cli.id}")
        self.assertEqual(manifest["legacy"]["004"]["status"], "任务")

        before = {path.name: path.read_bytes() for path in folder.glob("*.md")}
        again = insight_migration.apply_plan(self.home, self.decisions)
        after = {path.name: path.read_bytes() for path in folder.glob("*.md")}

        self.assertFalse(again["changed"])
        self.assertEqual(before, after)
        self.assertEqual(len(insights.list_insights(self.home)), 2)

    def test_undo_restores_old_pages_relations_and_task_store(self) -> None:
        result = insight_migration.apply_plan(self.home, self.decisions)

        undone = insight_migration.undo_last_run(self.home)

        self.assertTrue(undone["ok"], undone["issues"])
        folder = brain.folder(self.home) / "dongcha"
        self.assertTrue((folder / "001.md").is_file())
        self.assertTrue((folder / "004.md").is_file())
        self.assertEqual(insights.list_insights(self.home), [])
        self.assertFalse((self.home / ".mmb" / "candidates" / "tasks.json").exists())
        active = knowledge.list_relations(self.home, active_only=True)
        self.assertTrue(any(row.source == "dongcha/001" for row in active))
        self.assertTrue(result["run"])
        self.assertTrue(brain_engine.validate(self.home)["ok"])

    def test_import_key_prevents_duplicate_creation_after_interruption(self) -> None:
        occurrence = insights.Occurrence("legacy:901", "以后都在工作台里看结果。", "2026-12-11", "2026-12-11", "对话", "dongcha/901.md", "dongcha/901.md", "abc")

        first = insights.import_occurrences(self.home, "结果都在工作台里查看。", [occurrence], confirmed=True, origin_key="retry:901")
        second = insights.import_occurrences(self.home, "结果都在工作台里查看。", [occurrence], confirmed=True, origin_key="retry:901")

        self.assertEqual(first.id, second.id)
        self.assertEqual(len(insights.list_insights(self.home)), 1)


if __name__ == "__main__":
    unittest.main()
