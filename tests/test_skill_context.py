from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import brain, skill_context


class EverySkillStartsWithMemoryTests(unittest.TestCase):
    def test_prepare_reads_current_ontology_before_searching_relevant_material(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            brain.make_skeleton(home)
            root = home / ".mmb" / "brain"
            (root / "USER.md").write_text(
                "# 画像\n\n## 口吻\n\n像朋友聊天。\n\n## 时间线\n\n- 旧记录不应挤进当前本体。\n",
                encoding="utf-8",
            )
            (root / "duibiao").mkdir(exist_ok=True)
            (root / "duibiao" / "口播对标.md").write_text(
                "# 口播对标\n\n## 风格\n\n先抛反常识判断，再连续追问，最后回到开头。\n",
                encoding="utf-8",
            )

            prepared = skill_context.prepare(
                home,
                task="按对标风格写一条本体逐字稿",
                limit=5,
            )

        profile = next(item for item in prepared["本体"] if item["id"] == "USER")
        self.assertIn("像朋友聊天", profile["text"])
        self.assertNotIn("时间线", profile["text"])
        self.assertNotIn("旧记录", profile["text"])
        self.assertTrue(any(item["id"] == "duibiao/口播对标" for item in prepared["相关材料"]))
        self.assertTrue(all(item["id"] != "USER" for item in prepared["相关材料"]))

    def test_every_installed_skill_carries_the_same_first_step(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        pages = sorted((repo / "skills").glob("*/*/SKILL.md"))
        self.assertTrue(pages)
        for page in pages:
            with self.subTest(skill=page.parent.name):
                text = page.read_text(encoding="utf-8")
                # 旧封面命令只是兼容转发入口：它立即要求读取统一封面 skill。
                # 因而启动规则只维护在统一入口一份，这里检查目标确实带着同一规则。
                if "旧封面命令的兼容入口" in text:
                    self.assertIn("立即完整读取 [统一封面 Skill](../mmb-fengmian/SKILL.md)", text)
                    unified = page.parent.parent / "mmb-fengmian" / "SKILL.md"
                    self.assertTrue(unified.is_file())
                    text = unified.read_text(encoding="utf-8")
                self.assertIn("开工前的默认动作（静默执行）", text)
                self.assertIn("zhangnaozi.py prepare --task", text)
                self.assertIn("如果本 Skill 的启动步骤本身已经读取", text)


if __name__ == "__main__":
    unittest.main()
