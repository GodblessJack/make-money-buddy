---
name: mmb-donghua-openfilm
description: 动画·OpenFilm 版——把逐字稿与配音做成一整条带配音、字幕的口播动效长片：先校验分镜稿 board.json（版式、时长、配音覆盖、字幕不越界），再生成自包含场景页并用 OpenFilm 看帧渲染，最后量响度、查黑场与跳变帧，出片连质检报告一起交付。三个动画版本之一，完全独立；由门面 mmb-donghua 转交，或会员点名「OpenFilm」「配音字幕长片」「分镜配音」时直接运行。
---

# 动画·OpenFilm 版（mmb-donghua-openfilm）

三个 **动画版本** 之一，和苍述版、HyperFrames 版平级且完全独立（不共享模板、不共享脚本、执行过程互不混用）。核心场景：**整条口播动效长片**——一份分镜稿配一条配音，场景页逐帧演，字幕走字幕轨，最终由 OpenFilm 渲染成 MP4。

本 skill 不负责判断「该不该用 OpenFilm 版」——那是门面 `mmb-donghua` 的事。会员点名或被门面转交过来，就按这里的流水线做。

## 文件地图

- `references/board-schema.md`：分镜稿 `board.json` 的字段规范与完整样例
- `references/film-contract.md`：OpenFilm 的片段表与页面契约（本件生成什么、检查器守什么、踩过的坑）
- `references/styles-and-layouts.md`：5 套风格、8 种版式、图标表与字幕列宽规则
- `scripts/preflight_openfilm.py`：启动查更新、环境自检（Node / FFmpeg / OpenFilm / 中文字体）、读大脑、写工作日志
- `scripts/build_picker_openfilm.py`：生成本版本自己的工作台「选单页」交付物（5 套风格 + 8 种版式预览）
- `scripts/board_check.py`：分镜稿硬规则校验 + 抽出全部画面文字供专名与禁用词核对；扫画面文字里的内部字样（版本号、提示词原句、SOURCE / SAFE ZONE / YOUR BRIEF、「竖屏精编版」）
- `scripts/build_film.py`：把 `board.json` 组装成 OpenFilm 工程（film.html、场景页、字幕轨、素材）
- `scripts/film_check.py`：渲染前检查（结构、时间、同轨重叠、页面纯净性、字幕轨，外加页面脚本真跑的冒烟）；扫渲染页面文本节点里的内部字样与空白 body / 空 section
- `scripts/final_check.py`：成片终检（规格、响度、峰值、近黑帧、空白帧与空白首帧、逐帧巡检结论行）与 `qa/report.txt`
- `scripts/selftest.py`：一键自测（示例分镜稿 → 工程 → 看帧 → 渲染 → 终检），验证整条链路能真出片

## 第一步：环境自检与读大脑

先运行本版本的自检启动脚本（Windows 上把 `python3` 换成 `py`）：

```bash
python3 <本skill目录>/scripts/preflight_openfilm.py
```

它会顺手查一次 MMB 更新，检查本机的 Node.js、FFmpeg/ffprobe、OpenFilm（看得到、不联网）与中文字体，并读出大脑里的账号档案（品牌名、口吻、专名表、禁用词）、最近逐字稿与近期日志。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

任何一项为「缺」：先照它给的修法处理（OpenFilm 没装就用 `npx -y openfilm@latest` 在终端里装一次，需要联网；装好后回到本流程）。**不要用别的方式强行渲染。**

## 第二步：OpenFilm 版选单页（挑风格，写入工作台）

先生成 OpenFilm 版自己的选单页让会员挑风格（5 套：纸白知识卡 `paper`、墨色沉稳 `ink`、夜幕荧光 `night`、暖阳手账 `sunrise`、发布会极简 `studio`）：

```bash
python3 <本skill目录>/scripts/build_picker_openfilm.py \
  --context <工作区>/.mmb/openfilm/context.json
```

上下文 JSON 可写：`request`（会员原话）、`brand`、`voice`（配音路径）、`pip`（真人素材）、`bgm`、`frame`、`note`、`recommended`。它写入工作台交付物 `~/.mmb/deliverables/mmb-donghua-openfilm/<编号>-v<版本>/`（类型「选单页」，完全自包含）。

会员选完粘回指令：

```
[MMB-动画·长片]
风格: paper
风格名: 纸白知识卡
画幅: 1080x1920
配音: /path/to/voice.wav
真人素材: /path/to/koubo.mp4
垫乐: /path/to/bgm.mp3
补充要求: ...
[MMB-动画·长片结束]
```

## 第三步：写分镜稿 `board.json` 并过机械校验

读 `references/board-schema.md`、`references/styles-and-layouts.md`，把整条片子写成 `<工程>/board.json`。

核心要求：
1. **一场一页、首尾相接**：`scenes` 从 0 秒连续铺到片尾，不留缝（留缝就是黑一帧），单场不超过 36 秒、不超过约 40 字画面字。
2. **配音铺满全片**：`voice` 的出点盖到片尾；字幕每一行都要落在配音之内，单行不超过 20 个汉字（40 列，ASCII 算 1 列）。
3. **字幕不画进页面**：只写 `captions`，由生成器做成字幕轨；页面里不出现任何字幕元素。
4. **数字与结论来自台词或会员资料**：不编数字；个人估计标「个人判断」。
5. **拍与拍之间留出看得清的时间**：同一场两拍至少隔 0.6 秒。

写完**必须**先跑机械校验与画面文字抽出：

```bash
python3 <本skill目录>/scripts/board_check.py <工程>/board.json --extract-text
```

- 「必须改」全部清零才能组装；
- 对照大脑账号档案里的**专名表**与**禁用词**核对抽出的全部画面字与字幕。

## 第四步：组装工程并过渲染前检查

```bash
python3 <本skill目录>/scripts/build_film.py <工程>/board.json --out <工程>
```

产物：`film.html`（片段表）、`pages/sN.html`（一个场景一页，画面是 t 的纯函数）、`captions/captions.vtt`（字幕轨，按影片的秒）、`assets/`（配音、真人素材、垫乐、音效全部复制进工程，工程自包含）。组装完会自动跑一遍 `film_check.py`，再手动确认：

```bash
python3 <本skill目录>/scripts/film_check.py <工程>
```

它守的规矩见 `references/film-contract.md`：场景轨首尾相接、同轨不重叠、页面没有 `transition`/`@keyframes`、页面脚本引用数据里真实存在的键（要有 Node.js 才会跑页面冒烟）、字幕轨不越界。红了就改 `board.json` 重新组装，不要手改生成物。

## 第五步：看帧、渲染、终检

在**工程目录里**运行（OpenFilm 把「含有 film.html 的文件夹」当作工程）：

```bash
npx -y openfilm@latest film look 0.5 3 8      # 抽几个时间点先看画面
npx -y openfilm@latest film look --full       # 逐帧巡检：白闪 / 跳变帧 / 静止画面 / 黑帧
npx -y openfilm@latest film render --workers 2 --loudness=-14
```

- 渲染产物是 `<工程>/<工程文件夹名>.mp4`；响度按 −14 LUFS 交出。
- 第一次运行若弹「在 Studio 里打开」，按提示确认；如果本机正有别的任务在用 Studio，先 `touch <工程>/.openfilm/opened` 让命令跳过打开（不干扰别人）。
- 巡检日志只认结论行，不认退出码——把 `film look --full` 的日志交给：

```bash
python3 <本skill目录>/scripts/final_check.py \
  --project <工程> --fps 30 --look-full
```

它核对规格（宽×高、帧率、时长）、响度（−15.5 ~ −12.5 LUFS）、峰值（≤ −1 dBFS）、近黑帧数量，并把 `qa/report.txt` 与一张分镜拼图写进工程。任何一项红：读报告里的话改工程，改完重新渲染，不要带病交付。

## 交付前检查（动画铁律）

门面 `mmb-donghua` 的「交付前检查」这一节对本版本同样适用；本版本的机械落实在：

- **内部内容绝不入画**：`board_check.py` 扫分镜稿抽出的全部画面文字（片名、品牌、场景标题、每一拍、字幕），`film_check.py` 扫每个渲染页面的文本节点——出现版本号、提示词原句、`SOURCE` / `SAFE ZONE` / `YOUR BRIEF`、「竖屏精编版」都会报「必须改」。扫到就改 `board.json` 重新组装。
- **文字合理性**：先用 `board_check.py --extract-text` 把全片画面字与字幕抽出来，逐条照大脑账号档案的**专名表**核对，防同音错字（如「大脑」写成「大佬」）、错别字、单字孤行、溢出与重叠；专名表没有的读给会员确认。
- **每一帧都要有内容**：`film_check.py` 拦空白 body / 空 section；`final_check.py` 量空白帧、首帧空白与长时间空场。渐变背景这类机械查不出的空场，交付前必须看 `qa/storyboard.jpg` 与抽帧。
- **音效只跟动作节点**：`board.json` 的 `sfx` 只挂在转场、数字落定、卡片弹出这些动作上，不整段铺底噪声；底乐压在人声下面。
- 机械检查过了还要亲眼看：首帧有主体、没有空场、字不溢出/重叠/单字孤行、字幕与画面字没有同音错字。任何一条不对就改来源重出，不带病交付。

## 第六步：交付并回写大脑

- 成片、`qa/report.txt`、分镜拼图放在工程目录里交付；写一句说明：片长、画幅、风格、字幕行数、响度实测值。
- 成片出来后顺口问一句：要不要顺手做封面（抖音 `/mmb-fengmian-douyin`、小红书 `/mmb-fengmian-xiaohongshu`、视频号 `/mmb-fengmian-shipinhao`）或者写发布文案（`/mmb-fabuwenan`）？会员说要，再散文调用对应的 skill——它们是独立的 skill，别在这个 skill 里自己动手做，也别不吭声就闷头去做。
- 回写一条工作日志（会把「动画·OpenFilm 版」标在前头）：

```bash
python3 <本skill目录>/scripts/preflight_openfilm.py --log "给<会员>渲染了口播动效长片 <秒数>s，风格 <风格名>"
```

## 不做什么

- 不合成配音、不配音改稿：配音素材由会员提供（可用剪口播、配音工具产出）；本版本只做分镜、画面、字幕轨与渲染。
- 不把字幕画进页面，不用 `transition` / `@keyframes` 驱动页面（只能由宿主调 `frame(t)`）。
- 不手改生成物；改 `board.json` 后重新组装。
- 不调用苍述版或 HyperFrames 版的任何模板与脚本；三个版本互不借文件。

## 我的洞察（随时记一条）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」），当场记一条，不问要不要记：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 会员说「以后 / 永远 / 都这样 / 每次」是长期规则：加 `--长期`（脚本也会自动识别这些词）；知道该改本体哪一栏就带 `--写回 <域.栏目>`（如 `pinwei.语气`、`shengyi.卖什么`、`zhanghao.定位`、`user.偏好`），没带也会按内容落到对应本体页。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只读这台电脑上 Claude Code 与 Codex 的会话记录、只看会员自己说的话，内容只留在这台电脑。
