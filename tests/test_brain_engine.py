from __future__ import annotations

import tempfile
import tarfile
import os
import subprocess
import sys
from collections.abc import Sequence
from unittest import mock
import unittest
from pathlib import Path

from mmb import atomic, brain, brain_engine, knowledge


class BrainEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def page(self, domain: str, name: str, fields: dict[str, str | Sequence[str]], body: str) -> Path:
        path = brain.folder(self.home) / domain / name
        path.parent.mkdir(parents=True, exist_ok=True)
        brain.write(path, brain.frontmatter(fields) + "\n\n" + body, sync=False)
        return path

    def test_exact_read_is_not_a_search_and_cannot_escape_the_brain(self) -> None:
        self.page("shengyi", "main.md", {"页面": "我的生意", "标题": "我的生意"}, "# 定位\n\n服务知识付费博主。\n")

        record = brain_engine.read_record(self.home, "shengyi/main")

        assert record is not None
        self.assertEqual(record["type"], "我的生意")
        self.assertIn("服务知识付费博主", record["text"])
        self.assertIsNone(brain_engine.read_record(self.home, "../outside"))

    def test_search_slices_current_pages_and_filters_existing_types(self) -> None:
        self.page(
            "zhuizigao",
            "001.md",
            {"页面": "逐字稿", "标题": "AI 工作台", "标签": ["工作台"], "来源": "对话"},
            "# 开头\n\n很多人以为 AI 工作台只是聊天。\n\n# 正文\n\n交付速度来自固定的流程。\n",
        )
        self.page("xuanti", "001.md", {"页面": "选题", "标题": "蓝鲸工作台选题"}, "# 理由\n\n蓝鲸工作台可以复用流程。\n")

        all_hits = brain_engine.search(self.home, "蓝鲸工作台")
        scripts = brain_engine.search(self.home, "工作台", types=["逐字稿"])

        self.assertEqual({hit["type"] for hit in all_hits}, {"逐字稿", "选题"})
        self.assertTrue(scripts)
        self.assertTrue(all(hit["type"] == "逐字稿" for hit in scripts))
        self.assertIn("section", scripts[0])
        self.assertTrue(scripts[0]["excerpt"])
        self.assertFalse(list((self.home / ".mmb").rglob("*index*")))

    def test_page_change_is_visible_to_the_next_search_without_rebuilding(self) -> None:
        path = self.page("ziliao", "one.md", {"页面": "资料", "标题": "旧标题"}, "# 结论\n\n旧蓝鲸。\n")
        before = brain_engine.search(self.home, "旧蓝鲸")
        brain.write(path, brain.frontmatter({"页面": "资料", "标题": "新标题"}) + "\n\n# 结论\n\n新白虎。\n", sync=False)

        self.assertTrue(before)
        self.assertFalse(brain_engine.search(self.home, "旧蓝鲸"))
        self.assertTrue(brain_engine.search(self.home, "新白虎"))

    def test_related_returns_direction_depth_and_original_evidence(self) -> None:
        source = self.page("dongcha", "004.md", {"页面": "洞察", "编号": "004", "标题": "保持真人在场"}, "# 洞察\n")
        node = knowledge.ensure_node(self.home, title="主画面持续出现本人")
        relation = knowledge.connect(
            self.home,
            source="dongcha/004",
            relation="支持",
            target=node.id,
            evidence="原话：主画面最好一直显示。",
        )

        rows = brain_engine.related(self.home, node.id, direction="in", depth=2)

        self.assertEqual(rows[0]["serial"], relation.serial)
        self.assertEqual(rows[0]["direction"], "in")
        self.assertEqual(rows[0]["evidence"], ["原话：主画面最好一直显示。"])
        self.assertTrue(source.exists())

    def test_backfill_adds_evidence_without_erasing_agent_or_user_evidence(self) -> None:
        self.page("dongcha", "004.md", {"页面": "洞察", "编号": "004", "标题": "定位要求", "写回": "账号档案·定位", "原话": "我要服务知识付费博主"}, "# 洞察\n")
        node = knowledge.ensure_node(self.home, title="账号档案·定位")
        relation = knowledge.connect(
            self.home,
            source="dongcha/004",
            relation="属于",
            target=node.id,
            evidence="用户原话：我要服务知识付费博主",
            source_name="原话核对",
        )

        knowledge.backfill(self.home, notify=False)
        again = knowledge.list_relations(self.home, active_only=True)[0]

        self.assertEqual(again.serial, relation.serial)
        self.assertIn("用户原话：我要服务知识付费博主", again.evidence)
        self.assertGreaterEqual(len(again.evidence), 1)

    def test_maintenance_validates_records_and_writes_atomically(self) -> None:
        path = self.page("xiangmu", "p001.md", {"页面": "项目", "编号": "p001", "标题": "测试项目"}, "# 项目\n")
        atomic.write(path, path.read_bytes())

        report = brain_engine.maintain(self.home)

        self.assertTrue(report["ok"], report["issues"])
        self.assertFalse(list(path.parent.glob("*.tmp")))
        self.assertFalse(list(path.parent.glob(".*.tmp")))

    def test_versioned_write_detects_a_concurrent_change(self) -> None:
        self.page("shengyi", "main.md", {"页面": "我的生意", "标题": "我的生意"}, "# 定位\n\n第一版。\n")
        first = brain_engine.read_record(self.home, "shengyi/main")
        assert first is not None
        saved = brain_engine.write_record(
            self.home,
            "shengyi/main",
            brain.frontmatter({"页面": "我的生意", "标题": "我的生意"}) + "\n\n# 定位\n\n第二版。\n",
            expected_version=first["version"],
        )

        with self.assertRaises(brain_engine.ConflictError):
            brain_engine.write_record(
                self.home,
                "shengyi/main",
                brain.frontmatter({"页面": "我的生意", "标题": "我的生意"}) + "\n\n# 定位\n\n另一个任务基于旧版写入。\n",
                expected_version=first["version"],
            )
        current = brain_engine.read_record(self.home, "shengyi/main")
        assert current is not None
        self.assertEqual(current["version"], saved["version"])
        self.assertIn("第二版", current["text"])

    def test_snapshot_contains_records_and_verifiable_manifest(self) -> None:
        self.page("shengyi", "main.md", {"页面": "我的生意", "标题": "我的生意"}, "# 定位\n\n保留我。\n")

        archive = brain_engine.snapshot(self.home, label="迁移前")

        self.assertTrue(archive.is_file())
        with tarfile.open(archive, "r:gz") as bundle:
            names = bundle.getnames()
            self.assertIn("manifest.json", names)
            self.assertIn("brain/shengyi/main.md", names)

    def test_restore_verifies_snapshot_and_keeps_a_rollback(self) -> None:
        path = self.page("shengyi", "main.md", {"页面": "我的生意", "标题": "我的生意"}, "# 定位\n\n原始内容。\n")
        archive = brain_engine.snapshot(self.home, label="恢复测试")
        brain.write(path, brain.frontmatter({"页面": "我的生意", "标题": "我的生意"}) + "\n\n# 定位\n\n后来改坏。\n", sync=False)

        result = brain_engine.restore_snapshot(self.home, archive)

        self.assertTrue(result["ok"], result["issues"])
        self.assertGreaterEqual(result["restored"], 1)
        self.assertIn("原始内容", path.read_text(encoding="utf-8"))
        self.assertTrue(Path(result["rollback"]).is_file())

    def test_restore_write_failure_does_not_delete_records_missing_from_snapshot(self) -> None:
        path = self.page("shengyi", "main.md", {"页面": "我的生意", "标题": "我的生意"}, "# 定位\n\n原始内容。\n")
        archive = brain_engine.snapshot(self.home, label="失败测试")
        extra = self.page("ziliao", "later.md", {"页面": "资料", "标题": "快照后新增"}, "# 资料\n\n不能先删。\n")
        calls = 0

        def fail_second(target: Path, data: bytes) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("模拟磁盘写入失败")
            atomic.write(target, data)

        with mock.patch.object(atomic, "write", side_effect=fail_second):
            with self.assertRaises(OSError):
                brain_engine.restore_snapshot(self.home, archive)

        self.assertTrue(extra.exists(), "恢复中途失败时，不能先删除快照外旧记录")
        self.assertIn("不能先删", extra.read_text(encoding="utf-8"))

    def test_writing_process_finishes_pending_maintenance_before_exit(self) -> None:
        script = (
            "from pathlib import Path\n"
            "from mmb import brain\n"
            f"home=Path({str(self.home)!r})\n"
            "p=brain.folder(home)/'dongcha'/'009.md'\n"
            "brain.write(p, brain.frontmatter({'页面':'洞察','编号':'009','标题':'保持本人出镜','写回':'账号档案·定位','原话':'保持本人出镜'})+'\\n\\n# 洞察\\n')\n"
        )
        env = dict(os.environ)
        env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
        done = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=20)

        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse(brain_engine.pending(self.home).exists())
        self.assertTrue(knowledge.list_relations(self.home, active_only=True))


if __name__ == "__main__":
    unittest.main()
