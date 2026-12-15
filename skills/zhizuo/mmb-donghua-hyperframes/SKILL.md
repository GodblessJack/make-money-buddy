---
name: mmb-donghua-hyperframes
description: 动画·HyperFrames 版——用 HyperFrames 把会员的内容做成动画视频：竖屏短片、宣传片、片头、动态文字、图表动画、字幕动画。三个动画版本之一，完全独立：自带 37 条模板库（14 条现成工程模板：官方 9 条 + 源码直用 5 条；23 条提示词模板：带演示页 15 条 + 仅提示词 8 条）、自己的选单页、提示词骨架、施工与质检。由门面 mmb-donghua 转交，或会员点名「用 HyperFrames 那个」时直接运行。
---

# 动画·HyperFrames 版（mmb-donghua-hyperframes）

三个 **动画版本** 之一，和苍述版、OpenFilm 版平级且互不相关。输入是一份**需求简报**（会员原话、要讲的内容、素材在哪、画幅与时长），输出是成片 MP4；装不上 HyperFrames 时降级交付「方向 + 提示词 + 模板」。

本 skill 不负责判断「该不该用 HyperFrames」——那是门面 `mmb-donghua` 的事。被转交到这儿，就按这儿的方法做。

## 第一步：环境自检与读大脑

先运行本版本的自检启动脚本（Windows 上把 `python3` 换成 `py`）：

```bash
python3 <本skill目录>/scripts/preflight_hyperframes.py
```

它一次做三件事：顺手检查 MMB 更新提醒；检查本机 Node.js（≥18）、FFmpeg/ffprobe、HyperFrames CLI、中文字体和随包 37 条模板库，全中文给出当前模式（完整渲染 / 降级交付）与修复建议；读出大脑里的账号档案、画像、最近逐字稿与近期工作日志。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

再结合下面四样补齐上下文，补不了再问（一次只问一个）：

1. **简报本身**：会员原话、内容、画幅、时长、有没有点名模板。
2. **大脑**：上面脚本读出的账号档案（品牌名、口吻、专名表、禁用词）、最近做过什么。
3. **当前项目**：工作区里已有的逐字稿、素材目录、以前做过的片子。
4. **这次带来的素材**：截图、录屏、真人视频——**素材只是素材**，真人实拍、会议录屏都是可选的一层，用不用、怎么用由本 skill 按片子需要决定。

猜出来的上下文写成 JSON：`request`、`content`、`brand`、`prefill`（产品名/卖点/官网/主色）、`aspect`、`duration`。猜错会员在选单页上改。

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

`--candidates` 也支持直接写逗号分隔的模板 id。需要额外输出单文件副本可加 `--out <路径>`。写完告诉会员打开工作台（`python3 install.py workbench`）在左侧「选单页」里查看，也可以直接用浏览器打开脚本打印的 `index.html`。页面自带分类、推荐位、缩略图、变量表单（预填）和「复制指令」（含剪贴板受限时的全选兜底框）。页面不持有状态。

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

本 skill 的索引（`library/index.jsonl`）由 `scripts/build_index.py` 从两个来源生成：MIT 仓库 awesome-hyperframes-prompt（28 条）与 HyperFrames 官方注册表的整片模板（9 条），共 **37 条模板 = 14 条现成工程模板（官方 9 条 + 源码直用 5 条）+ 23 条提示词模板（带演示页 15 条 + 仅提示词 8 条）**。Scenes 这类在线库不在这个索引里：会员想用，让他用自己的账号接官方 MCP（`claude mcp add --transport http scenes https://scenes.design/mcp`），取到的描述照「只有描述」那条路重建。

## 装不上 HyperFrames（降级）

缺 Node/FFmpeg 或安装失败时照样交付：**选定的方向 + 写好的完整提示词 + 模板位置 + 一张参考图**，并把安装失败的中文原因说清楚。

## 实测状态（2026-12-12）

| 状态 | 数量 | 说明 |
| --- | --- | --- |
| 官方整片模板（现成工程模板） | 9/9 | `add` + 规范挂载后 check 通过、渲染出片 |
| MIT 源码直用（现成工程模板，三步修复后） | 5 | app-promo / product-launch-event / saas-feature-demo / social-ad / tech-product-launch |
| MIT 提示词模板（带演示页，照提示词重建） | 15 | 其中 3 条已重建验证并出片（动效字 / 竖屏广告 / KPI 仪表盘） |
| MIT 提示词模板（仅提示词） | 8 | 无源码，只有 prompt.md |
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
- 机械检查过了还要亲眼看：首帧有主体、没有空场、字不溢出/重叠/单字孤行、字幕与画面字没有同音错字。任何一条不对就改项目再 check + render，不带病交付。

## 收尾与边界

- **工作日志**：渲染出片或完成降级交付后，运行 `python3 <本skill目录>/scripts/preflight_hyperframes.py --log "<一句话记下模板、画幅、时长与结果>"` 写入 `~/.mmb/brain/log/YYYY-MM.md`；会员说「以后都这样」才把偏好升级进画像/账号档案。
- **交付物进工作台**：选单页已经由 `build_picker_hyperframes.py` 写进 `~/.mmb/deliverables/mmb-donghua-hyperframes/`（类型「选单页」）；成片与项目路径在回复中交代清楚。
- **成片出来后顺口问一句**：要不要顺手做封面（抖音 `/mmb-fengmian-douyin`、小红书 `/mmb-fengmian-xiaohongshu`、视频号 `/mmb-fengmian-shipinhao`）或者写发布文案（`/mmb-fabuwenan`）？会员说要，再散文调用对应的 skill——它们是独立的 skill，别在这个 skill 里自己动手做，也别不吭声就闷头去做。
- 改版直接改项目文件再 check + snapshot，不重跑整条流程。
- 讲什么内容由会员定，本 skill 负责方向与做工。
- `check` 没过不说「做好了」。

## 我的洞察（随时记一条）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」），当场记一条，不问要不要记：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 会员说「以后 / 永远 / 都这样 / 每次」是长期规则：加 `--长期`（脚本也会自动识别这些词）；知道该改本体哪一栏就带 `--写回 <域.栏目>`（如 `pinwei.语气`、`shengyi.卖什么`、`zhanghao.定位`、`user.偏好`），没带也会按内容落到对应本体页。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只读这台电脑上 Claude Code 与 Codex 的会话记录、只看会员自己说的话，内容只留在这台电脑。
