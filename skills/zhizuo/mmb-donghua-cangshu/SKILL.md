---
name: mmb-donghua-cangshu
description: 动画·苍述版——把录好的中文口播素材（或纯讲解稿）做成 3:4（1080×1440）知识类口播动效成片，走「真人段 ↔ 图形段」交替剪法：真人段叠毛玻璃数据卡、左上信息框、前景大字、结论便签与顶部章节进度条，图形段按 10 套苍述主题（白卡精致/黑板粉笔/深色科普/报纸拼贴/蓝图工程/霓虹赛博/水彩手账/动画片/实拍墙色等）与品牌字墙演一条因果链，配重点词放大亮黄 pop 字幕与分镜拼图质检。三个动画版本之一，完全独立；由门面 mmb-donghua 转交，或会员点名「用苍述那个版本」「做 3:4 真人穿插动效」时直接运行。
---

# 动画·苍述版（mmb-donghua-cangshu）

三个 **动画版本** 之一，和 HyperFrames 版、OpenFilm 版平级且完全独立（不共享模板、不共享脚本、执行过程互不混用）。核心场景：**3:4（1080×1440）知识类口播动效片**——「真人段 ↔ 图形段」交替穿插，讲者说一句，画面对这句做出反应。

本 skill 不负责判断「该不该用苍述版」——那是门面 `mmb-donghua` 的事。会员点名或被门面转交过来，就按这里的 3:4 工艺做。

## 文件地图

- `references/layout-34.md`：3:4（1080×1440）安全区尺寸、横屏改竖版对照、3:4 口播拍摄建议（会员问怎么拍时直接照答）
- `references/style-themes.md`：10 套苍述画风主题色板（白卡精致 `lux` + 9 套主题）、品牌字墙与图形段「一个主角演一条链」规则
- `references/plan-schema.md`：`plan.json` 字段规范与样例
- `scripts/cangshu_preflight.py`：启动查更新、环境自检、读大脑、写工作日志
- `scripts/cangshu_build_picker.py`：生成本版本自己的工作台「选单页」交付物（10 套主题 + 3:4 构图预览）
- `scripts/plan_check.py`：校验 `plan.json` 硬规则 + 抽出全部画面文字供敏感词与专名核对；扫画面文字里的内部字样（版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、「竖屏精编版」）
- `scripts/render_cangshu.py`：跨平台 3:4（1080×1440）动效合成器 + 自动产出分镜拼图与质检报告，并拦下空白帧与空白首帧

## 第一步：环境自检与读大脑

先运行本版本的自检启动脚本（Windows 上把 `python3` 换成 `py`）：

```bash
python3 <本skill目录>/scripts/cangshu_preflight.py
```

它会顺手查一次 MMB 更新，检查本机 Python、FFmpeg/ffprobe、无头浏览器（Chrome/Chromium/Edge，渲染高清叠层与图形卡用）、中文字体，并读出大脑里的账号档案（品牌名、口吻、专名表、禁用词）、最近逐字稿与近期日志。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

再核对输入素材：
- **真人素材**（有就用）：优先用 `/mmb-jianji-koubo` 净剪完的口播成片，也可以直接拿原始视频（本脚本不替剪口播做口误删减；如果素材有大量口误和停顿，先建议走 `/mmb-jianji-koubo` 净剪，会员说直接用就照做）。
- **没有真人素材时**：同样支持纯 3:4 图形知识卡模式（用配音或纯图文节奏出 1080×1440 成片）。
- **品牌字**：从大脑账号档案取（如「品牌名 BRAND」），用作图形段背景品牌字墙；没有就不开字墙。

## 第二步：苍述版选单页（挑画风主题，写入工作台）

除非会员已在系列约定里固定了画风，否则先生成苍述版自己的选单页让会员挑画风（10 套主题：白卡精致 `lux`、实拍背景墙 `wall`、深色科普 `dark`、白卡极简 `white`、黑板粉笔 `chalk`、报纸拼贴 `news`、蓝图工程 `blue`、霓虹赛博 `neon`、水彩手账 `water`、动画片米黄纸 `toon`）：

```bash
python3 <本skill目录>/scripts/cangshu_build_picker.py \
  --context <工作区>/.mmb/cangshu/context.json
```

它写入工作台交付物 `~/.mmb/deliverables/mmb-donghua-cangshu/<编号>-v<版本>/`（类型「选单页」，完全自包含）。告诉会员用 `python3 install.py workbench` 在左侧「选单页」里看，或直接用浏览器打开打印出的 `index.html`。

会员选完粘回指令：

```
[MMB-苍述·选择]
主题: dark
品牌字墙: 开
品牌字: Make Money Buddy
口播素材: /path/to/koubo.mp4
补充要求: ...
[MMB-苍述·结束]
```

## 第三步：排段写 `plan.json` 并过机械校验

读 `references/layout-34.md`、`references/style-themes.md`、`references/plan-schema.md`，把整条片子写成 `<工程>/plan.json`。

核心节奏与视觉硬规则：
1. **3:4 安全区**：`y 30–74` 顶部章节进度条（任何元素不得侵入）；`y 84–300` 左上叠层带（数据卡 / 信息框）；`y 110–1090` 图形段主体区；`y 1100–1250` 字幕带（单行 ≤14 字，重点词用 `[词]` 放大 1.32 倍亮黄 pop 高亮）；`y 1250–1440` 平台遮挡带留空。
2. **真人段 ↔ 图形段交替**：讲机制、举例、给数据、做对比进图形段；表态、结论、转折回真人段。
3. **时长边界**：真人段不短于 2.2 秒（避免晃眼）；单段图形段不超过 16 秒（超长就在转折句插一段真人）。
4. **真人段叠层克制**：只用顶部章节进度条 `chapters`、左上毛玻璃数据卡 `metric`、前景描边大字 `bigText`、左上信息框 `infoBox`、结论便签 `sticker`。**默认不用角落小字胶囊（`tag` / `pill`）**，AI 味重。
5. **图形段演一条链**：一段讲一个主角的因果推进（如 3 步状态节点 / 上下对比卡 / 关键数字证据卡），每卡正文 ≤4 行、正文字号 ≥36px，不堆 PPT 列表。
6. **不编造数字**：所有数字、结论来自台词或会员提供的资料；个人估计标「个人判断」。

写完后**必须**先跑机械校验与画面文字抽出：

```bash
python3 <本skill目录>/scripts/plan_check.py <工程>/plan.json --extract-text
```

- 「必须改」全部清零才能渲染；
- 对照大脑账号档案里的**专名表**和**禁用词**核对抽出的全部画面字与字幕，有错字或违禁风险先改 `plan.json` 再重查。

## 第四步：渲染 3:4 成片与自动质检

运行苍述版 3:4 合成器：

```bash
python3 <本skill目录>/scripts/render_cangshu.py <工程>/plan.json --out <工程>/out/v1
```

可选参数：
- `--face-y 0.38`：非 3:4 素材裁切时的脸部中心纵向比例（默认 `0.38`；原片已是 3:4 时整幅缩放不裁）
- `--bgm <音乐文件> --bgm-start 0 --bgm-rel -12.5`：混入授权背景音乐（默认比人声低 12.5 dB；没有就不加）

合成器一步完成：
1. 按 3:4 安全区渲染每一段的真人叠层或主题图形卡（1080×1440 PNG 透明/实底）；
2. 与裁切后的 3:4 真人视频（带平滑微推拉）逐段合成，保留原口播 48kHz 立体声音轨全程连续不断（音画不分离、不变调）；
3. 输出 `out/v1/cangshu_3x4.mp4`；
4. 自动产出质检成果：`out/v1/qa/storyboard.jpg`（分镜拼图）和 `out/v1/qa/report.txt`（分辨率、帧率、时长、音频响度 LUFS、是否有音频轨、安全区结果）。

**交付前必看 `qa/storyboard.jpg` 和 `qa/report.txt`**：检查有没有字顶进进度条、裁出画框、叠字或黑帧；有问题直接改 `plan.json` 重渲出 `v2`。

## 进阶说明（macOS Remotion 用户）

本 skill 自带的跨平台引擎在 Linux / macOS / Windows 上开箱即用，不依赖 Apple 芯片、无需 Remotion 商业许可。如果会员在 macOS（Apple Silicon）上自带完整 Remotion 工程并明确要求 Vision 抠像或手写 TSX 场景，仍遵循本 skill 的同一套 3:4 安全区、10 套主题和 `plan.json` 规则。

## 装不上依赖时的降级

缺 Chrome/Chromium 时，合成器会自动降级提醒或使用纯计划交付；缺 FFmpeg 时明确给出中文安装命令，并把「选定的主题 + 完整分镜 `plan.json` + 画面文字自查清单」交付给会员。

## 交付前检查（动画铁律）

门面 `mmb-donghua` 的「交付前检查」这一节对本版本同样适用；本版本的机械落实在：

- **内部内容绝不入画**：`plan_check.py` 扫 `plan.json` 抽出的全部画面文字（片名、品牌字、章节、数据卡、大字、信息框、便签、图形段标题与要素、字幕）——出现版本号、提示词原句、`SOURCE` / `SAFE ZONE` / `YOUR BRIEF`、「竖屏精编版」都会报「必须改」。
- **文字合理性**：先跑 `plan_check.py --extract-text`，把全片画面字与字幕逐条照大脑账号档案的**专名表**核对，防同音错字（如「大脑」写成「大佬」）、错别字、单字孤行、溢出与重叠；专名表没有的读给会员确认。
- **每一帧都要有内容**：`render_cangshu.py` 出片后在 `qa/report.txt` 里量空白帧与空白首帧，有空白就把质检结论写成「没过」并返回非零；渐变背景这类机械查不出的空场，交付前必须看 `qa/storyboard.jpg`。
- **音效只跟动作节点**：音效对具体动作节点，不整段铺底噪声；BGM 压在人声下面。
- 机械检查过了还要亲眼看：首帧有主体、没有空场、字不溢出/重叠/单字孤行、字幕与画面字没有同音错字。任何一条不对就改 `plan.json` 重渲，不带病交付。

## 收尾与边界

- **工作日志**：渲染并质检通过后，运行 `python3 <本skill目录>/scripts/cangshu_preflight.py --log "<一句话记下主题、时长、成片路径与质检结论>"` 写进 `~/.mmb/brain/log/YYYY-MM.md`。
- **成片出来后顺口问一句**：要不要顺手做封面（抖音 `/mmb-fengmian-douyin`、小红书 `/mmb-fengmian-xiaohongshu`、视频号 `/mmb-fengmian-shipinhao`）或者写发布文案（`/mmb-fabuwenan`）？会员说要，再散文调用对应的 skill——它们是独立的 skill，别在这个 skill 里自己动手做，也别不吭声就闷头去做。
- **不越界**：不做口播精剪（那是 `/mmb-jianji-koubo`）、不做封面图（那是三个封面 skill）。
- `plan_check.py` 有「必须改」或 `qa/report.txt` 没过，不说「做好了」。
