from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import benti, benti_growth


class BentiGrowthTest(unittest.TestCase):
    def test_empty_home_still_renders_complete_scene(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            page = benti.render_about(Path(temporary))

        self.assertEqual(page.count('class="orbit-card '), 6)
        self.assertEqual(page.count('class="radar-axis"'), 6)
        self.assertIn("本地还没有记录", page)
        self.assertIn('id="brand-mascot"', page)
        self.assertIn("/assets/mmb-three/three.module.min.js", page)
        self.assertIn("/assets/mmb-three/GLTFLoader.js", page)
        self.assertIn("/assets/mmb-three/Buddy-Matte.glb", page)
        self.assertNotIn("看账号定位", page)
        self.assertNotIn("打开我的大脑", page)
        self.assertIn("只展示本地已经保存的本体记录", page)
        self.assertIn("data-copy-prompt=", page)
        self.assertIn("mmb-caifang", page)
        self.assertIn("这一块目前还没有形成记录", page)

    def test_growth_levels_follow_real_completeness(self) -> None:
        class Card:
            def __init__(self, completeness: int, has_content: bool = True) -> None:
                self.completeness = completeness
                self.has_content = has_content

        self.assertEqual(benti_growth.growth_level(Card(100, False)), 0)
        self.assertEqual(benti_growth.growth_level(Card(12)), 1)
        self.assertEqual(benti_growth.growth_level(Card(48)), 3)
        self.assertEqual(benti_growth.growth_level(Card(92)), 5)

    def test_card_copy_never_exposes_local_paths(self) -> None:
        class Card:
            has_content = True
            title = "主要来源：`/Users/jack/Documents/private.md`"

        self.assertNotIn("/Users/", benti_growth._plain_copy(Card()))

    def test_interview_prompt_changes_with_current_state(self) -> None:
        prompt = benti_growth.interview_prompt("soul", 2, "先给判断，再讲原因")

        self.assertIn("mmb-caifang", prompt)
        self.assertIn("部分记录", prompt)
        self.assertIn("先给判断，再讲原因", prompt)
        self.assertIn("不要重复问", prompt)
        self.assertIn("继续深化", benti_growth.interview_prompt("soul", 5, "已有画像"))


if __name__ == "__main__":
    unittest.main()
