from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from mmb import brain, growth, knowledge, workbench_pages, xiangmu


class GrowthEngineTests(unittest.TestCase):
    def setUp(self) -> None:
        self.box = tempfile.TemporaryDirectory()
        self.home = Path(self.box.name) / "home"
        self.repo = Path(self.box.name) / "repo"
        self.home.mkdir()
        self.repo.mkdir()

    def tearDown(self) -> None:
        self.box.cleanup()

    def _project_with_source(self) -> tuple[xiangmu.Project, Path]:
        project = xiangmu.new(self.home, "口播测试", stage="制作")
        source = self.home / "Documents" / "ChatGPT" / "Koubo"
        source.mkdir(parents=True)
        (source / "口播稿.md").write_text("# 口播测试\n\n这是一份已有逐字稿。", encoding="utf-8")
        index = self.home / ".mmb" / "growth" / "codex_sources.json"
        index.parent.mkdir(parents=True)
        index.write_text(
            json.dumps(
                {"版本": 1, "项目": {project.serial: {"标题": project.title, "目录": [str(source)]}}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return project, source

    def _session(
        self,
        source: Path,
        *,
        message: str = "这个口播逐字稿开头要更直接，先留一个具体问题。",
        title: str = "口播测试文案",
    ) -> None:
        sessions = self.home / ".codex" / "sessions" / "2026" / "12" / "15"
        sessions.mkdir(parents=True)
        ident = "01a00000-0000-7000-8000-000000000001"
        rows = [
            {
                "type": "session_meta",
                "payload": {
                    "id": ident,
                    "cwd": str(source),
                    "timestamp": "2026-12-15T10:00:00+08:00",
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "<environment_context>不要导入这个系统提示</environment_context>"}],
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": message}],
                },
            },
        ]
        (sessions / f"rollout-{ident}.jsonl").write_text(
            "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
            encoding="utf-8",
        )
        (self.home / ".codex" / "session_index.jsonl").write_text(
            json.dumps({"id": ident, "thread_name": title}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def test_codex_conversation_grows_a_project_page_once(self) -> None:
        project, source = self._project_with_source()
        self._session(source)

        report = growth.tick(self.home, self.repo, mode="full", trigger="install", only=("conversations", "knowledge"))

        self.assertTrue(report.ok)
        self.assertEqual(report.steps["conversations"].changed, 1)
        pages = list((brain.folder(self.home) / "ziliao").glob("Codex对话-*.md"))
        self.assertEqual(len(pages), 1)
        text = pages[0].read_text(encoding="utf-8")
        self.assertIn("开头要更直接", text)
        self.assertNotIn("不要导入这个系统提示", text)
        self.assertEqual(brain.read_field(pages[0], "项目"), project.serial)
        self.assertEqual(brain.read_field(pages[0], "成长生成"), "Codex 对话索引")

        # 第二轮仍会写运行账本，但不会把同一段对话再复制成第二个项目资料页。
        second = growth.tick(self.home, self.repo, mode="full", trigger="heartbeat", only=("conversations",))
        self.assertTrue(second.ok)
        self.assertEqual(second.steps["conversations"].changed, 0)
        self.assertEqual(len(list((brain.folder(self.home) / "ziliao").glob("Codex对话-*.md"))), 1)
        self.assertEqual(growth.load_state(self.home)["修订"], 2)

    def test_connected_export_becomes_one_durable_work_order(self) -> None:
        export = self.home / "微信导出"
        export.mkdir()
        chat = export / "商业化四人组.txt"
        chat.write_text("小明：今天聊聊口播结构和交付。\n小红：这个案例可以用。", encoding="utf-8")
        growth.connect(self.home, str(export), "微信", "商业化四人组")

        first = growth.tick(self.home, self.repo, only=("connections",))

        self.assertTrue(first.ok)
        self.assertEqual(first.steps["connections"].changed, 1)
        jobs = growth.pending_jobs(self.home)
        self.assertEqual(len(jobs), 1)
        self.assertIn("闲聊、私聊和个人隐私一律不导入", jobs[0]["说明"])
        self.assertIn(jobs[0]["编号"], growth.agent_note(self.home))
        self.assertTrue(growth.complete_job(self.home, jobs[0]["编号"], "已整理"))
        self.assertEqual(growth.pending_jobs(self.home), [])

        second = growth.tick(self.home, self.repo, only=("connections",))
        self.assertEqual(second.steps["connections"].changed, 0)

    def test_disconnect_cancels_work_that_has_not_been_read_yet(self) -> None:
        export = self.home / "飞书导出"
        export.mkdir()
        (export / "群聊.txt").write_text("关于口播获客和成交的讨论。", encoding="utf-8")
        source = growth.connect(self.home, str(export), "飞书", "获客群")
        growth.tick(self.home, self.repo, only=("connections",))
        self.assertEqual(len(growth.pending_jobs(self.home)), 1)

        self.assertTrue(growth.disconnect(self.home, source["键"]))

        self.assertEqual(growth.pending_jobs(self.home), [])
        self.assertIn("已取消", growth.load_state(self.home)["工作单"][0]["状态"])

    def test_parent_workspace_conversations_form_their_own_project(self) -> None:
        parent = self.home / "Documents" / "ChatGPT" / "MakeMoneyBuddy"
        parent.mkdir(parents=True)
        old = xiangmu.new(self.home, "某个具体短片")
        child = parent / "output" / "film"
        child.mkdir(parents=True)
        index = self.home / ".mmb" / "growth" / "codex_sources.json"
        index.parent.mkdir(parents=True)
        index.write_text(
            json.dumps(
                {"版本": 1, "项目": {old.serial: {"标题": old.title, "目录": [str(child)]}}},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self._session(parent)

        report = growth.tick(self.home, self.repo, only=("conversations",))

        self.assertTrue(report.ok)
        projects = {project.title: project for project in xiangmu.find(self.home)}
        self.assertIn("Make Money Buddy 工作台", projects)
        created = projects["Make Money Buddy 工作台"]
        self.assertEqual(brain.read_field(created.path, "对话工作区"), str(parent.resolve()))
        page = brain.folder(self.home) / "ziliao" / f"Codex对话-{created.serial}.md"
        self.assertTrue(page.is_file())

    def test_unrelated_device_conversation_is_not_copied_into_projects(self) -> None:
        unrelated = self.home / "Documents" / "ChatGPT" / "bluePhone"
        unrelated.mkdir(parents=True)
        self._session(unrelated, message="请检测一下设备，让它显示 makemoneybuddy.com。", title="检测设备")

        growth.tick(self.home, self.repo, only=("conversations",))

        self.assertEqual(list((brain.folder(self.home) / "ziliao").glob("Codex对话-*.md")), [])
        self.assertEqual(xiangmu.find(self.home), [])

    def test_growth_page_shows_real_status_without_leaking_source_path(self) -> None:
        xiangmu.new(self.home, "一个作品")
        source = self.home / "私密导出"
        source.mkdir()
        growth.connect(self.home, str(source), "飞书", "商业化四人组")
        growth.tick(self.home, self.repo, only=("connections",))

        page = workbench_pages.render_growth(self.home)

        self.assertIn("<h1>长脑子</h1>", page)
        self.assertIn("上次长脑子", page)
        self.assertIn("立马长脑子", page)
        self.assertIn("检查清单", page)
        self.assertIn("检查已授权的新资料", page)
        self.assertIn("这里只查看上一次整理结果", page)
        self.assertIn("data-copy-prompt=", page)
        self.assertNotIn('data-run-url="/api/growth/run"', page)
        self.assertNotIn('data-status-url="/api/growth/status"', page)
        self.assertIn("function fallbackCopy", page)
        self.assertNotIn("导入所选", page)
        self.assertNotIn("忽略所选", page)
        self.assertNotIn('name="candidate"', page)
        self.assertNotIn("/api/growth/review", page)
        self.assertNotIn(str(source), page)

    def test_removed_generated_page_withdraws_its_dangling_relation(self) -> None:
        page = brain.folder(self.home) / "dongcha" / "001.md"
        page.parent.mkdir(parents=True)
        brain.write(
            page,
            brain.frontmatter(
                {"type": "concept", "页面": "洞察", "标题": "真人持续出镜", "原话": "真人要一直出镜。", "写回": "表达原则"}
            )
            + "\n\n# 真人持续出镜\n",
            sync=False,
        )
        knowledge.backfill(self.home, notify=False)
        relation = knowledge.list_relations(self.home, active_only=True)[0]
        page.unlink()

        self.assertEqual(knowledge.prune_missing(self.home), 1)
        kept = knowledge.list_relations(self.home, active_only=False)
        self.assertEqual(kept[0].serial, relation.serial)
        self.assertFalse(kept[0].active)
        self.assertTrue(kept[0].path.exists())


if __name__ == "__main__":
    unittest.main()


class GrowthWindowsPathTests(unittest.TestCase):
    """Windows 上 pytest 的临时目录在 AppData 下：排除项只比对连接文件夹内部的相对路径。"""

    def setUp(self) -> None:
        self.box = tempfile.TemporaryDirectory()
        self.home = Path(self.box.name) / "home"
        self.repo = Path(self.box.name) / "repo"
        self.home.mkdir()
        self.repo.mkdir()

    def tearDown(self) -> None:
        self.box.cleanup()

    def test_connected_folder_inside_a_skipped_dir_name_still_scans(self) -> None:
        export = self.home / "AppData" / "微信导出"
        export.mkdir(parents=True)
        chat = export / "商业化四人组.txt"
        chat.write_text("小明：聊聊口播结构。\n小红：这个案例可以用。", encoding="utf-8")
        growth.connect(self.home, str(export), "微信", "商业化四人组")

        first = growth.tick(self.home, self.repo, only=("connections",))

        self.assertTrue(first.ok)
        self.assertEqual(first.steps["connections"].changed, 1)
        self.assertEqual(len(growth.pending_jobs(self.home)), 1)


if __name__ == "__main__":
    unittest.main()
