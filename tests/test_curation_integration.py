from __future__ import annotations

import json
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from mmb import brain, caifang, dongcha, facts, growth, insights, source_candidates, workbench_pages


REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "skills" / "rukou" / "mmb-zhangnaozi" / "scripts" / "zhangnaozi.py"


class CurationIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)
        self.log = self.home / ".codex" / "sessions" / "s.jsonl"
        self.log.parent.mkdir(parents=True)
        rows = [
            {
                "timestamp": "2026-12-17T01:02:03.000Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "id": "m1",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "<skill>展开包装</skill>"}],
                },
            },
            {
                "timestamp": "2026-12-17T01:03:03.000Z",
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "id": "m2",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "以后每份内容交付前都检查三遍布局。"}],
                },
            },
        ]
        self.log.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def run_script(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--home", str(self.home), *args],
            cwd=REPO,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        if check and done.returncode != 0:
            self.fail(f"脚本失败：{done.stderr}\n{done.stdout}")
        return done

    def test_scan_updates_candidates_only_and_agent_entry_creates_formal_insight(self) -> None:
        scanned = json.loads(self.run_script("scan").stdout)
        listed = json.loads(self.run_script("candidates").stdout)

        self.assertEqual(scanned["new"], 1)
        self.assertIn("没有创建正式事实或洞察", scanned["written"])
        self.assertEqual(len(listed), 1)
        self.assertIn("检查三遍布局", listed[0]["text"])
        self.assertEqual(list((brain.folder(self.home) / "dongcha").glob("*.md")), [])
        self.assertFalse((brain.folder(self.home) / "ziliao" / "facts").exists())

        candidate_id = listed[0]["id"]
        created = json.loads(
            self.run_script(
                "insights",
                "create",
                "内容交付前反复检查布局并修正。",
                "--candidate",
                candidate_id,
                "--confirmed",
            ).stdout
        )
        status = json.loads(self.run_script("status").stdout)

        self.assertEqual(created["id"], "i001")
        self.assertEqual(created["status"], "用户确认")
        self.assertEqual(status["我的洞察"]["条数"], 1)
        self.assertEqual(status["候选"]["已归入洞察"], 1)

    def test_ignore_keeps_candidate_but_excludes_it_from_formal_memory_and_undo_restores(self) -> None:
        candidate = source_candidates.store_text_candidate(
            self.home,
            "系统自动展开的一段技能说明。",
            source="Codex",
            source_id="s.jsonl",
            message_id="noise-1",
            kind="历史消息",
        )
        assert candidate is not None
        insights.mark_ignored(self.home, [candidate.id], reason="系统包装")

        with self.assertRaises(insights.CandidateUnavailable):
            insights.create_from_candidates(self.home, "不应进入洞察。", [candidate.id], confirmed=True)
        listed = json.loads(self.run_script("candidates", "--all").stdout)
        self.assertTrue(any(row["id"] == candidate.id and row["state"] == "已忽略" for row in listed))
        insights.undo_last(home=self.home)
        self.assertEqual(insights.list_insights(self.home), [])

    def test_finish_records_the_agent_round_for_the_read_only_workbench(self) -> None:
        finished = json.loads(
            self.run_script("finish", "--summary", "整理了两条事实和一条洞察。", "--changed", "3").stdout
        )
        state = growth.load_state(self.home)
        page = workbench_pages.render_growth(self.home)

        self.assertTrue(finished["ok"])
        self.assertEqual(finished["changed"], 3)
        self.assertEqual(state["最近结果"], "整理了两条事实和一条洞察。")
        self.assertEqual(state["步骤"]["insights"]["说明"], "整理了两条事实和一条洞察。")
        self.assertIn("整理了两条事实和一条洞察。", page)

    def test_interview_correction_and_old_scan_leave_only_candidates(self) -> None:
        note = caifang.record_correction(self.home, "pinwei.语气", "像朋友聊天，偶尔口语化", long_term=True)
        report = dongcha.scan_history(self.home)
        capture = io.StringIO()
        with redirect_stdout(capture):
            code = dongcha.run(self.home, ["add", "以后都先检查再说", "--类别", "要求", "--对话", "技能对话"])
        candidates = source_candidates.load_candidates(self.home)

        self.assertEqual(code, 0)
        self.assertIn("长脑子候选", note)
        self.assertIn("还没有写成正式洞察", capture.getvalue())
        self.assertEqual(report.saved, 0)
        self.assertEqual(list((brain.folder(self.home) / "dongcha").glob("*.md")), [])
        self.assertTrue(any(item["kind"] == "采访素材" for item in candidates.values()))
        self.assertTrue(any(item["kind"] == "技能对话素材" for item in candidates.values()))
        self.assertTrue(any(item["kind"] == "历史消息" for item in candidates.values()))
        self.assertEqual(facts.list_facts(self.home), [])


if __name__ == "__main__":
    unittest.main()
