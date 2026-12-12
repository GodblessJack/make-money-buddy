"""摆给会员和 agent 看的文字的小工具，几个模块共用。只用标准库。"""

from __future__ import annotations


def flatten(text: str, limit: int | None = None) -> str:
    """压成一行；给了 limit 就截短，截短了在末尾注明。画像、选题这些地方记的是一句话，不是一大段。"""
    flat = " ".join(text.split())
    if limit is not None and len(flat) > limit:
        flat = flat[:limit].rstrip() + "…（已截短）"
    return flat
