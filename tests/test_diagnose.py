"""诊断的第一步：在会员本机收集跟 MMB 有关的记录。只测对外行为——运行命令后看到什么。

夹具里的会话记录照着真实格式造：Claude Code 的每行带 type、cwd、message；Codex 的每行带 type、payload。
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

from helpers import REPO_ROOT, RunResult, run_python

STAMP = "2026-12-11T02:20:00.000Z"


def write_lines(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")


def claude_row(kind: str, cwd: Path, **extra: Any) -> dict[str, Any]:
    """Claude Code 会话记录里的一行（真实记录每行都带这些字段）。"""
    row: dict[str, Any] = {"type": kind, "cwd": str(cwd), "timestamp": STAMP, "sessionId": "s1", "uuid": uuid.uuid4().hex, "version": "2.1.272"}
    row.update(extra)
    return row


def said(text: str, cwd: Path) -> dict[str, Any]:
    """会员敲的一句话。"""
    return claude_row("user", cwd, isMeta=False, isSidechain=False, message={"role": "user", "content": text})


def replied(text: str, cwd: Path) -> dict[str, Any]:
    """AI 的回复。"""
    return claude_row("assistant", cwd, message={"role": "assistant", "content": [{"type": "text", "text": text}]})


def tool_failed(text: str, cwd: Path) -> dict[str, Any]:
    """一个工具返回了错误。"""
    return claude_row(
        "user",
        cwd,
        message={"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": text}]},
    )


def tool_text(text: str, cwd: Path) -> dict[str, Any]:
    """工具跑完后塞回对话里的文字——是 user 行，但不是会员说的。"""
    return claude_row(
        "user", cwd, isMeta=False, sourceToolUseID="t2", message={"role": "user", "content": [{"type": "text", "text": text}]}
    )


def meta(kind: str, **extra: Any) -> dict[str, Any]:
    """记录里的元数据行（标题、模式等），跟对话内容无关。"""
    return {"type": kind, "sessionId": "s1", **extra}


def test_本机没有相关记录时_如实说明_并给出环境与自检(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    result = install("diagnose")

    assert result.code == 0, result.output
    assert "没找到跟 MMB 有关的对话记录" in result.output, result.output
    assert "操作系统" in result.output, result.output
    assert "MMB 版本" in result.output, result.output
    assert "自检" in result.output and "还没链接" in result.output, result.output


def environment_line(output: str, harness: str) -> str:
    """环境一节里属于某个宿主的那一行。"""
    return next(line.strip() for line in output.splitlines() if line.strip().startswith(f"{harness}："))


def test_环境里带上_AI_软件的版本_从它最近的对话记录里读_没有记录就如实说不知道(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """版本号不从网上查、也不额外运行命令：Claude Code 记在对话记录的每一行上，Codex 记在第一行上。"""
    (home / ".codex").mkdir()  # 装了 Codex，但本机没有它的对话记录
    write_lines(home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl", [said("最近说的一句话", package)])

    result = install("diagnose")

    assert "版本 2.1.272" in environment_line(result.output, "Claude Code"), result.output  # 夹具里的行带这个版本
    assert "版本不知道" in environment_line(result.output, "Codex"), result.output  # 装了目录，但没有它的对话记录

    record = home / ".codex" / "sessions" / "2026" / "12" / "11" / "rollout-2026-12-11T02-20-00-abc.jsonl"
    write_lines(record, [codex_row("session_meta", {"id": "abc", "cwd": str(package), "cli_version": "0.174.0"})])

    again = install("diagnose")

    assert "版本 0.174.0" in environment_line(again.output, "Codex"), again.output
    assert "没找到" in environment_line(again.output, "WorkBuddy"), again.output  # 它的数据目录已核实，没有就是没找到


def test_Claude_Code_里在_MMB_目录中的对话_列出会员说的话和出错的步骤_不含_AI_回复(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    record = home / ".claude" / "projects" / "-tmp-make-money-buddy" / "会话1.jsonl"
    write_lines(
        record,
        [
            meta("ai-title", aiTitle="测试会话"),
            said("逐字稿怎么弄啊，在哪", package),
            replied("我先看看你的配置。", package),
            tool_failed("python3: can't open file 'x.py': [Errno 2] No such file or directory", package),
            tool_text("这是工具塞回来的文字，不是会员说的", package),
            meta("mode", mode="default"),
            said("怎么没反应", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "Claude Code" in result.output and "在 MMB 目录里" in result.output, result.output
    assert "逐字稿怎么弄啊，在哪" in result.output and "怎么没反应" in result.output, result.output
    assert "No such file or directory" in result.output, result.output  # 哪一步出的错
    assert "我先看看你的配置" not in result.output, result.output  # AI 的回复不列
    assert "工具塞回来的文字" not in result.output, result.output  # 工具产生的 user 行不算会员的话
    assert "测试会话" not in result.output, result.output  # 标题等元数据不列


def test_跟_MMB_无关的对话不读_别的目录里提到了_MMB_的才读(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    elsewhere = tmp_path / "公司网页"
    write_lines(
        home / ".claude" / "projects" / "-tmp-公司网页" / "a.jsonl",
        [
            said("帮我把页脚改成蓝色", elsewhere),
            tool_failed("Error: build failed", elsewhere),
            said("MMB 的逐字稿在哪里", elsewhere),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "帮我把页脚改成蓝色" not in result.output, result.output  # 无关的话不读
    assert "build failed" not in result.output, result.output  # 无关目录里的报错也不读
    assert "MMB 的逐字稿在哪里" in result.output, result.output  # 提到了 MMB 的才读
    assert "提到了 MMB" in result.output, result.output


def test_宿主塞进来的系统提醒_虽然也是_user_行_但不算会员说的话(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """真实记录里有这种行：任务完成通知、斜杠命令的回显。它们是 user 行、内容是字符串，但不是会员敲的。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            said("<system-reminder>后台任务结束了</system-reminder>", package),
            said("<task-notification>任务完成</task-notification>", package),
            said("<command-name>/clear</command-name>", package),
            said("<local-command-stdout>已清空</local-command-stdout>", package),
            said("<command-message>clear</command-message>", package),
            said("真的会员说的一句话", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "真的会员说的一句话" in result.output, result.output
    for tag in ("system-reminder", "task-notification", "command-name", "local-command-stdout", "command-message"):
        assert tag not in result.output, result.output


def codex_row(kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Codex 会话记录里的一行（真实记录每行是 时间、类型、载荷）。"""
    return {"timestamp": STAMP, "type": kind, "payload": payload}


def test_Codex_里的对话_也认_同一句话说两遍只列一遍_宿主塞进去的上下文不算会员的话(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    record = home / ".codex" / "sessions" / "2026" / "12" / "11" / "rollout-2026-12-11T02-20-00-abc.jsonl"
    write_lines(
        record,
        [
            codex_row("session_meta", {"id": "abc", "cwd": str(package)}),
            # Codex 自己塞进对话的上下文：role 也是 user，但不是会员说的
            codex_row("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "<environment_context>c盘用户目录</environment_context>"}]}),
            # 同一句会员的话，记录里会有两种行
            codex_row("event_msg", {"type": "user_message", "message": "问问下一步该做什么", "kind": "plain"}),
            codex_row("response_item", {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "问问下一步该做什么"}]}),
            codex_row("response_item", {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "这是 AI 的回复"}]}),
            codex_row("event_msg", {"type": "error", "message": "stream disconnected before completion"}),
            codex_row("response_item", {"type": "function_call_output", "call_id": "c1", "output": "跑完了，一切正常"}),
            codex_row("response_item", {"type": "function_call_output", "call_id": "c2", "output": "Traceback (most recent call last): 没找到文件"}),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "Codex" in result.output and "在 MMB 目录里" in result.output, result.output
    assert result.output.count("问问下一步该做什么") == 1, result.output  # 重复的只列一次
    assert "environment_context" not in result.output, result.output  # 宿主塞的上下文不算会员的话
    assert "这是 AI 的回复" not in result.output, result.output
    assert "stream disconnected" in result.output, result.output  # 连接出错
    assert "Traceback (most recent call last)" in result.output, result.output  # 工具跑失败了
    assert "跑完了，一切正常" not in result.output, result.output  # 没出错的工具返回不列


def test_记录里的钥匙和密码不原样输出_长话长报错被截短(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    record = home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl"
    write_lines(
        record,
        [
            said("我的钥匙是 ghp_abcdefghijklmnopqrstuvwxyz0123456789，帮我看看", package),
            said("cookie=sessionidabcdef123456；抖音的 token：abcdef123456", package),
            tool_failed("Error: " + "很长的报错" * 200, package),
            said("啊" * 2000, package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "ghp_abcdefghij" not in result.output, result.output
    assert "sessionidabcdef123456" not in result.output, result.output
    assert "abcdef123456" not in result.output, result.output
    assert "已隐去" in result.output, result.output
    assert "我的钥匙是" in result.output, result.output  # 话本身还在，只是钥匙被抹掉
    assert "啊" * 400 not in result.output, result.output  # 长话被截短
    assert "很长的报错" * 100 not in result.output, result.output  # 长报错被截短
    assert len(result.output) < 5000, len(result.output)


def test_太久以前的记录不看_坏掉的记录跳过_一份对话只留最近几句_总量有上限(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    folder = home / ".claude" / "projects" / "-tmp-make-money-buddy"
    long_ago = time.time() - 31 * 24 * 3600
    write_lines(folder / "旧的.jsonl", [said("上个月的事", package)])
    os.utime(folder / "旧的.jsonl", (long_ago, long_ago))
    (folder / "坏的.jsonl").write_text("这不是一行 JSON\n{坏掉了\n", encoding="utf-8")
    write_lines(folder / "长的.jsonl", [said(f"第{i}句", package) for i in range(12)])
    for number in range(30):
        write_lines(folder / f"批量{number}.jsonl", [said(f"第{number}份对话", package)])
        moment = time.time() - 60 + number  # 都在最近一分钟内，越往后越新
        os.utime(folder / f"批量{number}.jsonl", (moment, moment))

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "Traceback" not in result.output, result.output
    assert "上个月的事" not in result.output, result.output  # 超过 30 天的不看
    assert "第11句" in result.output and "第3句" not in result.output, result.output  # 一份对话只留最近几句
    assert "第29份对话" in result.output and "第0份对话" not in result.output, result.output  # 总量有上限，新的优先
    assert "还有 12 份没看" in result.output, result.output  # 看不完的如实说


def test_清单坏了_诊断照样能跑_并说清清单读不出来(package: Path, home: Path, install: Callable[..., RunResult]) -> None:
    (package / ".claude-plugin" / "plugin.json").unlink()

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "MMB 版本：读不出来" in result.output and "plugin.json" in result.output, result.output
    assert "操作系统" in result.output, result.output  # 清单坏了，环境照样列出来
    assert "没法自检" in result.output, result.output  # 自检做不了就说做不了，不能说成「没有已发布的 skill」
    assert "没有已发布的 skill" not in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_仓库不完整_找不到安装命令时_启动脚本说清怎么办(tmp_path: Path) -> None:
    """会员那份 MMB 不完整（比如没下载完）：skill 目录里的启动脚本找不到 install.py。"""
    script = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan" / "scripts" / "diagnose.py"
    broken = tmp_path / "不完整的仓库" / "skills" / "rukou" / "mmb-zhenduan" / "scripts"
    broken.mkdir(parents=True)
    shutil.copy2(script, broken / "diagnose.py")

    result = run_python(broken / "diagnose.py")

    assert result.code == 1, result.output
    assert "找不到安装命令" in result.output and "git pull" in result.output, result.output
    assert "Traceback" not in result.output, result.output


def test_会员用感叹号跑命令时_命令本身和它的输出不算会员说的话(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """真实记录里有这几种行：命令的回显、命令的输出（可能是一整个文件的内容）、警告。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            said("<command-name>!cat 配置.txt</command-name>", package),
            said("<command-message>!cat 配置.txt</command-message>", package),
            said("<local-command-stdout>文件里的第一行内容</local-command-stdout>", package),
            said("<local-command-caveat>这行是宿主的提醒</local-command-caveat>", package),
            said("<bash-input>cat 配置.txt</bash-input>", package),
            said("<bash-stdout>文件里的第一行内容</bash-stdout>", package),
            said("<bash-stderr>cat: 配置.txt: 没有那个文件</bash-stderr>", package),
            said("真的会员说的一句话", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "真的会员说的一句话" in result.output, result.output
    for text in ("文件里的第一行内容", "cat 配置.txt", "这行是宿主的提醒", "没有那个文件", "bash-"):
        assert text not in result.output, text  # 命令和它的输出都不列


def test_会员的消息里带着图片时_文字装在文字块里_也算会员说的话(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """真实记录里有这种行：会员发了一张图、附带一句话，内容不是一整个字符串而是几个文字块。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            claude_row(
                "user",
                package,
                isMeta=False,
                message={
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "帮我看看这个逐字稿"},
                        {"type": "image", "source": {"type": "base64", "data": "…"}},
                    ],
                },
            ),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "帮我看看这个逐字稿" in result.output, result.output


def test_各种写法的钥匙密码都抹掉_请求头里的_网址里的_简写的(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    google = "AIza" + "SyA1234567890" + "abcdefghijklmnopqrstuv"  # 谷歌钥匙的固定样子
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            said("curl -H 'Authorization: Bearer abcdef1234567890abcdef' https://example.com", package),
            said(f"我的谷歌钥匙 {google} 先用这个", package),
            said("http://example.com/api?key=abcdefghijklmnop1234&v=1 帮我看看", package),
            said("pwd: p@ssw0rd123", package),
            said("Cookie: sessionid=zzzz1111; other=yyyy2222", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    for secret in ("abcdef1234567890abcdef", google, "abcdefghijklmnop1234", "p@ssw0rd123", "zzzz1111", "yyyy2222"):
        assert secret not in result.output, secret
    assert "已隐去" in result.output
    assert "帮我看看" in result.output and "先用这个" in result.output  # 话本身还在


def test_JSON_里的写法_中文的密码是_网址里的账号密码_都抹掉_不像钥匙的不乱抹(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            tool_failed('{"api_key": "abcdefghijklmnopqrstuvwxyz012345", "model": "x"}', package),
            said("密码是 p@ssw0rd123，帮我看看", package),
            said("数据库地址 postgres://xiaowang:s3cretpw@db.example.com:5432/app", package),
            said("提示token过期了：请重新登录", package),
            said("这个 risk-assessment-framework-notes-2026-long 要照着做", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    for secret in ("abcdefghijklmnopqrstuvwxyz012345", "p@ssw0rd123", "s3cretpw"):
        assert secret not in result.output, secret
    assert "xiaowang" in result.output and "db.example.com:5432/app" in result.output, result.output  # 账号和主机留着
    assert "请重新登录" in result.output, result.output  # 不是密码的那句话不抹
    assert "risk-assessment-framework-notes-2026-long" in result.output, result.output  # 不是钥匙的字符串不抹


def test_一句话特别长的时候_后面藏着的钥匙也不会露出来_并且很快(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """会员的话只留前 300 个字。以前是对整段原文做替换：一万多字的英文要跑十几秒。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            said("a" * 16000 + " 钥匙是 ghp_abcdefghijklmnopqrstuvwxyz0123456789", package),
            said("b" * 16000, package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "ghp_abcdefghijklmnopqrstuvwxyz" not in result.output, result.output
    assert "已截短" in result.output and len(result.output) < 3000, len(result.output)


def filler(count: int = 2) -> list[dict[str, Any]]:
    """AI 的几大段回复：让这份记录大到以前「只读末尾 4MB」时开头会被截掉（每段约 3MB）。"""
    return [replied("填充" * 1_000_000, Path("/tmp/哪里都行")) for _ in range(count)]


def test_对话记录很长时_开头说的话也看得到_不是只读末尾(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """真机上 30 天内的 41 份记录里有 15 份超过 4MB。只读末尾会把开头跟 MMB 有关的话整段漏掉。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [said("开头说的那句话", package), *filler(), tool_failed("Error: 开头之后出的错", package), *filler(), said("结尾说的那句话", package)],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "开头说的那句话" in result.output and "结尾说的那句话" in result.output, result.output
    assert "开头之后出的错" in result.output, result.output
    assert "填充" not in result.output, result.output


def test_Codex_的记录很长时_开头的目录信息和会员的话也看得到(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """Codex 把「这次对话在哪个目录」记在第一行；只读末尾就不知道目录在哪，整份对话都会被当成跟 MMB 无关。"""
    record = home / ".codex" / "sessions" / "2026" / "12" / "11" / "rollout-2026-12-11T02-20-00-abc.jsonl"
    write_lines(
        record,
        [
            codex_row("session_meta", {"id": "abc", "cwd": str(package), "cli_version": "0.174.0"}),
            codex_row("event_msg", {"type": "user_message", "message": "开头问的那句话", "kind": "plain"}),
            codex_row("response_item", {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "填充" * 1_000_000}]}),
            codex_row("response_item", {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "填充" * 1_000_000}]}),
            codex_row("event_msg", {"type": "user_message", "message": "结尾问的那句话", "kind": "plain"}),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "在 MMB 目录里" in result.output, result.output
    assert "开头问的那句话" in result.output and "结尾问的那句话" in result.output, result.output


def test_Codex_里工具失败时写的是_Exit_code_也认得出_别的目录里的对话不读(
    package: Path, tmp_path: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """Codex 0.174.0 源码里落盘的写法是「Exit code: N」。MMB 自己的安装命令失败时不甩 traceback，只靠这个认。"""
    folder = home / ".codex" / "sessions" / "2026" / "12" / "11"
    elsewhere = tmp_path / "公司网页"
    write_lines(
        folder / "rollout-2026-12-11T02-20-00-abc.jsonl",
        [
            codex_row("session_meta", {"id": "abc", "cwd": str(package)}),
            codex_row("response_item", {"type": "function_call_output", "call_id": "c1", "output": "跑完了，Exit code: 0，一切正常"}),
            codex_row("response_item", {"type": "function_call_output", "call_id": "c2", "output": "Wall time: 0.2 seconds\nExit code: 1\n问题：清单读不出来"}),
        ],
    )
    write_lines(
        folder / "rollout-2026-12-11T02-21-00-def.jsonl",
        [
            codex_row("session_meta", {"id": "def", "cwd": str(elsewhere)}),
            codex_row("event_msg", {"type": "user_message", "message": "帮我把页脚改成蓝色", "kind": "plain"}),
            codex_row("response_item", {"type": "function_call_output", "call_id": "c3", "output": "Exit code: 1\nbuild failed"}),
            codex_row("event_msg", {"type": "user_message", "message": "MMB 的逐字稿在哪里", "kind": "plain"}),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "清单读不出来" in result.output, result.output  # Exit code: 1 的那一步
    assert "Traceback" not in result.output, result.output
    assert "一切正常" not in result.output, result.output  # Exit code: 0 不算出错
    assert "帮我把页脚改成蓝色" not in result.output, result.output  # 别的目录里的事不读
    assert "build failed" not in result.output, result.output
    assert "MMB 的逐字稿在哪里" in result.output and "提到了 MMB" in result.output, result.output


def section(output: str, title: str) -> str:
    """输出里某一节的内容：从标题行到下一个空行。"""
    lines = output.splitlines()
    start = lines.index(title) + 1
    end = next((number for number in range(start, len(lines)) if not lines[number].strip()), len(lines))
    return "\n".join(lines[start:end])


def test_跟_MMB_有关的对话太多时_只列最近的一批_并说还有多少没列(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    claude = home / ".claude" / "projects" / "-tmp-make-money-buddy"
    codex = home / ".codex" / "sessions" / "2026" / "12" / "11"
    for number in range(20):
        write_lines(claude / f"c{number}.jsonl", [said(f"Claude 第{number}份", package)])
    for number in range(6):
        write_lines(
            codex / f"rollout-2026-12-11T02-{number:02d}-00-abc.jsonl",
            [
                codex_row("session_meta", {"id": "abc", "cwd": str(package)}),
                codex_row("event_msg", {"type": "user_message", "message": f"Codex 第{number}份", "kind": "plain"}),
            ],
        )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert result.output.count("\n  [") == 25, result.output  # 加起来有上限
    note = section(result.output, "说明")
    assert "有 26 份" in note and "只列了最近的 25 份" in note, note  # 没列的说一声


def test_记录太多看不完时_读不了的_还不会读的宿主_都如实说一声(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    claude = home / ".claude" / "projects" / "-tmp-make-money-buddy"
    for number in range(23):
        write_lines(claude / f"c{number}.jsonl", [said(f"第{number}份对话", package)])
    (claude / "打不开的.jsonl").mkdir()  # 一个目录占着记录的名字：读不了

    result = install("diagnose")

    assert result.code == 0, result.output
    note = section(result.output, "说明")
    assert "Claude Code：最近 30 天里有 24 份记录，这次只看了最近修改的 20 份，还有 4 份没看" in note, note
    assert "1 份记录读不了" in note, note
    # 还不会读记录的宿主也在这里如实说
    assert (
        "DeepSeek Harness：它的会话记录是带版本号的专有格式，还没核实怎么读；会话日志是 Zstandard 压缩的专有格式，钩子脚本读不了"
        in note
    ), note
    assert "WorkBuddy：它的会话记录存在哪里还没核实" in note, note


def test_Codex_把七天以上的记录压缩存放时_读得了就读_读不了就如实说(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """Codex 0.174.0 起会把 7 天以上的记录压成 .jsonl.zst；只有 Python 3.14 起读得了。"""
    try:
        from compression import zstd  # type: ignore[import-not-found]
    except ImportError:
        zstd = None
    record = home / ".codex" / "sessions" / "2026" / "12" / "04" / "rollout-2026-12-04T02-20-00-old.jsonl.zst"
    record.parent.mkdir(parents=True)

    if zstd is None:
        record.write_bytes(b"\x28\xb5\x2f\xfd\x00\x00")  # 读不了的压缩文件
        result = install("diagnose")

        assert result.code == 0, result.output
        assert "1 份记录过了 7 天、被它自己压缩存放" in section(result.output, "说明"), result.output
    else:
        rows = [
            codex_row("session_meta", {"id": "old", "cwd": str(package)}),
            codex_row("event_msg", {"type": "user_message", "message": "上周问的那句话", "kind": "plain"}),
        ]
        record.write_bytes(zstd.compress("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows).encode("utf-8")))
        result = install("diagnose")

        assert result.code == 0, result.output
        assert "上周问的那句话" in result.output, result.output


def test_上下文压缩后_AI_写的摘要_别的会话发来的消息_都不算会员说的话(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """真实记录里有这几种 user 行：对话太长后宿主让 AI 写的摘要（isCompactSummary）、另一个会话发来的消息（origin 是 peer）。"""
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            claude_row(
                "user",
                package,
                isMeta=False,
                isCompactSummary=True,
                isVisibleInTranscriptOnly=True,
                message={"role": "user", "content": "This session is being continued from a previous conversation. 摘要的正文"},
            ),
            claude_row(
                "user",
                package,
                isMeta=False,
                origin={"kind": "peer", "from": "a4e570a3", "sender": "worker"},
                message={"role": "user", "content": "另一个会话发来的消息"},
            ),
            claude_row("user", package, isMeta=False, origin={"kind": "human"}, message={"role": "user", "content": "真人敲的一句话"}),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "真人敲的一句话" in result.output, result.output
    assert "摘要的正文" not in result.output and "另一个会话发来的消息" not in result.output, result.output


def test_宿主把系统提醒附在会员一句话后面时_只留会员说的那部分(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    write_lines(
        home / ".claude" / "projects" / "-tmp-make-money-buddy" / "s.jsonl",
        [
            said("真的会员说的一句话\n<system-reminder>这是宿主附带的提醒</system-reminder>", package),
            said("另一句话<task-notification>后台任务结束的通知</task-notification>", package),
        ],
    )

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "真的会员说的一句话" in result.output and "另一句话" in result.output, result.output
    assert "宿主附带的提醒" not in result.output and "后台任务结束的通知" not in result.output, result.output


def test_Codex_里空的出错消息_不列成一条空的出错(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    record = home / ".codex" / "sessions" / "2026" / "12" / "11" / "rollout-2026-12-11T02-20-00-abc.jsonl"
    write_lines(record, [codex_row("session_meta", {"id": "abc", "cwd": str(package)}), codex_row("event_msg", {"type": "error", "message": ""})])

    result = install("diagnose")

    assert result.code == 0, result.output
    assert "出错：" not in result.output, result.output
    assert "没找到跟 MMB 有关的对话记录" in result.output, result.output


def test_宿主的用户目录核实之后_没目录就说没找到_有目录也不谎报装了(
    package: Path, home: Path, install: Callable[..., RunResult]
) -> None:
    """WorkBuddy 的用户配置目录已由官方 FAQ 核实；但 MMB 装 skill 时也会建 ~/.workbuddy/skills，看到目录不能断定装了它。"""
    result = install("diagnose")

    assert result.code == 0, result.output
    line = environment_line(result.output, "WorkBuddy")
    assert "没找到" in line, line

    install()  # 安装命令会建出 ~/.workbuddy/skills

    again = install("diagnose")

    line = environment_line(again.output, "WorkBuddy")
    assert "~/.workbuddy" in line and "不能确定" in line, line
    assert "装了（" not in line, line


def test_启动脚本不按层数找仓库_目录层级变了也找得到(home: Path, tmp_path: Path) -> None:
    """skill 目录以后可能挪到别的层级；启动脚本要一层层往上找带安装命令的那一层，而不是数层数。"""
    script = REPO_ROOT / "skills" / "rukou" / "mmb-zhenduan" / "scripts" / "diagnose.py"
    deeper = tmp_path / "仓库" / "多出来的一层" / "再多一层" / "入口" / "mmb-zhenduan" / "scripts"  # 比仓库里深了两层
    deeper.mkdir(parents=True)
    shutil.copy2(script, deeper / "diagnose.py")
    shutil.copy2(REPO_ROOT / "install.py", tmp_path / "仓库" / "install.py")
    shutil.copytree(REPO_ROOT / "mmb", tmp_path / "仓库" / "mmb", ignore=shutil.ignore_patterns("__pycache__"))

    result = run_python(deeper / "diagnose.py")

    assert result.code == 0, result.output
    assert "MMB 诊断用的本机记录" in result.output, result.output
