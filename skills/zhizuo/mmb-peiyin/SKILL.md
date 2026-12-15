---
name: mmb-peiyin
description: 配音——用火山方舟 SeedAudio 1.5 克隆会员本人的声音，把一版稿子读成配音 WAV，并放进工作台。会员说「生成配音」「克隆我的声音」「用我的声音念这段」「声音克隆」时用。先要 ARK API key 与一段 10 秒以上的原声；长稿先拆成带情绪、重音、停顿、换气标注的分段稿，会员确认后才生成。不用于写稿或改稿（那是 mmb-zhuizigao），也不用于剪辑成片（那是 mmb-jianji-koubo）。
---

# 配音

会员要把一版稿子读成配音、而且要用他自己的声音。这个 skill 用交接文档里已经成功过的方法：
火山方舟 SeedAudio 1.5、`doubao-seed-audio-1-5-261128` 模型、克隆会员本人的参考音、分段生成再拼接。
会员不是工程师，跟他全说大白话。

## 先做这一步

运行 `python3 <本 skill 的目录>/scripts/peiyin.py`（Windows 上把 `python3` 换成 `py`；`<本 skill 的目录>` 换成宿主告诉你的这个 skill 所在的目录）。
它检查 key 有没有配、列出本机已有的配音工作目录。什么都不带也安全，不会改会员的东西。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。
- 这台电脑上找不到 ffmpeg：告诉会员先装上 ffmpeg，装完把 AI 软件关了重开。抽参考音和拼接都要用它。

## 第一步：要 key

脚本会先看环境变量 `ARK_API_KEY`，再看会员家目录的 `~/.mmb/peiyin.json`（Windows 是 `C:\Users\<你>\.mmb\peiyin.json`），
里面写一行 `{"ark_api_key": "你的 key"}`。两处都没有时，脚本会打印一段要 key 的话。

把这段话原样告诉会员：去火山方舟控制台 `https://console.volcengine.com/ark` 的「API Key 管理」创建一个，
把 key 发过来。会员给了 key 之后运行：

```bash
python3 <本 skill 的目录>/scripts/peiyin.py --save-key
```

它会从标准输入读 key；也可以直接 `--save-key "会员给的 key"`。存完只回一句「已经存进……」——
**不要把 key 再打印出来、不要写进任何日志或对话总结**。key 只留在这台电脑的这个文件里。

## 第二步：要一段原声或原视频

key 正常后，请会员给一段 **10 秒以上** 的原声（音频）或原视频：本人连续说话、没有背景音乐、口型和情绪正常。
会员给了路径就是同意读取，直接拿来用，不再追问。

脚本会从里面取中段 15 秒（可用 `--ref-start` / `--ref-dur` 手动指 3–40 秒之间的任意一段），
用 ffmpeg 抽音轨、做高/低通 + 轻度 EQ + 响度统一，存成 `reference.wav`。

## 第三步：出分段稿，先给会员确认

运行：

```bash
python3 <本 skill 的目录>/scripts/peiyin.py --plan 稿子.txt --ref 会员给的原声或原视频 --title 标题
```

- 整稿预计超过 60 秒时，脚本按句边界拆成 30–60 秒的段；不到 60 秒就保持一段。
- 每段都带 **情绪、重音、停顿、换气、本段时长**。脚本给的是机械默认标注；**agent 要按内容把每段改准**
  （哪里该重、哪里该停、长句在哪换气），改完再整段摆给会员看。
- 摆给会员时用脚本打印的格式，一段一段说清楚，请他指出不对的地方；他改了就先改分段稿，再重新跑 `--plan`。

**会员明确点头之前，不许生成。** 会员确认后运行：

```bash
python3 <本 skill 的目录>/scripts/peiyin.py --confirm ~/.mmb/work/peiyin/标题
```

## 第四步：生成

```bash
python3 <本 skill 的目录>/scripts/peiyin.py --generate ~/.mmb/work/peiyin/标题
```

脚本做这些事，别自己另写一套：

1. 每段用**四段式 prompt**（`[整体要求]` / `[Speakers]` / `[Timeline]` / `[输出要求]`），
   开头固定拼上语速指令 `用该音色朗读,语速稍快、保持情绪饱满:`；
2. 把参考音以 base64 内嵌进请求，`POST https://ark.cn-beijing.volces.com/api/v3/contents/generations`，
   模型 `doubao-seed-audio-1-5-261128`，同步拿回音频；
3. 每段存进 `~/.mmb/work/peiyin/<标题>/segments/`，`blocks.json` 记录每段状态；
   重跑只补缺的段，单段重做用 `--only B03`（或 `--only B03,B05`）；
4. 有 faster-whisper 时逐段重转写核对，原稿有、声音里整句没有的，会提示用 `--only` 重做；
5. 全部段好了就拼接，统一响度到 **−16 ~ −14 LUFS、真峰值 ≤ −1 dBTP**，输出 `配音-<标题>.wav`；
6. 整轨放进工作台（交付物类型「配音」，带音频和分段稿页面），并在大脑工作日志留一条。

生成完告诉会员：在 MMB 的目录里运行 `python3 install.py workbench`，在工作台左边点「配音」。

## 固定不变的成功调用法

这些值来自交接文档的实测，**不要改、不要换成别的方法**：

- 接口：`POST https://ark.cn-beijing.volces.com/api/v3/contents/generations`，只要 Python 标准库 `urllib`，不引第三方 SDK。
- 模型：`doubao-seed-audio-1-5-261128`。
- 语速指令：`用该音色朗读,语速稍快、保持情绪饱满:`。不加只有 3.9 字/秒，人物画面会被放慢两成像慢动作；
  加这条约 4.5 字/秒。不要再叠 `atempo` 后处理。
- 长稿不要一次生成：8 分钟稿一次生成会像新闻联播；拆成 30–60 秒的段，逐段写情绪、重音、停顿、换气。
- 输出：48kHz 双声道，人声始终最清楚，整体 −16 ~ −14 LUFS，真峰值 ≤ −1 dBTP。
- 接口偶发 400（同文本重试即过）与 429（批量限流）：脚本自带退避重试；还不行就用 `--only` 单段重做。
- TTS 输出峰值可能顶到 0dB，拼接时必须再过一遍 `loudnorm`；不要直接把各段硬拼出去。

完整的请求形状、prompt 模板与踩过的坑见 [references/seedaudio-prompt.md](references/seedaudio-prompt.md)。

## 会员问起时怎么说

- 「用的什么声音？」——用你提供的那段原声克隆的你自己，不是陌生人声线。
- 「为什么拆这么多段？」——长稿一次生成会像新闻播报，拆段并逐段写情绪才像真人在讲。
- 「能再快一点吗？」——先按现在的语速听；要更快就改稿或缩短句子，不改写死的语速指令。
- 「这段读错了 / 漏了一句」——用 `--only 段号` 重做那一段，不用整条重来。

## 检查

```bash
python3 <本 skill 的目录>/scripts/peiyin.py --status      # 看 key 与工作目录
python3 -m pytest tests/test_peiyin.py                      # 维护者：离线测试
```

## 我的洞察（随时记一条）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」），当场记一条，不问要不要记：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 会员说「以后 / 永远 / 都这样 / 每次」是长期规则：加 `--长期`（脚本也会自动识别这些词）；知道该改本体哪一栏就带 `--写回 <域.栏目>`（如 `pinwei.语气`、`shengyi.卖什么`、`zhanghao.定位`、`user.偏好`），没带也会按内容落到对应本体页。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只读这台电脑上 Claude Code 与 Codex 的会话记录、只看会员自己说的话，内容只留在这台电脑。
