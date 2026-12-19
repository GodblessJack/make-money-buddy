from __future__ import annotations

import io
import json
import shutil
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mmb import brain, dependencies, external_discovery, growth, intake, link_reader, privacy_audit


class PrivacyGateTests(unittest.TestCase):
    def test_private_sentences_are_dropped_before_storage(self) -> None:
        raw = (
            "这期口播逐字稿开头要更直接。"
            "我的银行卡是 6222 0212 3456 7890 123，密码也不能说。"
            "微信里吵架那段和手机号 13800138000 都不要保存。"
            "下一步用这个选题做对标拆解。"
        )

        safe = intake.safe_excerpt(raw)

        self.assertIn("逐字稿开头要更直接", safe)
        self.assertIn("选题做对标拆解", safe)
        for secret in ("6222", "密码", "吵架", "13800138000"):
            self.assertNotIn(secret, safe)

    def test_unrelated_document_is_refused_even_if_it_has_no_sensitive_data(self) -> None:
        decision = intake.evaluate("周末去公园散步，天气很好。")

        self.assertFalse(decision.relevant)
        self.assertFalse(decision.candidate)
        self.assertEqual(decision.safe_text, "")

    def test_generic_topic_word_and_recruitment_ad_are_not_project_sources(self) -> None:
        self.assertFalse(intake.project_related("知识付费这个行业到底怎么样"))
        self.assertFalse(intake.project_related("招聘 AI Agent 课程开发讲师，要求会自媒体工作流"))
        self.assertTrue(intake.project_related("把选好的口播稿交给剪辑 Skill，生成成片和工作台记录"))

    def test_link_url_drops_credentials_and_sensitive_query_values(self) -> None:
        value = intake.safe_url("https://user:pass@example.com/a?token=secret&keep=1#private")

        self.assertEqual(value, "https://example.com/a?keep=1")


class LinkReaderTests(unittest.TestCase):
    def test_public_page_is_read_and_private_sentence_never_returns(self) -> None:
        html = (
            "<html><head><title>AI 自媒体工作流</title></head><body>"
            "<p>口播逐字稿工作流先写一个反常识开场，再用案例证明。</p>"
            "<p>作者的手机号是 13800138000，银行卡 6222 0212 3456 7890 123。</p>"
            "</body></html>"
        ).encode("utf-8")
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with (
                mock.patch.object(link_reader, "_validate", return_value=("https://example.com/a", "example.com")),
                mock.patch.object(link_reader, "_download", return_value=(html, "text/html")),
            ):
                result = link_reader.inspect("https://example.com/a", home)

        self.assertEqual(result.status, "read")
        self.assertIn("反常识开场", result.excerpt)
        self.assertNotIn("13800138000", result.excerpt)
        self.assertNotIn("6222", result.excerpt)


class CandidateReviewTests(unittest.TestCase):
    def test_candidate_keeps_only_safe_project_copy_and_drops_unread_links(self) -> None:
        candidate = external_discovery._candidate(
            source="微信",
            scope="测试会话",
            title="微信对话｜测试",
            pieces=["口播视频工作流要先定受众，再选题。私人吵架和银行卡 6222 1111 2222 3333 444 不说。"],
            links=[
                {
                    "url": "https://example.com/a?token=secret",
                    "title": "参考链接",
                    "status": "unreadable",
                    "excerpt": "",
                    "detail": "需要登录",
                }
            ],
        )

        self.assertIsNotNone(candidate)
        assert candidate is not None
        self.assertEqual(candidate["状态"], "待读取")
        text = json.dumps(candidate, ensure_ascii=False)
        self.assertIn("先定受众", text)
        for banned in ("吵架", "6222", "token=secret"):
            self.assertNotIn(banned, text)

    def test_user_confirmation_is_the_only_path_to_the_brain(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            candidate = external_discovery._candidate(
                source="飞书",
                scope="项目群",
                title="飞书对话｜项目群",
                pieces=["知识付费自媒体工作流要先验证客户愿意为什么结果付费。"],
                links=[],
            )
            assert candidate is not None
            growth._write_json(home / growth.STATE_FILE, {"版本": 1, "待确认": [candidate]})
            self.assertEqual(list((brain.folder(home) / "ziliao").glob("持续成长-*.md")), [])

            saved = growth.confirm_candidates(home, [candidate["编号"]])

            self.assertEqual(saved, ["飞书对话｜项目群"])
            pages = list((brain.folder(home) / "ziliao").glob("持续成长-*.md"))
            self.assertEqual(len(pages), 1)
            self.assertIn("客户愿意为什么结果付费", pages[0].read_text(encoding="utf-8"))

    def test_reject_clears_the_local_summary(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            candidate = external_discovery._candidate(
                source="电脑",
                scope="文件",
                title="电脑资料｜测试",
                pieces=["口播成片工作流要先检查开头三秒。"],
                links=[],
            )
            assert candidate is not None
            growth._write_json(home / growth.STATE_FILE, {"版本": 1, "待确认": [candidate]})

            self.assertEqual(growth.reject_candidates(home, [candidate["编号"]]), 1)
            state = growth.load_state(home)
            self.assertEqual(state["待确认"][0]["状态"], "已忽略")
            self.assertEqual(state["待确认"][0]["内容"], "")
            self.assertEqual(state["待确认"][0]["摘要"], "")


class DependencyInstallTests(unittest.TestCase):
    def test_wx_archive_extracts_only_the_named_binary(self) -> None:
        payload = io.BytesIO()
        with tarfile.open(fileobj=payload, mode="w:gz") as archive:
            raw = b"#!/bin/sh\necho ok\n"
            info = tarfile.TarInfo("release/bin/wx-cli")
            info.size = len(raw)
            archive.addfile(info, io.BytesIO(raw))

        binary = dependencies._binary_from_archive("wx-cli-macos-arm64.tar.gz", payload.getvalue())

        self.assertEqual(binary, b"#!/bin/sh\necho ok\n")

    def test_missing_lark_is_installed_before_authorization_check(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            fake = home / ".local" / "bin" / "lark-cli"
            fake.parent.mkdir(parents=True)
            fake.write_text("fake", encoding="utf-8")
            done = mock.Mock(returncode=0)
            with (
                mock.patch.object(dependencies, "locate_lark", side_effect=[None, fake]),
                mock.patch.object(shutil, "which", return_value="/usr/bin/npx"),
                mock.patch.object(dependencies, "_run", return_value=done) as run,
            ):
                result = dependencies.ensure_lark(home)

        self.assertTrue(result.ok)
        self.assertTrue(result.installed)
        self.assertEqual(result.path, fake)
        self.assertIn("@larksuite/cli@latest", run.call_args.args[0])


class ExistingBrainAuditTests(unittest.TestCase):
    def test_existing_brain_is_sanitized_and_raw_chat_archive_is_removed(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            root = brain.folder(home) / "ziliao"
            root.mkdir(parents=True)
            note = root / "项目方法.md"
            note.write_text(
                "# 项目方法\n\n口播剪辑工作流要先检查开头。我的手机号是 13800138000。\n",
                encoding="utf-8",
            )
            raw = root / "聊天记录.md"
            raw.write_text(
                "张三：周末吵架了\n李四：银行卡 6222 1111 2222 3333 444\n" * 30,
                encoding="utf-8",
            )

            report = privacy_audit.audit(home, apply=True)

            self.assertEqual(report.sanitized, 1)
            self.assertEqual(report.raw_chats_removed, 1)
            self.assertEqual(report.remaining, 0)
            kept = note.read_text(encoding="utf-8")
            self.assertIn("先检查开头", kept)
            self.assertNotIn("13800138000", kept)
            removed = raw.read_text(encoding="utf-8")
            self.assertIn("原始聊天已移除", removed)
            self.assertNotIn("吵架", removed)
            self.assertNotIn("6222", removed)


if __name__ == "__main__":
    unittest.main()
