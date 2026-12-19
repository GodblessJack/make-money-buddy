"""路由评测（规格书 Testing Decisions）：拿问问路由表里的触发词与意图样例跑，钉住路由。

每个已发布的 skill 在路由表里配 ≥5 条自然语言意图样例（正例与反例都有）：
正例要命中它自己的触发词、不命中任何别的 skill 的触发词（skill 之间不互相抢话——已发布的现在都在同一个桶里，
规格书说的「桶间」落到实处就是 skill 之间），
反例不命中它自己的触发词。路由表覆盖全部已发布 skill 这一条由 verify.py 把守
（见 tests/test_verify.py），这里评的是样例与触发词本身。

评测是确定的：不联网、不调用任何模型，只做子串匹配。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from helpers import REPO_ROOT
from mmb import routes

ROUTES_MD = REPO_ROOT / "skills" / "rukou" / "mmb-wenwen" / "routes.md"
PLUGIN_JSON = REPO_ROOT / ".claude-plugin" / "plugin.json"


def promoted() -> set[str]:
    """清单里随包发布的 skill 名字。测试自己读清单，不从实现里拿。"""
    data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    return {str(ref).rsplit("/", 1)[-1] for ref in data["skills"]}


@pytest.fixture(scope="module")
def table() -> list[routes.Route]:
    """真身仓库里的那份路由表。解析不了时让测试红在这儿，消息里说清是哪一块。"""
    try:
        return routes.parse_routes(ROUTES_MD)
    except routes.RouteError as error:
        pytest.fail(f"路由表读不懂：{error}")
        raise AssertionError("不会走到")  # 让 mypy 满意


def published_routes(table: list[routes.Route]) -> dict[str, routes.Route]:
    return {route.name: route for route in table if route.published}


def test_路由表覆盖全部已发布skill_每个都标已发布(table: list[routes.Route]) -> None:
    listed = published_routes(table)
    assert set(listed) == promoted(), (
        f"路由表里标「已发布」的（{sorted(listed)}）必须就是清单里随包发布的那批（{sorted(promoted())}），"
        "少一个是漏指，多一个是说谎"
    )


def test_每个已发布skill_至少5条意图样例_正例反例都有(table: list[routes.Route]) -> None:
    for name, route in published_routes(table).items():
        total = len(route.positives) + len(route.negatives)
        assert total >= 5, f"{name} 的样例只有 {total} 条"
        assert route.positives, f"{name} 没有正例"
        assert route.negatives, f"{name} 没有反例"
        assert route.triggers, f"{name} 没有触发词"


def test_正例命中自己的触发词(table: list[routes.Route]) -> None:
    for route in published_routes(table).values():
        for sample in route.positives:
            assert routes.matches(route, sample), f"{route.name} 的正例「{sample}」一个触发词都没沾上"


def test_正例不命中任何别的skill的触发词(table: list[routes.Route]) -> None:
    listed = published_routes(table)
    for route in listed.values():
        others = [other for other in listed.values() if other.name != route.name]
        for sample in route.positives:
            for other in others:
                assert not routes.matches(other, sample), (
                    f"{route.name} 的正例「{sample}」沾上了 {other.name} 的触发词——两个 skill 抢同一句话"
                )


def test_反例不命中自己的触发词(table: list[routes.Route]) -> None:
    for route in published_routes(table).values():
        for sample in route.negatives:
            assert not routes.matches(route, sample), f"{route.name} 的反例「{sample}」沾上了它自己的触发词"


def test_触发词两两不交_skill之间不抢话(table: list[routes.Route]) -> None:
    listed = list(published_routes(table).values())
    for index, route in enumerate(listed):
        for other in listed[index + 1 :]:
            shared = set(route.triggers) & set(other.triggers)
            assert not shared, f"{route.name} 与 {other.name} 共用触发词 {sorted(shared)}——触发词要两两不交（MECE）"


def test_还没上线的一律没有触发词_绝不指过去(table: list[routes.Route]) -> None:
    offline = [route for route in table if not route.published]
    assert offline, "路由表里一个「还没上线」的都没有——v1 规划里还没做的 skill 也要列出来、如实标"
    for route in offline:
        assert not route.triggers, f"{route.name} 还没上线却有触发词 {list(route.triggers)}——没做出来的绝不能指"
        assert route.name not in promoted(), f"{route.name} 标了「还没上线」，但它明明在清单里——说谎的路由器"


def skill_files() -> dict[str, Path]:
    """清单里每个已发布 skill 的 SKILL.md。"""
    data = json.loads(PLUGIN_JSON.read_text(encoding="utf-8"))
    return {str(ref).rsplit("/", 1)[-1]: REPO_ROOT / str(ref).removeprefix("./") / "SKILL.md" for ref in data["skills"]}


def test_SKILL_md的说明里带着自己的触发词(table: list[routes.Route]) -> None:
    """宿主按 SKILL.md 的 description 决定调起哪个 skill：说明里要带着这个 skill 的触发词，路由表与它才说的是同一回事。"""
    import yaml

    files = skill_files()
    for name, route in published_routes(table).items():
        lines = files[name].read_text(encoding="utf-8").splitlines()
        closing = lines.index("---", 1)
        fields = yaml.safe_load("\n".join(lines[1:closing]))
        said = str(fields.get("description", ""))
        hit = [trigger for trigger in route.triggers if trigger in said]
        assert hit, (
            f"{name} 的 description 里一个自己的触发词都没有（{list(route.triggers)}）——"
            "宿主靠 description 调起 skill，路由表与它要对得上"
        )
