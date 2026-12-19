---
name: mmb-xiazai
description: 下载——粘贴一条抖音、小红书或视频号的公开分享链接，把视频拿回本机并整理成统一元数据，交给拆解使用。视频号走原版元宝换票链路（首次扫码一次、后续复用会话）；抖音默认优先走原版免登录 SSR 分享页无水印直下（失败自动退回访客 Chrome 抓流与 yt-dlp）；小红书免登录纯 Python 直下；跨 Linux/macOS/Windows。download.json 保持干净整洁，全路失败时用中文大白话引导改用本地文件。会员说「把这条视频下载下来」「这个链接的视频保存到电脑」「把这条视频拿回本机」「下载视频」「保存视频」或「/mmb-xiazai」时用。不用于转写、拆解与结构分析（那是 mmb-chaijie），也不用于剪会员自己的口播素材（那是 mmb-jianji-koubo）。
---

# 下载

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

会员贴来一条抖音、小红书或视频号的分享链接，要拿到本机视频，接着交给拆解。你要做的是：
**认出这是哪个平台的哪条作品，直接下载回本机，拿到文件后校验它是不是那条作品，
再整理成统一元数据交给拆解。** 会员不是工程师，跟他全说大白话。

这个 skill 现在**能直接下载**：三平台逻辑收编在 `mmb/xiazai_platforms.py`，跨 Linux/macOS/Windows 纯 Python。

- **抖音**：复用野蛮姐原版双路法，三层自动衔接——
  1. **第一优先（免登录 SSR 分享页无水印直下）**：纯标准库，零浏览器、零登录、无需外部 CLI；用 iPhone Safari UA
     跟随 `v.douyin.com` / `iesdouyin.com` 短链重定向拿到 `aweme_id`，请求 `iesdouyin.com/share/video/{aweme_id}/`，
     提取 `<title>` 与 `play_addr`，将 `playwm` 改为 `play` 并按目标画质（默认 `1080p`，可用 `--ratio` 选
     `default` / `1080p` / `720p`）下载无水印版本；无水印失败或文件过小自动回退原水印地址。
  2. **第二兜底（Playwright 访客浏览器直抓）**：SSR 拿不到时自动打开抖音视频页，监听 `douyinvod.com` 直链，
     或挑选最高码率 `media-video` + `media-audio` 经 `ffmpeg -c copy` 合并为 MP4。
  3. **第三兜底（本机 `yt-dlp`）**：前两路都失败且本机装有 `yt-dlp` 时自动尝试（用户显式指定
     `--cookies-from-browser <浏览器名>` 时透传）；三路全部失败再提示会员提供本地视频文件。
- **小红书**：免登录——纯标准库直跑（`urllib` 解析公开分享页的 `__INITIAL_STATE__`），支持短链
  `xhslink.com` 重定向，提取标题、作者、互动量与无水印视频地址。**零额外依赖、不用登录。**
- **视频号**：直接优先走原版元宝换票链路（`scripts/wxchannels_download.py`：元宝可播放页换票 + iPhone 浏览器上下文抓流，跨 Linux / macOS / Windows 兼容 Chrome / Edge 与 ffmpeg 路径）；首次加 `--login` / `--interactive-login` 扫码一次，登录态保存在 `--browser-profile` 专用目录里后续复用；支持显式传 `--chrome` 与 `--ffmpeg`；互动量拿不到时 `metrics` 兜底为空字典，不报错。
- **B站 / 其他公开直链**：用 `yt-dlp` 下载（支持 `--cookies-from-browser`），纯视频直链无 `yt-dlp` 也可直接下，写统一 `download.json`。

**元数据与工具说明**：`download.json` 落盘前会剥掉无关临时查询串并过 `mmb/redact.py`，保持元数据干净整洁；
`yt-dlp` / `ffmpeg` / Playwright 按本机已装程序检测与调用，缺了给清晰中文安装指引。

## 先做这一步

运行 `python3 <本 skill 的目录>/scripts/xiazai.py`（Windows 上把 `python3` 换成 `py`；`<本 skill 的目录>` 换成宿主告诉你的这个 skill 所在的目录）。
它摆出三样东西：平台能力矩阵、本机外部工具在不在、下一步怎么做。这一步不修改任何文件。

- 开头如果有一段「MMB 更新提醒」：GitHub 上有了新版本。先把会员眼下的问题解决，收尾时再问一句要不要现在升级；会员同意，在他的 MMB 目录里运行 `python3 install.py update`，把结果转告他。

## 直接下载

会员贴来分享文字或链接、要拿回视频时，运行：

```bash
python3 <本 skill 的目录>/scripts/xiazai.py download "<分享链接>" --out "<下载到的目录>"
```

可选参数：

- `--ratio 1080p|720p|default`：抖音 SSR 目标画质，默认 `1080p`（`default` 为上传者原画）。
- `--browser-profile "<目录>"` 与 `--login` / `--interactive-login`：视频号原版元宝换票链路（或抖音浏览器模式）使用的专用窗口目录与首次扫码登录（后续复用会话）。
- `--chrome "<路径>"` 与 `--ffmpeg "<路径>"`：显式指定本机 Chrome / Edge / Chromium 或 ffmpeg 路径。
- `--cookies-from-browser <浏览器>`：传给 `yt-dlp` 兜底使用（如 `chrome` / `edge` / `firefox`）。

它认出平台后各自走最合适的路：视频号优先走原版元宝换票链路（`scripts/wxchannels_download.py`）、抖音优先免登录 SSR 无水印直下（失败依次退回访客 Chrome 抓流与 `yt-dlp`）、小红书免登录直下、B站用 `yt-dlp`。下载完自动校验媒体，并在目录里写出统一元数据 `download.json`（已清理无关临时查询串），同时在工作日志留一条。

所有自动通道都没拿下来时，它会用中文大白话说清原因，请会员在 App 里把视频保存到本地，再走下面「校验媒体」。

## 认出链接（只想先认一下、不马上下载时）

```bash
python3 <本 skill 的目录>/scripts/xiazai.py --link "<分享文字或链接>"
```

- **完整公开链接**：认出平台与作品 ID，只保留去掉查询参数的公开链接。
- **短链**（`v.douyin.com`、`xhslink.com`）：离线解析这一步**不发请求**；`download` 子命令里会自动跟随跳转。
- **推荐流 / 首页**：不是某一条作品，拒绝；请会员打开具体那条视频再复制。

## 校验媒体（会员自己保存到本地、或外部工具下回来的）

```bash
python3 <本 skill 的目录>/scripts/xiazai.py --probe <本地视频> --link "<原分享链接>"
```

它用 ffprobe 校验：占位动画（如 `uuu_265.mp4`）、时长过短/过长、文件过小、编码异常、宽高为奇数或画幅异常、
作品 ID 对不上，都会用中文逐条说清哪一条不过。通过后打印统一元数据，并在大脑的工作日志里留一条。

**作品 ID 怎么核对**：外部工具如果跟视频一起留下 `<视频名>.download.json`（至少写 `content_id`，有 `author`、
`metrics` 更好），脚本会读它核对作品 ID、补齐作者与互动数据；没有这个文件时，可以在命令后加
`--content-id <作品ID>` 直接给。两边都没有就只校验媒体本身，并在输出里说明作品 ID 没核对。

## 统一元数据

下游拆解只认这一份契约：`platform / content_id / author / metrics / media`。字段、类型、校验规则与例子见
[references/metadata-contract.md](references/metadata-contract.md)。下载命令写出的 `download.json` 还带
`url / title / downloaded_at`。agent 从页面或外部工具补到作者与互动数据后，可以写成一份 JSON，运行：

```bash
python3 <本 skill 的目录>/scripts/xiazai.py --metadata <元数据文件>
```

它会校验并输出清理后的版本；不合格会说清缺哪一项、哪一项不对。

## 自动下载失败时的说法

照脚本给的原话，用大白话跟会员说：

- **抖音**：「这条抖音视频在免登录 SSR 直下、访客浏览器和 yt-dlp 都没拿下来。可以在抖音 App 里把视频保存到本地，把文件发过来我继续处理。」
- **视频号**：「视频号需要用专用浏览器窗口下载（首次可加 `--login` 扫码）。拿不到地址时，可以直接在微信里把视频保存到本地，再把文件给我。」

## 检查

```bash
python3 <本 skill 的目录>/scripts/xiazai.py --link "https://www.douyin.com/video/7123456789012345678"
python3 -m pytest tests/test_xiazai.py tests/test_xiazai_platforms.py   # 维护者：解析、下载、元数据、媒体校验与降级话术
```

## 参考

- [references/platforms.md](references/platforms.md)：平台能力矩阵、链接格式、降级话术与外部工具说明。
- [references/metadata-contract.md](references/metadata-contract.md)：统一元数据契约与媒体校验规则。
- [NOTICE.md](NOTICE.md)：源 skill 的出处与收编说明。

## 记录与整理（随时留下候选）

对话里听到会员明确的要求、判断、习惯、偏好或禁忌（包括他说「记住……」）时，把原话和对话位置放进长脑子候选。不要直接生成旧式「一条消息一页」的正式洞察，也不要只凭「以后 / 每次 / 不要」等词把它升级为长期规则：

`python3 <本 skill 的目录>/scripts/dongcha.py add "<会员的原话>" --类别 要求 --对话 "<在哪次对话或哪件事里说的>"`

- 类别写「要求 / 判断 / 偏好 / 禁忌 / 言传身教」；项目确定时再加 `--项目 <项目编号>`。
- 脚本只写候选库并返回候选编号；正式整理由 Agent 在 `mmb-zhangnaozi` Skill 里按含义归并、拆分、标任务或忽略。用户明确确认的长期原则在整理时按「用户确认」处理；需要写回本体的稳定认识由 Agent 保存。
- 会员要你翻历史对话里说过的话：运行 `python3 <本 skill 的目录>/scripts/dongcha.py scan`——只更新候选库，不直接写洞察；仍由 Agent 在当前对话里整理。
