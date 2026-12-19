from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import creation, scriptimport, workbench_pages


SCRIPT_TEXT = "\n\n".join(
    [
        "这是我已经写好的一份口播逐字稿。今天不讲第一次怎么做内容，而是讲怎么把已经做过的事情接起来。",
        "我以前已经积累了不少稿子、视频和项目文件。这些不是零散素材，而是我继续往前走时最真实的起点。",
        "所以工作台第一次打开时，应该主动找到这些原稿，把正文原样放进去，再告诉我它已经看见了哪些作品。",
        "这样做的好处很直接：不用从空白开始，也不用为了证明以前做过什么，再把旧稿重新复制粘贴一遍。",
        "每次重新扫描也要认得同一份稿子。内容没变就不重复添加；原稿改过了，就保留旧版并加入新的版本。",
    ]
    * 2
)


class ScriptImportTests(unittest.TestCase):
    def test_creation_desk_is_always_visible(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            items = creation.menu_items(home)
            self.assertEqual([item["标题"] for item in items], ["对标账号", "对标视频", "选题", "复盘", "逐字稿"])
            blocks = workbench_pages.menu_blocks(home, [])
            self.assertIn("创作台", [block["名称"] for block in blocks])

    def test_existing_script_is_imported_once_and_updates_as_new_version(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            project = home / "我的项目"
            source = project / "output" / "scripts" / "已有逐字稿.md"
            source.parent.mkdir(parents=True)
            source.write_text("# 我的已有逐字稿\n\n" + SCRIPT_TEXT + "\n", encoding="utf-8")
            (project / "transcript.md").write_text(SCRIPT_TEXT, encoding="utf-8")
            (project / "script.js").write_text("function script() { return 1; }", encoding="utf-8")
            blocked = project / "docs" / "reference" / "script.md"
            blocked.parent.mkdir(parents=True)
            blocked.write_text(SCRIPT_TEXT, encoding="utf-8")
            (home / "产品仓库").mkdir()

            preview = scriptimport.import_existing(home, project, home / "产品仓库", dry_run=True)
            self.assertEqual(preview.candidates, 1)
            self.assertFalse((home / ".mmb" / "brain" / "zhuizigao").exists())

            first = scriptimport.import_existing(home, project, home / "产品仓库")
            self.assertEqual(len(first.imported), 1)
            rows, _ = creation._load_scripts(home)
            self.assertEqual([(row.serial, row.title) for row in rows], [("001", "我的已有逐字稿")])
            page = home / ".mmb" / "brain" / "zhuizigao" / "001-v1.md"
            self.assertIn(SCRIPT_TEXT, page.read_text(encoding="utf-8"))
            self.assertTrue((home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1" / "index.html").is_file())

            second = scriptimport.import_existing(home, project, home / "产品仓库")
            self.assertEqual(len(second.imported), 0)
            self.assertEqual(len(second.unchanged), 1)

            source.write_text("# 我的已有逐字稿\n\n" + SCRIPT_TEXT + "\n\n补上一句已经确认的新内容。\n", encoding="utf-8")
            changed = scriptimport.import_existing(home, project, home / "产品仓库")
            self.assertEqual([(row.serial, row.version, row.action) for row in changed.imported], [("001", 2, "updated")])
            self.assertTrue((home / ".mmb" / "brain" / "zhuizigao" / "001-v2.md").is_file())


if __name__ == "__main__":
    unittest.main()
