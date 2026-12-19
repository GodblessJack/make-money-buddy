---
name: mmb-donghua-hyperframes
description: 动画·HyperFrames 版——用 HyperFrames 把会员的内容做成动画视频：竖屏短片、宣传片、片头、动态文字、图表动画、字幕动画、真人知识口播。三个动画版本之一，完全独立：自带 37 条通用模板 + 1 条 MMB 自有「知识口播」工程模板、自己的选单页、提示词骨架、施工与质检。由门面 mmb-donghua 转交，或会员点名「用 HyperFrames 那个」时直接运行。
---

# 动画·HyperFrames 版（mmb-donghua-hyperframes）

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

三个 **动画版本** 之一，和苍述版、OpenFilm 版平级且互不相关。输入是一份**需求简报**（会员原话、要讲的内容、素材在哪、画幅与时长），输出是成片 MP4；装不上 HyperFrames 时降级交付「方向 + 提示词 + 模板」。

本 skill 不负责判断「该不该用 HyperFrames」——那是门面 `mmb-donghua` 的事。被转交到这儿，就按这儿的方法做。

## 第一步：环境自检与读大脑

先运行本版本的自检启动脚本（Windows 上把 `python3` 换成 `py`）：

```bash
python3 <本skill目录>/scripts/preflight_hyperframes.py
```

它一次做三件事：顺手检查 MMB 更新提醒；检查本机 Node.js（≥18）、FFmpeg/ffprobe、HyperFrames CLI、中文字体和随包模板库（37 条通用 + 1 条 MMB 知识口播），全中文给出当前模式（完整渲染 / 降级交付）与修复建议；读出大脑里的账号档案、画像、最近逐字稿与近期工作日志。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

再结合下面四样补齐上下文，补不了再问（一次只问一个）：

1. **简报本身**：会员原话、内容、画幅、时长、有没有点名模板。
2. **大脑**：上面脚本读出的账号档案（品牌名、口吻、专名表、禁用词）、最近做过什么。
3. **当前项目**：工作区里已有的逐字稿、素材目录、以前做过的片子。
4. **这次带来的素材**：截图、录屏、真人视频——**素材只是素材**，真人实拍、会议录屏都是可选的一层，用不用、怎么用由本 skill 按片子需要决定。

猜出来的上下文写成 JSON：`request`、`content`、`brand`、`prefill`（产品名/卖点/官网/主色）、`aspect`、`duration`。猜错会员在选单页上改。

## MMB 自有模板：知识口播

索引第一条 `mmb/knowledge-speaker` 是 Make Money Buddy 自己的「真人 + 图形」知识口播模板，工程在 `library/templates/mmb-knowledge-speaker/`。固定 1080×1440、18 秒示范、黑色与米白底配荧光绿和橙红；真人在开场与结论出现，机制、数字和责任用图形段演。它已经把顶部章节、大字幕、底部平台安全区和每段节奏排好，检查为 0 个错误。

会员已经有明确要讲的真人内容、需要把知识讲成能获客的片子时，首选默认模板就是它：复制工程，把抽象人物换成净剪口播，只替换五场文字、字幕和时长，不重挑版式。只有会员明确要换一种视觉方向、或者这条内容不适合真人口播时，才展示其他模板。

## 选单页（本版本自己的，写入工作台）

候选 3–6 条，第一个是推荐。检索本 skill 的索引：

```bash
grep -i "关键词" <本skill目录>/library/index.jsonl
```

按语义挑：要「酷的文字动画」找 kinetic/typography；要「介绍 App」找 product/launch/app；竖屏优先 `1080x1920`。运行脚本把选单页作为合规交付物写入工作台（`~/.mmb/deliverables/mmb-donghua-hyperframes/<编号>-v<版本>/`，类型「选单页」，完全自包含、无外部请求）：

```bash
python3 <本skill目录>/scripts/build_picker_hyperframes.py \
  --candidates <工作区>/.mmb/donghua/candidates.json \
  --context    <工作区>/.mmb/donghua/context.json
```

`--candidates` 也支持直接写逗号分隔的模板 id。需要额外输出单文件副本可加 `--out <路径>`。**默认路径不选模板**：有 MMB 默认风格时直接制作，不弹选择页。确实需要会员在多个模板间选择时，脚本写完工作台选单页会自动打开默认浏览器，会员当场选完再继续；自动化测试加 `--no-open`。不能自动拉起浏览器时，才把打印出来的 `index.html` 路径发给会员。页面自带分类、推荐位、缩略图、变量表单（预填）和「复制指令」（含剪贴板受限时的全选兜底框）。页面不持有状态。

会员选完会粘回一段指令，或直接说「就第一条」：

```
[MMB-动画·选择]
模板: awesome/app-promo
模板名: ...
内容: ...
变量: 产品名=…；主色=…
画面: 1080×1920，约 15 秒
[MMB-动画·结束]
```

## 从选择到提示词

先看模板记录（`id` 在 index.jsonl 里的那条，`usable` 字段标了可用性）：

- **`usable: true`**（MIT，HyperFrames 时间线源码）：复制进项目 → 「源码直用三步修复」→ 按变量替换文案/配色/数字，结构与时间线不动。
- **提示词模板**（MIT 但 `usable: false` / 无源码）：HTML 只是演示页 → 照 `prompt.md` 的提示词**重建**。提示词也是模板——它把怎么动、什么样说死了，照样能照着做出成片。
- **HyperFrames 官方**：`npx hyperframes add <名字>` → 按挂载要点挂好 → 改文案与品牌变量。
- **只有描述**（会员自己从外部库取的场景）：照描述重建，三段分别当分镜、可改项、美术方向。
- **「不用模板，按内容自写」**：读 `references/writing-prompts.md` 的骨架自写。

写提示词守三段结构：**怎么动（分镜）→ 换什么（变量）→ 什么样（美术）**；时长、画幅、必须逐字不变的文案要说死。

### 源码直用三步修复（实测得出）

1. **`studio_missing_editable_id`**：给带 `data-track-index` / `data-composition-id` 却没有 `id` 的元素补稳定 id。
2. **`css_transition_used` / `gsap_non_transform_motion`**：删 CSS `transition:`；`left/top/width/height/letterSpacing` 的补间改成 `x/y/xPercent/yPercent/scale`。
3. **`non_deterministic_code`**：`Math.random()` / `gsap.utils.random()` 换成固定种子的伪随机（或由循环序号决定的表达式）。

修完 `check` 0 错误，再 `snapshot --review` 抽帧确认。

### 时间线注册是对象不是数组（实测）

`window.__timelines` 的键必须是 composition id：`window.__timelines = window.__timelines || {}; window.__timelines["<composition-id>"] = tl;`。写成数组再 `.push(tl)` 会在渲染时抛 `TypeError: window.__timelines.push is not a function`，渲染直接失败。

### 字体名必须可解析（实测）

CSS 里写了 `"Noto Sans CJK SC"` 这类具体字体名却没 `@font-face` 声明，质检会报 `font_family_without_font_face` 并拦下渲染。要中文兜底就用通用族 `system-ui, sans-serif`，或真的写 `@font-face`。

### 根属性必须写死（实测：不写会渲错）

- **宿主根 `data-duration` = 模板时长**。官方模板挂载后不改宿主 `#root` 的 `data-duration`，渲染会被截到脚手架默认的 10 秒。
- **MIT 独立页复制进项目时**，把提示词里的画幅与时长写死到根合成元素；否则默认 1920×1080、时长靠推断。场景平铺没有根容器的（如 social-ad），在 `<body>` 里补一个带 `data-composition-id`/`data-duration` 的根容器。

### 官方模板挂载要点（实测）

`npx hyperframes add <名字> --json` 的 snippet 直接塞进宿主会漏属性。挂载时补齐：

```html
<div id="clip-<名字>" class="clip" data-composition-id="<名字>"
     data-composition-src="compositions/<名字>.html" data-start="0"
     data-duration="<时长>" data-track-index="0"
     data-width="1080" data-height="1920"></div>
```

9 条官方广告模板实测全部通过（`add` 偶发注册表超时，重试一次；notes-reveal 的布局遮挡报错时点敏感，复跑通过）。

### 照提示词模板重建要点（三条重建验证得出）

1. 布局属性不能补间（同三步修复第 2 条）。
2. 暗底灰字对比度不够会被 `contrast` 判错：`#64748B` → `#94A3B8` 或更亮。
3. 第 0 帧不能是空背景（社交平台封面就是第一帧）：页头/标题从 0 秒就在。
4. DrawSVG 插件不在随包 GSAP 里：画线用 `stroke-dasharray/stroke-dashoffset`。
5. 计数器保持确定性：GSAP `onUpdate` 从补间值派生文本。

## 真人素材与字幕

- **真人实拍/录屏**：作为 `<video>` 素材层嵌入（时间打在 `<video>` 上，不打包一层；保留声音用 `data-has-audio="true"`）。画幅不同先按竖屏规则裁，不许黑边。
- **画中画里必须是真视频**：用户点名要画中画或引用一段人物/界面录屏时，要放完整、会随时间变化的视频素材；静态图片可以承担说明卡，不能假装成“正在讲话的画中画”。交付前至少在不同时间点看两帧，确认人物嘴、手或界面内容实际在动。
- **开屏先抓人**：第 0 秒就有主体，前几秒不能用一大段空背景、慢淡入或无关过场拖住；把最强证据、问题画面或结果先亮出来，再进入展开。
- **产品截图要看得见重点**：讲软件界面时优先用对应页面的核心区域全屏或大比例特写，裁掉无关菜单、侧栏、浏览器栏和空白；不要缩成只看得清大标题的小卡片。说“本体”就贴本体，说“大脑”就贴大脑，画面必须和当句说的东西一致，缩到手机尺寸仍能辨认关键内容。
- **对标素材只用于学习**：竞品的缩略图、账号头像、水印、原字幕和原片片段不得混进我们的成片，除非用户明确指定要作为评论或对比对象使用；旁白也不自曝“抄了谁的视频”。只学结构、节奏、动效和版式。
- **只加字幕的请求**（门面会转过来）：走字幕能力——转写→时间轴→字幕块，样式从字幕零件里选，画面其余部分不动。
- **背景配乐**：把音频文件放进项目根目录，写 `<audio src="<文件名>" data-start="0" data-duration="<时长>" data-volume="0.5"></audio>` 挂在合成根里。实测 `check` 通过、`render` 产出的 MP4 同时带 H.264 视频轨与 AAC 48kHz 立体声轨。没有现成曲子时，用 FFmpeg 合成一条柔和和弦底乐即可（三路 `sine` 混音 + 淡入淡出），不需要联网。

## 执行（HyperFrames）

```bash
npx hyperframes doctor --json          # FFmpeg 不 ok 就先把提示给会员
npx hyperframes usage --json           # 套餐用量；unknown 就如实说 unknown
npx hyperframes init <项目> --resolution portrait --non-interactive --skip-skills
npx hyperframes add <官方模板名> --dir <项目> --no-clipboard   # 只有用官方整片模板时
```

默认 1080×1920、30fps、15 秒（简报另有指定按简报）。改完**必须**：

```bash
npx hyperframes check --json --dir <项目>       # 0 error；warning 逐条判断
npx hyperframes snapshot --review --dir <项目>  # 抽帧看画面
```

版心按安全区（竖屏左右各留约 200/300px）。出片：会员确认预览、明确要文件、或说了「别停」→ `npx hyperframes render --dir <项目>`。否则停在预览。

## 外部库

本 skill 的索引（`library/index.jsonl`）由 `scripts/build_index.py` 汇总：MMB 自有 1 条、MIT 仓库 awesome-hyperframes-prompt 28 条、HyperFrames 官方注册表整片模板 9 条，共 **38 条模板 = MMB 自有 1 条 + 外部现成工程 14 条（官方 9 条 + 源码直用 5 条）+ 提示词模板 23 条**。MMB 自有记录单独保存在 `library/mmb_templates.jsonl`，重建外部索引不会覆盖。Scenes 这类在线库不在这个索引里：会员想用，让他用自己的账号接官方 MCP（`claude mcp add --transport http scenes https://scenes.design/mcp`），取到的描述照「只有描述」那条路重建。

## 装不上 HyperFrames（降级）

缺 Node/FFmpeg 或安装失败时照样交付：**选定的方向 + 写好的完整提示词 + 模板位置 + 一张参考图**，并把安装失败的中文原因说清楚。

## 实测状态（2026-12-12）

| 状态 | 数量 | 说明 |
| --- | --- | --- |
| 官方整片模板（现成工程模板） | 9/9 | `add` + 规范挂载后 check 通过、渲染出片 |
| MIT 源码直用（现成工程模板，三步修复后） | 5 | app-promo / product-launch-event / saas-feature-demo / social-ad / tech-product-launch |
| MIT 提示词模板（带演示页，照提示词重建） | 15 | 其中 3 条已重建验证并出片（动效字 / 竖屏广告 / KPI 仪表盘） |
| MIT 提示词模板（仅提示词） | 8 | 无源码，只有 prompt.md |
| MMB 知识口播（自有工程） | 1 | 真人与图形交替、3:4、固定章节与安全区；`check` 0 错误、抽帧通过 |
| 随包缩略图 | 37/37 | 15 张实测成片帧/官方海报，22 张按提示词色板生成的矢量预览卡（`library/thumbs/`，共约 200 KB） |
| 带配乐出片 | 通过 | `<audio>` 挂合成根，8 秒竖屏实测，MP4 带 AAC 48kHz 立体声轨 |

复跑用 `scripts/test_templates.py`。

## 交付前检查（动画铁律）

门面 `mmb-donghua` 的「交付前检查」这一节对本版本同样适用；本版本的机械落实在：

- **内部内容绝不入画**：渲染前或出片前扫工程里的 HTML 文本节点，出现版本号、提示词原句、`SOURCE` / `SAFE ZONE` / `YOUR BRIEF`、「竖屏精编版」都算「必须改」：

  ```bash
  python3 <本skill目录>/scripts/preflight_hyperframes.py --scan <项目目录>
  ```

  它同时报空白 body 与空 `<section>`——第一帧就是空画面的工程在这里拦下。
- **文字合理性**：把成片里所有画面字与字幕逐条照大脑账号档案的**专名表**核对，防同音错字（如「大脑」写成「大佬」）、错别字、单字孤行、溢出与重叠；专名表没有的读给会员确认。
- **每一帧都要有内容**：出片后查空白帧与空白首帧（要 FFmpeg）：

  ```bash
  python3 <本skill目录>/scripts/preflight_hyperframes.py --check-video <成片.mp4>
  ```

  首帧必须有主体；长时间空场、首帧空白都算没过。渐变背景这类机械查不出的空场，交付前必须看 `snapshot --review` 抽出来的帧。
- **音效只跟动作节点**：音效对具体动作节点，不整段铺底噪声；底乐压在人声下面。
- **看真片，不看占位图**：渲染后抽帧要覆盖开头、转场和结尾；凡是声明为画中画、录屏或动效的图层，都要确认它真的在播放或运动。静态截图和 poster 只能证明有画面，不能证明“不是假视频”。
- 机械检查过了还要亲眼看：首帧有主体、没有空场、字不溢出/重叠/单字孤行、字幕与画面字没有同音错字。任何一条不对就改项目再 check + render，不带病交付。

## 收尾与边界

- **工作日志**：渲染出片或完成降级交付后，运行 `python3 <本skill目录>/scripts/preflight_hyperframes.py --log "<一句话记下模板、画幅、时长与结果>"` 写入 `~/.mmb/brain/log/YYYY-MM.md`；会员说「以后都这样」才把偏好升级进画像/账号档案。
- **交付物进工作台**：选单页已经由 `build_picker_hyperframes.py` 写进 `~/.mmb/deliverables/mmb-donghua-hyperframes/`（类型「选单页」）；成片与项目路径在回复中交代清楚。
- **成片出来后顺口问一句**：要不要顺手做封面（统一用 `/mmb-fengmian`）或者写发布文案（`/mmb-fabuwenan`）？会员说要，再散文调用对应的 skill——它们是独立的 skill，别在这个 skill 里自己动手做，也别不吭声就闷头去做。
- 改版直接改项目文件再 check + snapshot，不重跑整条流程。
- 讲什么内容由会员定，本 skill 负责方向与做工。
- `check` 没过不说「做好了」。

## 记录与整理（随时留下候选）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」）时，把原话和对话位置放进长脑子候选。不要直接生成旧式「一条消息一页」的正式洞察，也不要只凭「以后 / 每次 / 不要」等词把它升级为长期规则：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 脚本只写候选库并返回候选编号；正式整理由 Agent 在 `mmb-zhangnaozi` Skill 里按含义归并、拆分、标任务或忽略。用户明确确认的长期原则在整理时按「用户确认」处理；需要写回本体的稳定认识由 Agent 保存。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只更新候选库，不直接写洞察；仍由 Agent 在当前对话里整理。
