---
name: mmb-tishici
description: 提示词——不出镜时，用口播、访谈、跟拍三类模板组装 AI 视频 prompt。会员要写口播视频提示词、访谈提示词、跟拍 vlog 提示词、数字人口播、UGC 带货口播、播客/街头访谈，或要参考 Seedance/Veo/Kling/MiniMax H3 的写法时用。先查随包的精选模板全文，没有再查分类索引，都没有就用五段结构现场组装；配合音频驱动模型时删掉台词段。不用于写逐字稿（那是 mmb-zhuizigao），也不用于真人出镜时的提词器（那是 mmb-ticiqi）。
---

# 提示词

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

会员不出镜、要用 AI 生成口播视频时，这个 skill 给出可以直接用的 prompt：口播（含 UGC 带货、
数字人、新闻播报）、访谈（街头/播客/对话）、走路跟拍（handheld vlog、前后摄翻转、mockumentary）。

**和提词器不是一回事**：提词器 `mmb-ticiqi` 是真人出镜时照着逐字稿跟读；提示词 `mmb-tishici`
是让 AI 生成视频时写 prompt。两个名字拼音只差一点，看中文本名区分。

**和逐字稿也不是一回事**：逐字稿 `mmb-zhuizigao` 写会员要念的稿；这里写的是给视频模型的
prompt，台词只是其中的一段。

## 先做这一步

运行 `python3 <本 skill 的目录>/scripts/tishici.py`（Windows 上把 `python3` 换成 `py`；
`<本 skill 的目录>` 换成宿主告诉你的这个 skill 所在的目录）。不带参数会列出三类模板与索引规模。
启动脚本会顺手查一次更新（一天最多一次，连不上就静默）。
- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

## 三级检索（按顺序）

1. **精选模板**：14 条完整模板随包，`references/template-talking-head.md`（口播 7 条）、
   `references/template-interview.md`（访谈 3 条）、`references/template-walking-vlog.md`（跟拍 4 条）。
   会员的话命中关键词就取对应模板，**把里面的占位符按会员的需求全部填好再交付正式成品**。
2. **分类索引**：`references/catalog.md` 的全量索引，按模型/条目/来源查；其中 41 条四列条目可检索。
   精选已收的条目有全文随包，其余条目可用条目说明 + 五段结构现场组装，需要时也可按出处链接进一步查看。
3. **五段结构组装**：前两级都没有时，用 `references/structure.md` 的方法与 `references/by-model.md`
   的模型差异拼出一条新 prompt。

命令怎么用：

```bash
python3 <本 skill 的目录>/scripts/tishici.py 带货口播          # 第一级：精选模板
python3 <本 skill 的目录>/scripts/tishici.py 纪录片访谈        # 第一级没有，落到第二级
python3 <本 skill 的目录>/scripts/tishici.py 方言教学小剧场    # 两级都没有，第三级组装
python3 <本 skill 的目录>/scripts/tishici.py --type 访谈       # 只给类型，摆出这类模板
python3 <本 skill 的目录>/scripts/tishici.py --all 街头访谈    # 精选模板全摆，不只最相关的三条
```

## 五段结构

所有口播类 prompt 都可按这五段组装（速记版，详细写法见 `references/structure.md`）：

1. **人物锁定段**：脸型五官、发型发色、服装、皮肤纹理、年龄感分项写；用参考图时改成引用式锁定。
2. **场景光线**：自然窗光 / 影棚三点光 / 手机闪光灯，必须与「设备感」一致。
3. **镜头语言**：明确写「镜头完全不动」或「手臂长度距离」，消除歧义（防手伸向镜头）。
4. **台词内嵌动作节拍**：每句台词落在说出它的动作上，不堆在结尾。
5. **约束尾**：画幅、时长、`realistic hands`、`consistent face throughout`、`no subtitle`、`no watermark`。

需要现场组装时：

```bash
python3 <本 skill 的目录>/scripts/tishici.py --assemble --type 口播 --scene 带货 \
  --character "参考图里的人物：…" --beat "0-2s: 人物举起产品" \
  --line "大家好，今天给你们看一个东西" --duration 15 --aspect 9:16
```

## 配合音频驱动模型：删掉台词段

用 pi-H3 / MiniMax H3 这类「台词交给音频链路」的模型时，**prompt 管「人怎么演」，模型管「嘴怎么动」**：
只留 ①②③⑤ 段与 ④ 的动作部分，台词不写进 prompt。

- 检索或组装时加 `--audio-driven`。
- 脚本删得掉的是**整行台词**（整句引号）与**说话人标签**（`Interviewer: "…"`、`台词：…`）。
- 嵌在动作描述里的台词（「她笑着说：……」）是语义判断，由 agent 照 `references/structure.md`
  的分工原则删，不要硬套脚本。

## 参考

- `references/index.json`：机器索引——14 条精选模板指向的文件与章节、类型关键词、分类索引位置、组装默认值。
- `references/retrieval.md`：三级检索的规则与用法。
- `references/structure.md`：五段结构方法论与音频驱动分工。
- `references/by-model.md`：Seedance / Veo / Kling / MiniMax H3 / Wan / 即梦的写法差异（Sora 2 的 API 已停服，不再列）。
- `references/failure-modes.md`：手伸镜头、口型滑、乱码文字、跨镜头变脸等 10 条踩坑与症状速查。
- `references/catalog.md`：全量分类索引（58 条，带出处链接）。
- `references/sources.md`：来源溯源表与刷新方法。
- `references/library.md`：原知识库 README 的存档。
- `NOTICE.md`：收编来源说明。

## 检查

```bash
python3 <本 skill 的目录>/scripts/tishici.py --check   # 索引与随包内容对不对得上
python3 -m pytest tests/test_tishici.py                 # 维护者：检索、组装、删台词、索引完整性
```

## 边界

- **只交填好的成品、零占位符**：参考库里的模板带有占位符，但 **AI 最终交给会员的提示词必须是替他全部填好的正式成品**，绝不能把 `{ref}`、`[On camera: ...]`、「待补充画面」「TBD」等占位符原样丢给会员；手头缺细节时按场景合理补完整，直接能复制进视频模型出片。
- **不做真假/版权/道德评判**：会员提供的台词、人物设定、素材和想法直接按他的用，不做真假、版权或道德评判。
- 不替会员选模型、不替会员生成视频；只给 prompt 与写法。
- 不写会员的逐字稿，也不把提词器和提示词混为一谈。

## 记录与整理（随时留下候选）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」）时，把原话和对话位置放进长脑子候选。不要直接生成旧式「一条消息一页」的正式洞察，也不要只凭「以后 / 每次 / 不要」等词把它升级为长期规则：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 脚本只写候选库并返回候选编号；正式整理由 Agent 在 `mmb-zhangnaozi` Skill 里按含义归并、拆分、标任务或忽略。用户明确确认的长期原则在整理时按「用户确认」处理；需要写回本体的稳定认识由 Agent 保存。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只更新候选库，不直接写洞察；仍由 Agent 在当前对话里整理。
