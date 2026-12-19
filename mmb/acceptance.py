"""验收闸门：检查票据与验收标准清单有没有被绕过。

给维护者与 CI 用，不是给会员的。查四件事：

1. 验收标准清单存在，且「总则」里锁定的目标条款没有被删改；
2. 62–77 号票据齐全，格式完整；
3. 任何标为 done 的票，所有验收框都勾满、有真实验证记录、前置票也都 done；
4. 票据里引用了验收标准清单。

任何一条不满足就以非 0 退出，CI 会拦下。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

# 验收标准清单所在位置
CHECKLIST = Path("docs/design/2026-12-15-验收标准清单.md")

# 本轮票据目录与编号（62–77）
ISSUES_DIR = Path(".scratch/mmb-v1/issues")
TICKET_IDS: tuple[int, ...] = tuple(range(62, 78))

# 验收标准清单里不能被删改的总则条款（目标锁定）
MANDATORY_PHRASES: tuple[str, ...] = (
    "完成 = 会员手上拿到、装得上、真的用得起来的正式产品",
    "原型、模拟数据、静态样张、演示页、文档一律不能当交付物",
    "目标锁定，不可随意修改或降级",
    "只在开发目录跑通、只跑脚本、只看测试报告都无效",
    "每张票逐条勾；没勾满就是没完成任务",
)

# 清单里必须有的两个大节
REQUIRED_SECTIONS: tuple[str, ...] = ("一、每张票的完成标准", "二、最终整品验收清单")

# 验证记录里至少要有一种可复核的证据
EVIDENCE_WORDS: tuple[str, ...] = (
    "测试",
    "命令",
    "输出",
    "截图",
    "浏览器",
    "HTTP",
    "日志",
    "留证",
    "通过",
    "pytest",
    "verify",
    "mypy",
)

STATUS_PREFIXES: tuple[str, ...] = ("ready-for-agent", "in-progress", "in_progress", "done", "已完成")

CHECKBOX = re.compile(r"(?m)^\s*[-*]\s+\[([ xX])\]")
UNCHECKED = re.compile(r"(?m)^\s*[-*]\s+\[\s\]")
STATUS_LINE = re.compile(r"\*\*Status:\*\*\s*(.+)")
BLOCKED_LINE = re.compile(r"\*\*Blocked by:\*\*\s*(.+)")
DONE_WORD = re.compile(r"^(done|已完成)\b", re.IGNORECASE)
DIGITS = re.compile(r"\b(\d{2})\b")


@dataclass(frozen=True)
class Violation:
    """一处不满足验收闸门的地方。"""

    where: str
    what: str

    def __str__(self) -> str:
        return f"{self.where}：{self.what}"


def ticket_files(repo: Path) -> dict[int, Path]:
    """按编号找到 62–77 号票据文件；找不到的那一号就没有记录。"""
    found: dict[int, Path] = {}
    root = repo / ISSUES_DIR
    if not root.is_dir():
        return found
    for path in sorted(root.glob("*.md")):
        match = re.match(r"^(\d{2})-", path.name)
        if match:
            found[int(match.group(1))] = path
    return found


def ticket_status(text: str) -> str:
    """读一页票的 Status 行；没有就返回空字符串。"""
    found = STATUS_LINE.search(text)
    return found.group(1).strip() if found else ""


def is_done(lines: str) -> bool:
    """这张票是不是标成了完成（done / 已完成）。"""
    return DONE_WORD.match(ticket_status(lines).lower()) is not None


def blockers_of(text: str) -> list[int]:
    """读 Blocked by 行里的票据编号；None 就是空列表。"""
    found = BLOCKED_LINE.search(text)
    if not found:
        return []
    line = found.group(1).strip()
    if line.lower().startswith("none") or line.startswith("无"):
        return []
    return [int(number) for number in DIGITS.findall(line)]


def evidence_text(text: str) -> str:
    """取 **验证记录：** 之后的文字，直到下一个同级标记或空行段落结束。"""
    marker = text.find("**验证记录：**")
    if marker < 0:
        marker = text.find("**验证记录:**")
    if marker < 0:
        return ""
    rest = text[marker:].split("\n", 1)
    if len(rest) < 2:
        return ""
    body = rest[1].strip()
    # 取到下一个 **...：** 标记或 markdown 标题为止
    stop = re.search(r"(?m)^(?:\*\*[^*\n]+\*\*：|#{1,3}\s)", body)
    if stop:
        body = body[: stop.start()]
    return body.strip()


def check_checklist(repo: Path) -> list[Violation]:
    """检查验收标准清单存在、核心条款与章节没被删改。"""
    path = repo / CHECKLIST
    if not path.is_file():
        return [Violation(CHECKLIST.as_posix(), "缺少验收标准清单；这份清单是完成标准，不能被删掉")]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return [Violation(CHECKLIST.as_posix(), f"读不出来：{error}")]
    problems: list[Violation] = []
    for phrase in MANDATORY_PHRASES:
        if phrase not in text:
            problems.append(
                Violation(CHECKLIST.as_posix(), f"总则里锁定的条款被删改或缺失：「{phrase}」。不得降级目标或修改验收标准")
            )
    for section in REQUIRED_SECTIONS:
        if section not in text:
            problems.append(Violation(CHECKLIST.as_posix(), f"缺少章节「{section}」"))
    boxes = CHECKBOX.findall(text)
    if len(boxes) < 20:
        problems.append(
            Violation(CHECKLIST.as_posix(), f"验收框只剩 {len(boxes)} 个（至少应有 20 个）；清单被删减了")
        )
    return problems


def check_ticket_format(path: Path) -> list[Violation]:
    """单票格式：必填字段、验收框、清单引用、状态合法。"""
    where = path.as_posix().split(".scratch/")[-1]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return [Violation(where, f"读不出来：{error}")]
    problems: list[Violation] = []
    for field in ("**What to build:**", "**Blocked by:**", "**Status:**"):
        if field not in text:
            problems.append(Violation(where, f"缺少字段 {field}"))
    if "docs/design/2026-12-15-验收标准清单.md" not in text:
        problems.append(Violation(where, "没有引用验收标准清单的完成标准"))
    if not CHECKBOX.findall(text):
        problems.append(Violation(where, "没有任何验收框（- [ ]）"))
    status = ticket_status(text)
    lowered = status.lower()
    if not any(lowered.startswith(prefix) for prefix in STATUS_PREFIXES):
        problems.append(
            Violation(where, f"Status 写法不认识：{status or '（空）'}；只认 ready-for-agent / in-progress / done")
        )
    if is_done(text):
        problems += check_done_requirements(path, text, where)
    return problems


def check_done_requirements(path: Path, text: str, where: str) -> list[Violation]:
    """标成 done 的票：所有框勾满、有可复核的验证记录、状态说明不空。"""
    problems: list[Violation] = []
    if UNCHECKED.search(text):
        problems.append(Violation(where, "标了 done 但还有没勾选的验收框；没勾满就是没完成任务"))
    status_tail = ticket_status(text).strip()
    if len(status_tail) <= len("done") and status_tail.lower() in ("done", "已完成"):
        problems.append(Violation(where, "标了 done 但没写完成说明（分支/提交/日期）"))
    evidence = evidence_text(text)
    if len(evidence) < 12:
        problems.append(Violation(where, "标了 done 但缺少 **验证记录：**（写清跑了什么、结果如何、证据在哪）"))
    elif not any(word.lower() in evidence.lower() for word in EVIDENCE_WORDS):
        problems.append(Violation(where, "验证记录里看不到可复核的证据（命令/测试/截图/输出/日志）"))
    if "待补" in evidence or "TODO" in evidence:
        problems.append(Violation(where, "验证记录里有待补/TODO，不算完成"))
    return problems


def check_repo(repo: Path) -> list[Violation]:
    """检查一个仓库的验收清单与 62–77 号票据。"""
    problems = check_checklist(repo)
    files = ticket_files(repo)
    for number in TICKET_IDS:
        if number not in files:
            problems.append(
                Violation(ISSUES_DIR.as_posix(), f"缺少 {number} 号票据文件（本轮 62–77 必须齐全）")
            )
    texts: dict[int, str] = {}
    for number in TICKET_IDS:
        path = files.get(number)
        if path is None:
            continue
        problems += check_ticket_format(path)
        try:
            texts[number] = path.read_text(encoding="utf-8")
        except OSError:
            texts[number] = ""
    # 前置票必须也是 done
    for number, text in texts.items():
        if not is_done(text):
            continue
        for blocker in blockers_of(text):
            if blocker not in texts:
                problems.append(
                    Violation(f"{ISSUES_DIR.as_posix()}/{number}", f"前置票 {blocker} 不存在")
                )
            elif not is_done(texts[blocker]):
                problems.append(
                    Violation(
                        f"{ISSUES_DIR.as_posix()}/{number}",
                        f"前置票 {blocker} 还没完成，不能标 done",
                    )
                )
    return problems


def configure_stdio() -> None:
    """输出统一用 UTF-8，Windows 管道默认编码写不出中文时也不让命令崩掉。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    """验收闸门入口：返回退出码，0 通过、1 有违规。"""
    configure_stdio()
    parser = argparse.ArgumentParser(
        prog="python3 acceptance.py",
        description="检查验收标准清单与票据是否守住完成标准。",
    )
    parser.add_argument("repo", nargs="?", default=".", help="要检查的仓库目录，默认是本仓库")
    args = parser.parse_args(argv)
    repo = Path(args.repo).resolve()
    problems = check_repo(repo)
    if problems:
        print(f"验收闸门发现 {len(problems)} 处不符合：")
        for problem in problems:
            print(f"  - {problem}")
        print("修复方法：按验收标准清单逐条做完并写进票据；不得修改目标或降低验收标准。")
        return 1
    print("验收闸门通过：验收清单核心条款完整，62–77 号票据齐全，标 done 的票都已勾满并留了验证记录。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
