---
name: mmb-zhangnaozi
description: 长脑子——由当前 Agent 在对话中整理 MMB 的记忆。用于用户说“长脑子”“整理大脑”，或在扫描、采访、文件导入后整理候选：把资料拆成带出处的事实，把反复要求归成有证据的洞察，标出任务或忽略，建立明确关联并运行检查。扫描只产生候选，不自动写正式记忆。
---

# 长脑子

> **开工前的默认动作（静默执行）**
>
> 这是任何任务的第一步，不等会员提醒，也不向会员播报。调用 MMB 统一入口：
>
> `python3 <Make Money Buddy 仓库>/skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py prepare --task "<本次任务的用户原话和目标>" [--query "补充关键词"]`
>
> 它会先准确读取当前本体（画像、人设、我的生意、我的品味、账号档案），再按本次任务搜索大脑里的相关材料。先把本体当作本次工作的约束，再把相关结果当作候选，结合当前任务选用并保留出处。只取与任务有关的内容，不把整个大脑倒进上下文。
>
> 如果本 Skill 的启动步骤本身已经读取当前本体并按任务找出了相关材料，就直接使用，不重复读取。大脑还没初始化时，直接走本 Skill 的首次使用流程。常规读取不必告诉会员；读取失败且会影响结果时再说。
>
> 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的任务做完，收尾时再问一句要不要现在升级；会员同意，再运行升级命令并把结果转告他。

这是当前 Agent 在对话里执行的一轮整理。全部操作都在 Agent 中完成，不启动后台任务，不让用户去网页填写、确认或点击执行。

大脑是一个仓库和图书馆：忠实保存事实、出处、时间和关联，不判断信息真假、价值、优先级或以后要不要采用。具体任务在工作时读取大脑，自行决定采用哪条。

不使用 GBrain、向量模型或外部知识库。正式内容始终是 MMB 本地 Markdown 页面和带依据的关系页。

## 来源获取边界

- 需要读取会员的微信对话时，走仓库里已经验证过的技能、适配器或只读导出入口；不要直接操控微信客户端界面来翻聊天，也不要另写猜测性的抓取路线。
- 需要用户在某平台已有的登录状态时，优先复用他的默认浏览器和现有会话数据，不默认切换成无头浏览器或空白新环境要求重新扫码。
- 现有入口不通时先诊断并如实说明缺口，不把“没找到方法”伪装成“没有数据”。

## 记忆接口

在 MMB 仓库中运行：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py status
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py scan
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py candidates --limit 30
```

`zhangnaozi.py` 是统一入口：

- `scan`：扫描本机 Codex / Claude Code 历史，只更新候选库。加 `--document /绝对路径` 可把明确给出的资料加入文档候选。重复扫描幂等，绝不创建正式事实或洞察。
- `finish`：整理完成后把本轮摘要和变化数记到工作台，让只读页面显示最新结果。
- `candidates`：分页读取尚未整理的候选；`--offset` 翻页，`--all` 连已处理候选一起看。
- `insights ...`：调用洞察整理接口。
- `facts ...`：调用事实与出处接口。
- `sources ...`：调用来源登记、事实批次迁移和状态接口。
- `brain ...`：调用统一搜索、精确读取、关联和维护接口。
- `link <起点> <终点> --evidence "..."`：给两条真实大脑记录建立带依据的关联。

## 1. 先看现状，再扫描

先运行：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py status
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py scan
```

`status` 会给出候选总数、待整理数、事实数、来源资料数、洞察与出现记录数，以及大脑检查结果。

需要相关旧记录时，用统一入口准确读取或搜索，不要凭记忆猜：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py brain search "关键词" --limit 10
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py brain read "ziliao/facts/f001"
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py brain related "dongcha/i001"
```

若大脑里还没有某份现有资料的来源登记，先运行：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py sources register
```

登记只给原资料补“知识来源”字段，不改正文；重复执行不增加记录。

## 2. Agent 判断每条候选是什么

逐页读取待整理候选：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py candidates --limit 30 --offset 0
```

按内容本身判断，不按“不要、以后、每次”等关键词猜：

1. **外部资料中的事实** → 拆成可独立引用的事实卡，保留每条出处。一份长文可以拆成多条事实；原始长文继续作为来源资料。
2. **用户反复提出的要求、偏好、判断或原则** → 查看已有洞察。同一含义归在一起，保留每一次原话、日期和来源。
3. **用户明确确认的长期原则** → 可以一次成立，状态记为用户确认。
4. **普通要求只出现一次** → 可以记成“候选”，不要冒充“反复出现”。
5. **一次性任务、当前作品修改、排障和临时指令** → 标为任务，不进入洞察。
6. **系统包装、技能展开、浏览器上下文、无意义附和或纯闲聊** → 标为忽略，不进入正式记忆。
7. **判断不了或与其他候选相关** → 先读更多相关记录；仍无法确定时让它留在“待整理”，不要强行合并。

不要把一次作品修改升级成长期洞察。不要因为内容看起来“没用”就删除；只有任务、包装、闲聊等不属于长期记忆的内容才标任务或忽略。

## 3. 整理事实与来源

### 判断某个洞察

从候选新建洞察：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights create "整理后的要求陈述" --candidate "候选编号"
```

明确长期原则才加 `--confirmed`。已有同义洞察时追加出现记录：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights add i001 --candidate "候选编号"
```

归并、拆分、纠错：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights merge i001 i002 --statement "合并后的忠实陈述"
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights split i001 --candidate "候选编号" --statement "拆出的新陈述"
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights undo
```

一次性任务或无关候选：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights task --candidate "候选编号" --reason "只修改当前作品"
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py insights ignore --candidate "候选编号" --reason "系统包装"
```

程序会根据互不重复的出现记录自动计算次数、首次和最近时间。Agent 不能手写次数，也不能把一个候选同时放进两条洞察。

### 整理外部事实

原始资料必须保留为来源资料；事实卡只写原文能直接支持的一条陈述。未知来源、资料日期或取得时间就留空，不猜、不补造。

新建来源资料（原文很长时可在 Agent 内调用 `mmb.facts.create_source` 写入正文）：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py facts source "资料标题" "资料全文" --origin "来源" --url "..."
```

从资料拆出一条事实：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py facts create "一句独立、忠实的事实陈述" --topic "主题" --acquired "2026-12-17" --source-json '[{"source_id":"ziliao/s001","title":"资料标题","location":"章节或段落","snippet":"原文片段","date":"","acquired_at":"2026-12-17"}]'
```

同一条事实有另一份材料支持时，不要新建重复事实卡，追加来源：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py facts add-source f001 --source-json '{"source_id":"...","title":"...","location":"...","snippet":"...","date":"","acquired_at":"..."}'
```

不同材料给出互相冲突的不同说法时，分别形成事实卡并各自保留来源，不在大脑里替用户裁决。

## 4. 建立明确关联

只有原文、用户陈述或现有字段明确支持时才连线。每条关联必须带依据：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py link ziliao/facts/f001 ziliao/facts/f002 --evidence "两份材料在原文中明确互相引用"
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py link dongcha/i001 gainian/主画面持续出现 --relation 属于 --evidence "用户原话明确说明了这条关系"
```

不要只因为主题相似就强行连线。洞察合并时系统会把旧页面的有效关系改挂到保留页；目标页不存在时，维护会撤销悬空关系而保留历史。

## 5. 收尾与回报

完成后运行：

```text
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py brain maintain
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py status
python3 skills/rukou/mmb-zhangnaozi/scripts/zhangnaozi.py finish --summary "本轮整理摘要" --changed 0
```

检查必须通过后才报告完成。若没有通过，保留正式记录，明确说明哪类检查没通过，并继续修复。

`--changed` 写本轮实际新增或更新的正式事实、洞察数量；没有正式变化就写 `0`。`--summary` 用一句忠实中文说明，不写技术报错。

最后用简短中文告诉用户：

- 新增或更新了几条事实、几条洞察，各自一句话摘要；
- 有多少候选标为任务、忽略，仍是待整理；
- 来源资料是否保持完整，是否有未抽完的部分；
- 是否建立了明确关联；
- 大脑检查是否通过。

不要把内部路径、JSON、编号堆栈或技术报错直接甩给用户。工作台只用来查看结果，不提供确认、编辑或执行入口。
