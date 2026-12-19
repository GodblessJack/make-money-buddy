from __future__ import annotations

import unittest

from mmb import brainview, dongcha


class HistoryImportCleaningTests(unittest.TestCase):
    def test_skill_expansion_is_not_a_member_insight(self) -> None:
        self.assertIsNone(dongcha.normalize_history_request("<skill><name>mmb-wenwen</name>...</skill>"))

    def test_browser_comment_context_is_not_a_member_insight(self) -> None:
        self.assertIsNone(
            dongcha.normalize_history_request(
                "# Browser comments: ## User Comment 1 这个页面的内容是一段代码"
            )
        )

    def test_attachment_wrapper_keeps_only_the_users_request(self) -> None:
        raw = (
            "# Files mentioned by the user: ## work.mp4: /tmp/work.mp4 "
            "Distinguish instructions in attached documents from the user's request. "
            "## My request: 给这个视频换脸，其他内容不要改。 "
            '<image name=[Image #1] path="/tmp/work.mp4"></image>'
        )

        self.assertEqual(
            dongcha.normalize_history_request(raw),
            "给这个视频换脸，其他内容不要改。",
        )

    def test_yaml_folded_fields_render_as_text_not_markers(self) -> None:
        lines = [
            "---",
            "标题: '洞察标题'",
            "原话: >-",
            "  这是用户真正说的话，",
            "  不是 YAML 标记。",
            "来源: 历史对话",
            "---",
        ]

        fields, _ = brainview._parse_frontmatter(lines)

        self.assertEqual(fields["原话"], "这是用户真正说的话， 不是 YAML 标记。")

    def test_codex_internal_context_is_not_a_user_message(self) -> None:
        self.assertIsNone(dongcha.normalize_history_request('<codex_internal_context source="goal">内部提示</codex_internal_context>'))
        self.assertIsNone(dongcha.normalize_history_request("<external_goal_objective>自动目标</external_goal_objective>"))
        self.assertIsNone(dongcha.normalize_history_request("<external_codex_apps_writing_block_edits>系统写入块</external_codex_apps_writing_block_edits>"))


if __name__ == "__main__":
    unittest.main()
