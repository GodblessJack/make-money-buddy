from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mmb import brain, brainmap, knowledge


class KnowledgeGraphTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        brain.make_skeleton(self.home)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_source_supports_a_reusable_node_and_can_be_traversed(self) -> None:
        page = brain.folder(self.home) / "dongcha" / "004.md"
        brain.write(page, brain.frontmatter({"页面": "洞察", "编号": "004"}) + "\n\n# 洞察\n", sync=False)
        node = knowledge.ensure_node(self.home, title="主画面持续出现本人", kind="判断")
        relation = knowledge.connect(
            self.home,
            source="dongcha/004",
            relation="支持",
            target=node.id,
            evidence="原话要求本人持续出现。",
        )

        graph = knowledge.load_graph(self.home)
        rows = knowledge.related(graph, node.id, direction="in")

        self.assertEqual(rows[0][0].serial, relation.serial)
        self.assertEqual(rows[0][1], -1)
        self.assertEqual(knowledge.related(graph, relation.serial)[0][0].target, node.id)

    def test_repeating_relation_adds_evidence_without_duplicate_edge(self) -> None:
        page = brain.folder(self.home) / "dongcha" / "004.md"
        brain.write(page, brain.frontmatter({"页面": "洞察", "编号": "004"}) + "\n\n# 洞察\n", sync=False)
        node = knowledge.ensure_node(self.home, title="主画面持续出现本人")
        first = knowledge.connect(self.home, source="dongcha/004", relation="支持", target=node.id, evidence="第一句")
        same = knowledge.connect(self.home, source="dongcha/004", relation="支持", target=node.id, evidence="第二句")

        self.assertEqual(first.serial, same.serial)
        self.assertEqual(len(knowledge.load_graph(self.home).relations), 1)
        self.assertEqual(len(list(self.home.glob(".mmb/brain/guanxi/*.md"))), 1)

    def test_withdraw_removes_edge_from_active_graph_but_keeps_evidence(self) -> None:
        page = brain.folder(self.home) / "dongcha" / "004.md"
        brain.write(page, brain.frontmatter({"页面": "洞察", "编号": "004"}) + "\n\n# 洞察\n", sync=False)
        relation = knowledge.connect(self.home, source="dongcha/004", relation="属于", target="shengyi/main", evidence="资料写明")
        knowledge.withdraw(self.home, relation.serial)

        self.assertEqual(knowledge.load_graph(self.home).relations, ())
        self.assertEqual(len(knowledge.list_relations(self.home)), 1)

    def test_star_map_uses_real_relations_without_fake_centre_edges(self) -> None:
        page = brain.folder(self.home) / "dongcha" / "004.md"
        brain.write(page, brain.frontmatter({"页面": "洞察", "编号": "004", "标题": "测试洞察"}) + "\n\n# 洞察\n", sync=False)
        node = knowledge.ensure_node(self.home, title="测试原则")
        knowledge.connect(self.home, source="dongcha/004", relation="支持", target=node.id, evidence="原话")

        data = brainmap.build_graph(self.home)
        links = [item for item in data["links"] if item.get("relation")]
        self.assertTrue(any(item["relation"] == "支持" for item in links))


if __name__ == "__main__":
    unittest.main()
