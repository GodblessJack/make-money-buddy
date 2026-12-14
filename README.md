# Make Money Buddy

Make Money Buddy（MMB）是给会员（自媒体博主）用的 skill 集合，以单个包的形式分发：从选题、拆解、逐字稿、制作、剪辑到复盘，每个环节是一个 skill，由你正在用的宿主（Claude Code、Codex、WorkBuddy、DeepSeek Harness）来运行。

**现状**：包的结构、安装命令与校验已经就位；skill 本身还在逐个制作，目前已发布 20 个——[采访](skills/rukou/mmb-caifang/SKILL.md)、[问问](skills/rukou/mmb-wenwen/SKILL.md)、[诊断](skills/rukou/mmb-zhenduan/SKILL.md)、[选题](skills/xuanti/mmb-xuanti/SKILL.md)、[逐字稿](skills/xiegao/mmb-zhuizigao/SKILL.md)、[下载](skills/chaijie/mmb-xiazai/SKILL.md)、[拆解](skills/chaijie/mmb-chaijie/SKILL.md)、[报告](skills/fupan/mmb-baogao/SKILL.md)、[复盘](skills/fupan/mmb-fupan/SKILL.md)、[剪口播](skills/jianji/mmb-jianji-koubo/SKILL.md)、三个[封面](skills/jianji/mmb-fengmian-douyin/SKILL.md)（抖音、小红书、视频号各一个）、[发布文案](skills/jianji/mmb-fabuwenan/SKILL.md)、[提词器](skills/zhizuo/mmb-ticiqi/SKILL.md)、[提示词](skills/zhizuo/mmb-tishici/SKILL.md)、[动画](skills/zhizuo/mmb-donghua/SKILL.md)、[动画·HyperFrames 版](skills/zhizuo/mmb-donghua-hyperframes/SKILL.md)、[动画·苍述版](skills/zhizuo/mmb-donghua-cangshu/SKILL.md)和[动画·OpenFilm 版](skills/zhizuo/mmb-donghua-openfilm/SKILL.md)。

## 安装

需要 Python 3.10 或更高版本、git，以及至少一个宿主。

```bash
git clone https://github.com/GodblessJack/make-money-buddy.git
cd make-money-buddy
python3 install.py
```

Windows 上把 `python3` 换成 `py`（`py install.py`）。仓库是公开的，直接 clone 就行。

也可以把下面这段话原样发给你正在用的 AI，让它替你装：

```
请帮我安装 Make Money Buddy：
1. 把 https://github.com/GodblessJack/make-money-buddy 克隆到我电脑上的 ~/make-money-buddy 目录；
2. 进入这个目录，运行 python3 install.py（Windows 上是 py install.py）；
3. 装完运行 python3 install.py check，用中文告诉我结果。电脑上缺 Python 或 git 时，先告诉我怎么装。
4. 都正常以后，运行 /mmb-caifang 开始初始化，一次只问我一个问题。
```

安装命令做的事：

- 把已发布 skill 以**链接**的方式放进各宿主的 skills 目录——不是拷贝，所以仓库更新后内容自动是新的。
- 开启自动同步：以后在仓库目录里 `git pull`，新增或下架的 skill 会自动同步，不用再运行安装命令。
- 在 Claude Code 和 Codex 里装上**监工**：你的话像是卡在 MMB 上、或者觉得给的结果不对时，它提醒 AI 当场查清原因；每天新开对话时最多问一次 GitHub 有没有新版本。它只看字眼，不保存你说的话。WorkBuddy 和 DeepSeek Harness 里没有监工（这两个宿主没有官方文档承认的钩子机制），用得不顺时直接说「诊断一下」。
- 不删你的东西：宿主目录里如果已有同名的真实目录，会原样挪到家目录下的 `~/.mmb-backup/<时间>/`，不会被覆盖。安装命令只动以 `mmb-` 开头的链接。
- 可选的大脑检索：另外运行 `python3 install.py gbrain`，会让外部开源工具 gbrain 索引你家目录下的大脑（`~/.mmb/brain/`），检索更快、还能看页面之间的引用图。不装、没网、装不上都照常使用纯文件模式。

安装命令只用 Python 标准库，不需要先装任何别的东西；出问题时提示全部是中文，会写明是哪一步、该怎么修。

**可选依赖**（用到才装，不装也有降级路径）：

- 剪口播的剪点光流融合：`python3 -m pip install opencv-python-headless`；没装就按硬切出片。
- 复盘的后台数据读取：`python3 -m pip install playwright`，再 `python3 -m playwright install chromium`；没装就走手工导出（截图/CSV）。

## 日常使用

| 想做什么 | 怎么做 |
| --- | --- |
| 升级 | `python3 install.py update`：先看 GitHub 上有没有新版本，有才拉下来并重新链接；只查不升用 `python3 install.py update --check`。在仓库目录里 `git pull` 也行 |
| 打开工作台：稿子与报告都在里面看 | `python3 install.py workbench`：在这台电脑上起一个只给自己看的本地服务，并把浏览器打开；关掉它回到那个窗口按 Ctrl+C |
| 让大脑能检索（可选） | `python3 install.py gbrain`：按 MMB 钉住的版本安装并登记同步；只看状态加 `--check`。不装或装不上都照样用纯文件模式，所有功能不受影响 |
| 不知道下一步该干什么 | 在 AI 软件里说「我接下来该干什么」，问问会看你之前做过什么、指出下一步 |
| 下一条拍什么 | 在 AI 软件里说「帮我出几条选题」：结合你的账号定位、拆过的对标和做过的内容，给出几条候选（标题、角度、理由、参考对标）；存进工作台的「选题页」，能按状态筛、按标题搜、点一行打开关联的拆解报告 |
| 写一条口播的稿子 | 在 AI 软件里说「帮我写逐字稿」，给它一个选题：写好的稿子存在你的电脑上，工作台里能看、能在页面上直接改、能一键复制 |
| 把一条对标视频下载回电脑 | 在 AI 软件里说「把这条视频下载下来」，粘贴分享链接：认出平台与作品后直接拿到本机并整理成统一元数据交给拆解 |
| 拆一条对标视频：转写、关键帧、结构与钩子 | 在 AI 软件里说「拆解这条视频」：先经下载拿到本地视频，再转写、抽关键帧、做结构与开头 3 秒钩子分析；结论进大脑的对标档案，报告在工作台的「报告」里 |
| 复盘一条自己发过的视频 | 在 AI 软件里说「复盘这条视频」，把平台后台的截图或导出的 CSV 交给它，或者直接从已登录的浏览器读取抖音/小红书/视频号后台数据（抖音也可选用官方 CLI）：它做首日/三日对比、人群、高频评论与下一条的调整建议；数据点记进那条视频的记录，报告在工作台的「报告」里 |
| 给剪好的视频配发布文案 | 在 AI 软件里说「写发布文案」：小红书和抖音各一版标题、正文、标签、置顶评论，唯一一条与成片一致的 CTA；存在工作台的「文案页」里，每一块都能一键复制 |
| 用得不顺：查清卡在哪 | 在 AI 软件里说「诊断一下」，或运行 `python3 install.py diagnose` |
| 自检：看每个宿主的链接是否正常 | `python3 install.py check` |
| 重新安装（比如把仓库目录挪了位置之后） | `python3 install.py` |
| 卸载：移除 MMB 建立的链接、自动同步与监工 | `python3 install.py unlink` |
| 某个宿主的 skills 目录不在默认位置 | 加 `--target 宿主=目录`，例如 `python3 install.py --target workbuddy=~/.workbuddy/skills` |

`--target` 里宿主可以写 `claude-code`、`codex`、`deepseek-harness`、`workbuddy`，可以重复写。它写一次就一直有效：你指过的位置记在家目录的 `~/.mmb/targets.json`，以后安装、自检、卸载都认它，卸载时一并清掉；想改回默认位置，再写一次默认目录即可。

装了 gbrain 的话，你家目录下的大脑 `~/.mmb/brain/` 会登记成它的一个索引来源（来源名 `mmb-brain`），登记状态记在 `~/.mmb/gbrain.json`；gbrain 自己的索引库在 `~/.gbrain`。大脑的本体始终是那些 Markdown 文件，删掉索引库也不丢东西。

有新版本时 MMB 会问你要不要升级——你同意，它才运行升级命令。卸载不会动仓库本身，不想要了直接删掉仓库目录即可。忘了怎么写就运行 `python3 install.py -h`。

## 用得不顺时：诊断、反馈与更新提醒

- **诊断**：MMB 装不上、叫不起来、运行报错、结果不合意时，在你的电脑上查清问题出在哪（你的系统、你用的 AI 软件、MMB，还是问法），先帮你解决。
- **反馈给团队**：诊断做完，AI 先把结论念给你听，告诉你这份诊断会发给 MMB 团队，然后直接发；你当场明确说不要发，就不发。发出去的只有结论——问题、原因、建议，和你提问的原话里相关的几句；对话原文不离开你的电脑。觉得好用时，也可以让 AI 记一条「做得不错」。
- **更新提醒**：有新版本时，AI 会问一句「要不要现在升级」。装了监工的 AI 软件里，新开对话时每天最多问一次；没装监工的（WorkBuddy、DeepSeek Harness）在你用诊断、采访、问问、逐字稿时顺手问一次。
- **监工**（只有 Claude Code 和 Codex 有）：你说的话像是卡住了、或者觉得结果不对，它提醒 AI 当场调用诊断；在 Claude Code 和 Codex 里，一轮对话结束时 AI 像是没把事做成，它会让 AI 先诊断、把问题解决了再收尾——同一轮只拦一次。它只看字眼，会误判；用得不顺时随时可以自己叫诊断。

## 装到了哪里

| 宿主 | skills 目录 | 目录位置 |
| --- | --- | --- |
| Claude Code | `~/.claude/skills` | 官方文档确认，支持链接 |
| Codex | `~/.agents/skills` | 官方文档与本机实测确认，支持链接 |
| DeepSeek Harness | `~/.agents/skills` | 官方文档与源码确认，支持链接 |
| WorkBuddy | `~/.workbuddy/skills` | 官方 FAQ 给出了这个路径；官方文档没写是否跟随链接，也没在真机上验证过 |

如果你在 WorkBuddy 里看不到 MMB 的 skill，先找出它实际读取的 skills 目录，再用 `--target workbuddy=<目录>` 重新安装，并把这个情况反馈给我们。

## 系统 × AI 软件的支持状态（如实标注）

| 系统 × AI 软件 | 状态 |
| --- | --- |
| Ubuntu × Claude Code | 已实测：安装 → 自检 → 卸载全流程在这台机器上跑通 |
| Ubuntu × Codex | 已实测：安装 → 自检 → 卸载全流程在这台机器上跑通 |
| macOS / Windows × 各宿主 | 跨平台代码适配已完成，三个系统的自动测试（CI）全部通过；真机还没验收，遇到问题说「诊断一下」 |
| WorkBuddy（任意系统） | 支持安装与使用 skill（`~/.workbuddy/skills/`）；没有原生监工钩子，更新提醒靠 skill 启动脚本顺手查；待真机实测 |
| DeepSeek Harness（任意系统） | 支持安装与使用 skill（用户目录 `~/.dsh`）；没有原生监工钩子，更新提醒靠 skill 启动脚本顺手查；待真机实测 |

没验收过的组合不夸大：装上或用着出问题，在 AI 软件里说「诊断一下」，查清卡在哪。

## 已发布的 skill

- [采访](skills/rukou/mmb-caifang/SKILL.md) — 装好以后第一次用：先读你发来的资料、文档、主页或素材目录，再一次一个问题补齐缺口，把画像、本体两页和账号档案建进大脑；之后想法模糊时也找它，一次一个问题帮你问清楚。在 AI 软件里说「运行 /mmb-caifang」就能用。
- [问问](skills/rukou/mmb-wenwen/SKILL.md) — 任何时候问「我接下来该干什么」，它看你之前做过什么（大脑里的画像、账号档案、内容记录和近期日志），指出下一步该用哪个 skill；想法还没定就交回采访。也可以直接问自己数据的事（「我的账号定位是什么」），它读大脑回答。在 AI 软件里说「我接下来该干什么」就能用。
- [诊断](skills/rukou/mmb-zhenduan/SKILL.md) — MMB 用得不顺时（装不上、叫不起来、运行报错、结果不合意），在你的电脑上查清问题出在哪，先帮你解决；查清后把结论念给你听、告诉你会发给 MMB 团队（只发结论，你当场明确说不要发才不发）。在 AI 软件里说「诊断一下」就能用。
- [选题](skills/xuanti/mmb-xuanti/SKILL.md) — 结合你的账号定位、大脑里拆过的对标视频与做过的内容，给出下一条拍什么：3 到 5 条候选，每条有标题、角度、理由、参考对标与状态；存进工作台的「选题页」，能按状态筛、按标题搜、点表头排序，点一行打开关联的拆解报告；勾选后导出指令，粘回对话就能把状态写回去。在 AI 软件里说「帮我出几条选题」就能用。
- [逐字稿](skills/xiegao/mmb-zhuizigao/SKILL.md) — 给它一个选题，按你的定位、口吻和对标写出能照着念的口播稿：结构大纲、预计总时长、违禁词提示、推荐标题和推荐标签都有；想改就说，每一版都留着。在 AI 软件里说「帮我写逐字稿」就能用。
- [下载](skills/chaijie/mmb-xiazai/SKILL.md) — 粘贴一条抖音、小红书或视频号的分享链接，认出平台与作品 ID，把视频拿回本机并整理成统一元数据交给拆解；支持小红书直下及抖音/视频号本机工具与浏览器抓取。在 AI 软件里说「把这条视频下载下来」就能用。
- [拆解](skills/chaijie/mmb-chaijie/SKILL.md) — 把一条对标视频拆开：先经下载拿到本地视频，再转写、按场景切换与均匀采样抽关键帧、拼联系单，做结构分段与开头 3 秒钩子分析；结论写进大脑的对标账号与对标视频，报告在工作台的「报告」里看。在 AI 软件里说「拆解这条视频」就能用。
- [报告](skills/fupan/mmb-baogao/SKILL.md) — 把一份 Markdown 主稿渲染成一页能在工作台里看的报告（指标卡片、图表都有），是给复盘、拆解这些 skill 用的渲染器；你说「把这份文档做成报告页」也能用它。
- [复盘](skills/fupan/mmb-fupan/SKILL.md) — 有两条通道，数据点都只追加进那条视频的记录、阶段推进到「复盘」：一条把你从平台后台导出的截图或表格交给它，得到一页复盘报告——首日/三日对比、人群、高频评论与情绪、下一条的调整建议，每个结论都标了来源；另一条是授权读取：直接通过浏览器提取抖音、小红书、视频号真实卡片数据（抖音也可选用官方 CLI）。报告在工作台的「报告」里看。在 AI 软件里说「复盘这条视频」就能用。
- [剪口播](skills/jianji/mmb-jianji-koubo/SKILL.md) — 把你录好的口播素材剪掉气口、重复和口误，出同比例的净剪成片：画面和比例不动，不加字幕；剪点默认做光流融合（没装 opencv 就硬切）。需要 ffmpeg 和转写模型。在 AI 软件里说「帮我把录好的口播剪干净」就能用。
- [抖音封面](skills/jianji/mmb-fengmian-douyin/SKILL.md) — 给成片做抖音的封面：作品列表里那张 3:4 竖版（1080×1440）加一张 4:3 横版；取成片里眼睛睁开、表情自然的那一帧，盖一层半透明蒙版再排大字。字是程序排的，不会错。在 AI 软件里说「做个抖音封面」就能用。
- [小红书封面](skills/jianji/mmb-fengmian-xiaohongshu/SKILL.md) — 给成片做小红书的封面，有两个版本：抽帧版（9:16 竖版大字报，超大标题、粗黑描边、绿色勾选清单，加一张 4:3 横版，取成片里的一帧，字由程序排）和生图版（按 8 种风格拼生图提示词，交给宿主的生图工具出图）；会员给了字就用会员的，想改字不用重做。在 AI 软件里说「做个小红书封面」就能用。
- [视频号封面](skills/jianji/mmb-fengmian-shipinhao/SKILL.md) — 给成片做视频号的封面：9:16 竖版，默认「人物帧 → 黑色半透明蒙版 → 文字」三层，加一张 4:3 横版；三层结构按账号档案可以关。在 AI 软件里说「做个视频号封面」就能用。
- [发布文案](skills/jianji/mmb-fabuwenan/SKILL.md) — 成片剪好后，给这条视频写小红书与抖音两版发布文案：标题/首句、正文、标签、置顶评论候选，和唯一一条与成片一致的 CTA；照你大脑里的定位与标签纪律写。都存在工作台的「文案页」里，每一块都能一键复制。在 AI 软件里说「写发布文案」就能用。
- [提词器](skills/zhizuo/mmb-ticiqi/SKILL.md) — 把你写好的逐字稿变成工作台里的提词器页：点「开始跟读」、说「开始」，稿子跟着你的语速滚；短时没识别到也不停死。在 AI 软件里说「打开提词器」就能用。
- [提示词](skills/zhizuo/mmb-tishici/SKILL.md) — 不出镜、用 AI 生成口播视频时，给一句话或视频类型就能拿到能直接用的 prompt：先找随包的精选模板全文（口播/访谈/跟拍），没有再查分类索引，都没有就用五段结构现场组装；配合音频驱动模型时删掉台词段，台词交给音频。在 AI 软件里说「写一条口播视频提示词」就能用。
- [动画](skills/zhizuo/mmb-donghua/SKILL.md) — 想做个动画片子时的统一入口：宣传片、片头、动态文字、数据动画，或给已有视频加字幕，说一句就行。它先弄清你要什么，再挑一个合适的做法去做；你点名「用能把我拍进去的那个」或直接说引擎名，它就照你的来。在 AI 软件里说「帮我做个动画」就能用。
- [动画·HyperFrames 版](skills/zhizuo/mmb-donghua-hyperframes/SKILL.md) — 用 HyperFrames 把你的内容做成动画视频：自带 37 条模板（14 条现成工程模板直接套用：官方整片模板与源码直用；23 条提示词模板照着提示词重建——提示词也是模板），先弹一页选单让你照着样子挑，挑完填上要讲的内容，它写成提示词、渲染出 MP4（竖屏短片、宣传片、片头、图表动画、字幕动画）。你拍的视频、录屏都可以当素材嵌进去。电脑上装不了 HyperFrames 时，照样把方向和提示词交给你。在 AI 软件里说「用 HyperFrames 那个版本给我做」就能用。
- [动画·苍述版](skills/zhizuo/mmb-donghua-cangshu/SKILL.md) — 把录好的口播素材（或讲解稿）做成 3:4（1080×1440）知识类真人↔图形穿插成片：自带 10 套苍述画风主题工作台选单页、毛玻璃数据卡、前景大字、品牌字墙、顶部进度条与重点词亮黄字幕，渲完自动出分镜拼图与响度质检报告。跨平台可跑，在 AI 软件里说「用苍述版给我做一条 3:4 片子」就能用。
- [动画·OpenFilm 版](skills/zhizuo/mmb-donghua-openfilm/SKILL.md) — 把逐字稿和配音做成一整条带配音、字幕的口播动效长片：先校验分镜稿（版式、时长、配音覆盖、字幕不越界），再生成自包含场景页、用 OpenFilm 看帧渲染，最后自动量响度、查黑场与跳变帧，出片连质检报告一起交付。需要本机装了 Node、FFmpeg 与 OpenFilm；在 AI 软件里说「用 OpenFilm 做一条分镜配音长片」就能用。

MMB 对你的了解（画像、账号档案）存在你家目录下的 `~/.mmb/brain/`，写好的逐字稿也存在那里；给工作台准备的页面（逐字稿、报告、审查页、封面页、文案页、提词器页、选题页、选单页）存在 `~/.mmb/deliverables/`——运行 `python3 install.py workbench` 打开工作台就能在左边菜单里看到它们。逐字稿、报告、文案页、选题页、选单页也可以直接用浏览器打开（选题页里点开拆解报告要在工作台里）；**提词器页要在工作台里打开**（语音要从本机 127.0.0.1 加载本地资产，麦克风也需要这个安全上下文）。卸载 MMB 不会动这些文件。

其余 skill 做完一个发布一个。v1 规划按职能分在下面八个桶里：

| 桶 | 管什么 | v1 规划 |
| --- | --- | --- |
| 入口 | 把模糊的想法逼清楚，指出下一步；用不顺时查清原因 | 采访、问问、诊断 |
| 选题 | 下一条拍什么 | 选题 |
| 拆解 | 把对标内容拿回来、拆开看 | 拆解、下载 |
| 逐字稿 | 可以照着念的成稿 | 逐字稿 |
| 制作 | 从逐字稿到录制与 AI 生成 | 提词器、提示词 |
| 剪辑 | 剪口播、封面、发布文案 | 剪口播、封面（按内容平台）、发布文案 |
| 复盘 | 看数据，定下一条的调整 | 复盘、报告 |
| 运营 | 内容产线之外，为课程与活动服务 | 海报、问卷、落地页 |
