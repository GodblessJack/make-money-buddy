"""每个 Skill 开工前共用的记忆准备。

先准确读取当前本体，再按本次任务搜索大脑。这里只提供材料，不替 Skill
决定采用哪条，也不写入任何记录。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

from . import brain, brain_engine

ONTOLOGY_RECORDS = (
    "USER",
    "SOUL",
    "shengyi/main",
    "pinwei/main",
    "zhanghao/main",
)

ONTOLOGY_LIMIT = 8000


def _current_text(text: str, limit: int = ONTOLOGY_LIMIT) -> str:
    """去掉 frontmatter 和追加时间线，只留当前生效的本体内容。"""
    lines = text.splitlines()
    closing = brain.frontmatter_span(lines)
    if closing is not None:
        lines = lines[closing + 1 :]
    body = "\n".join(lines).split(brain.TIMELINE_HEADING, 1)[0].strip()
    if len(body) <= limit:
        return body
    return body[:limit].rstrip() + "\n…（当前本体较长，按字数截短）"


def prepare(
    home: Path,
    *,
    task: str,
    queries: Sequence[str] = (),
    limit: int = 8,
) -> dict[str, Any]:
    """读取当前本体，再用任务原话和补充词查找相关材料。

    本体页始终完整读取其当前生效部分；搜索结果只是候选，Skill 仍须结合
    当前任务采用。未初始化时返回缺失页，让首次使用流程继续，不把新用户
    挡在门外。
    """
    clean_task = " ".join(task.split()).strip()
    if not clean_task:
        raise ValueError("prepare 需要本次任务原话或明确目标。")

    loaded = brain_engine.context(home, exact=ONTOLOGY_RECORDS)
    ontology = [
        {
            "id": item["id"],
            "type": item["type"],
            "title": item["title"],
            "text": _current_text(item["text"]),
            "source": item.get("source") or "",
            "version": item.get("version") or "",
        }
        for item in loaded["records"]
    ]

    wanted_queries = [clean_task]
    for query in queries:
        clean = " ".join(str(query).split()).strip()
        if clean and clean not in wanted_queries:
            wanted_queries.append(clean)

    exact_ids = set(ONTOLOGY_RECORDS)
    seen: set[str] = set()
    relevant: list[dict[str, Any]] = []
    for query in wanted_queries:
        for hit in brain_engine.search(
            home,
            query,
            limit=max(1, min(int(limit), 50)),
        ):
            if hit["id"] in exact_ids:
                continue
            if hit["id"] in seen:
                continue
            seen.add(hit["id"])
            relevant.append({**hit, "query": query})

    relevant.sort(
        key=lambda item: (
            -float(item.get("score") or 0),
            str(item.get("id") or ""),
            str(item.get("section") or ""),
        )
    )
    return {
        "本体": ontology,
        "相关材料": relevant[: max(1, min(int(limit), 50))],
        "缺失本体": loaded["missing"],
    }
