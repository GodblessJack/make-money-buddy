"""事实、洞察和其他大脑记录之间的明确关联。

关联本身也是带原文依据的大脑记录；这里只负责写清“谁连谁、为什么连”，不判断
信息价值、真假或当前任务是否应该采用。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import brain_engine, knowledge


class AssociationError(RuntimeError):
    """关联的两端或依据不完整。"""


def link(
    home: Path,
    source_id: str,
    target_id: str,
    *,
    evidence: str,
    relation: str = "关联",
    source_name: str = "",
) -> dict[str, Any]:
    """把两条真实大脑记录连起来，并保留原文或材料依据。"""
    source = str(source_id or "").replace("\\", "/").strip("/").removesuffix(".md")
    target = str(target_id or "").replace("\\", "/").strip("/").removesuffix(".md")
    if not source or brain_engine.read_record(home, source) is None:
        raise AssociationError(f"大脑里找不到起点记录：{source_id}")
    if not target or brain_engine.read_record(home, target) is None:
        raise AssociationError(f"大脑里找不到终点记录：{target_id}")
    clean_evidence = " ".join(str(evidence or "").split())
    if not clean_evidence:
        raise AssociationError("建立关联要写明哪句话或哪份材料构成依据。")
    saved = knowledge.connect(
        home,
        source=source,
        relation=relation,
        target=target,
        evidence=clean_evidence,
        source_name=source_name or "明确关联",
    )
    return {
        "serial": saved.serial,
        "source": saved.source,
        "relation": saved.relation,
        "target": saved.target,
        "evidence": list(saved.evidence),
    }
