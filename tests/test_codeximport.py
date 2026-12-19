from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import codeximport, deliverable, workbench_pages, xiangmu


def touch_video(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.truncate(1_100_000)


class CodexProjectImportTests(unittest.TestCase):
    def test_scattered_harness_files_become_one_idempotent_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            workspace = home / "Documents" / "ChatGPT" / "Koubo"
            film = workspace / "openfilm_jack_harness_20261209"
            (film / "script.txt").parent.mkdir(parents=True)
            (film / "film.html").write_text("<html>film</html>", encoding="utf-8")
            (film / "script.txt").write_text("个人 Harness", encoding="utf-8")
            touch_video(film / "Jack_个人Harness_抖音视频号版.mp4")

            deliverable.write(
                home,
                "mmb-zhuizigao",
                "001-v1",
                {
                    "标题": "jack seedaudio script",
                    "类型": "逐字稿",
                    "日期": "2026-12-09",
                    "入口文件": "index.html",
                    "skill": "mmb-zhuizigao",
                    "版本": 1,
                    "编号": "001",
                    "大脑页面": [],
                },
                '<!doctype html><html><head><meta charset="utf-8"><title>Jack Harness 逐字稿</title></head>'
                "<body>Jack Harness 逐字稿</body></html>",
            )
            # 原目录和交付物是同一件作品在不同工具里的遗留物，应归到一个项目。
            preview = codeximport.import_codex(home, [workspace], dry_run=True)
            self.assertEqual(len(preview.records), 1)
            self.assertEqual(preview.records[0].title, "Jack 的个人 Harness 与 AI 工作系统")
            self.assertFalse((home / ".mmb" / "brain" / "xiangmu").exists())

            first = codeximport.import_codex(home, [workspace])
            self.assertEqual([(row.action, row.serial) for row in first.records], [("created", "p001")])
            projects = xiangmu.find(home)
            self.assertEqual(len(projects), 1)
            grouped = xiangmu.聚合(home, projects[0])
            titles = [item.title for items in grouped.values() for item in items]
            self.assertIn("《Jack 的个人 Harness 与 AI 工作系统》作品档案", titles)
            self.assertIn("jack seedaudio script", titles)
            manifest = home / ".mmb" / "deliverables" / "mmb-zhuizigao" / "001-v1" / "manifest.json"
            self.assertEqual(deliverable.read_manifest(manifest)["项目"], "p001")
            page = workbench_pages.render_projects(home)
            self.assertIn("Jack 的个人 Harness 与 AI 工作系统", page)
            self.assertIn("共 1 个项目", page)

            second = codeximport.import_codex(home, [workspace])
            self.assertEqual(len(second.records), 1)
            self.assertEqual(len(xiangmu.find(home)), 1)
            self.assertEqual(second.records[0].serial, "p001")

    def test_mixed_root_is_split_by_subject(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            documents = home / "Documents" / "ChatGPT"
            tray = documents / "rednote"
            touch_video(tray / "MBA写作_OpenFilm精修版.mp4")
            touch_video(tray / "倦怠选题_动效精修.mp4")

            report = codeximport.import_codex(home, [documents])
            self.assertEqual(
                {row.title for row in report.records},
                {"MBA 论文写作短视频", "倦怠选题动效短片"},
            )
            self.assertEqual(len(xiangmu.find(home)), 2)


if __name__ == "__main__":
    unittest.main()
