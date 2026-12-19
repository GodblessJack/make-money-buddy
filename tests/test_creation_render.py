from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mmb import creation


class CreationRenderTests(unittest.TestCase):
    def test_creation_lists_render_as_library_cards(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            account = creation.AccountRecord(
                relpath="账号-xiaohongshu-阿明.md",
                author="阿明",
                platform="小红书",
                count=2,
                recent="第一条对标视频（2026-12-10）",
                positioning="帮普通人用 AI 做内容",
                mainline="反常识判断 → 原因 → 方法 → 行动",
                hooks="反常识开场",
                structure="四段结构",
            )
            video = creation.VideoRecord(
                relpath="视频-xiaohongshu-abc.md",
                title="第一条对标视频",
                author="阿明",
                platform="小红书",
                link="https://example.com/video",
                published="2026-12-10",
                published_iso="2026-12-10",
                metrics_text={"plays": "未获取", "likes": "1.2万", "collects": "8000", "shares": "300", "comments": "90"},
                metrics_number={"plays": "", "likes": "12000", "collects": "8000", "shares": "300", "comments": "90"},
                track="AI 工具",
                viewpoint="先给判断，再给可执行方法。",
                opening="这件事可能和你想的不一样。",
                quotes="先判断，再执行",
                cases="",
                famous="",
                tags="AI 工具、获客",
                report="/d/mmb-baogao/002-v1/index.html",
                date_key="2026-12-10",
                search="第一条 对标 阿明 小红书",
            )
            topic = creation.TopicRow(
                serial="001",
                title="为什么你的内容没有线索",
                status="采纳",
                track="获客",
                angle="从客户问题倒推选题",
                reason="能筛出正在遇到问题的人",
                references=(("第一条对标视频", "/brain/page/duibiao/video.md"),),
                title_href="/brain/page/xuanti/001.md",
                project_title="获客系列",
                project_href="/projects/p001",
                list_href="/d/mmb-xuanti/001-v1/index.html",
                date="2026-12-10",
                search="为什么 内容 线索 获客",
            )
            script = creation.ScriptRow(
                serial="001",
                title="把已有内容接成一套系统",
                date="2026-12-10",
                project_title="",
                project_href="",
                versions=(creation.ScriptVersionRow(1, "第 1 版", "/d/mmb-zhuizigao/001-v1/index.html"),),
                title_href="/d/mmb-zhuizigao/001-v1/index.html",
                search="001 把已有内容接成一套系统",
            )
            ledger = creation.LedgerRow(
                serial="001",
                relpath="001.md",
                title="已经发布的作品",
                platform="小红书",
                link="https://example.com/post",
                published="2026-12-10",
                metrics_text={"plays": "1万", "likes": "800", "collects": "1200", "shares": "90", "comments": "35"},
                metrics_number={"plays": "10000", "likes": "800", "collects": "1200", "shares": "90", "comments": "35"},
                ratio="1.5",
                ratio_number="1.5",
                peer="同类内容里收藏偏高",
                tags=("获客", "AI 工作台"),
                day1="收藏继续增长",
                day3="评论开始出现咨询",
                review_status="待出报告",
                report_href="",
                brain_href="/brain/page/shipin/001.md",
                search="已经发布的作品 获客 AI 工作台",
            )
            with patch.object(creation, "_load", return_value=([account], [video])):
                accounts_html = creation.render_accounts(home)
                videos_html = creation.render_videos(home)
            with patch.object(creation, "_load_topics", return_value=([topic], "")):
                topics_html = creation.render_topics(home)
            with patch.object(creation, "_load_scripts", return_value=([script], "")):
                scripts_html = creation.render_scripts(home)
            with patch.object(creation, "_load_ledger", return_value=([ledger], "")):
                ledger_html = creation.render_fupan(home)

            self.assertIn('class="desk-item"', accounts_html)
            self.assertIn("desk-video", videos_html)
            self.assertIn("desk-topic", topics_html)
            self.assertIn("desk-script", scripts_html)
            self.assertIn("desk-ledger", ledger_html)
            self.assertNotIn("<table>", videos_html + topics_html + scripts_html + ledger_html)


if __name__ == "__main__":
    unittest.main()
