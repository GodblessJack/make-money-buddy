"""安装命令一次运行里发生的事：做了什么、要留意的、没做成的。"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Problem:
    """一件没做成的事，以及会员该怎么修。"""

    text: str
    fix: str


@dataclass
class Report:
    """changes 是做了什么，notes 是需要会员知道但不算失败的事，problems 是哪里没做成。"""

    changes: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
