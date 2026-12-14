# 平台能力矩阵与外部工具

本 skill 只有一个入口，内部按平台适配。三平台下载逻辑收编在 `mmb/xiazai_platforms.py` 与 `scripts/wxchannels_download.py`，跨
Linux/macOS/Windows 纯 Python：视频号优先走原版元宝换票链路（元宝可播放页换票 + iPhone 浏览器上下文抓流，首次扫码一次、后续复用会话）、抖音默认优先走原版免登录 SSR 分享页无水印直下（失败自动退回 Playwright 访客 Chrome 抓流与 `yt-dlp`）、小红书免登录纯标准库直下、B站/其他平台走 `yt-dlp`。解析公开链接、校验媒体、整理统一元数据全部离线可测。

## 矩阵

| 平台 | 完整公开链接（离线解析） | 下载 | 用什么 | 说明 |
| --- | --- | --- | --- | --- |
| 抖音 `douyin` | 可用 | 可用（纯 Python 原版免登录 SSR 无水印直下，失败自动退回访客 Chrome 抓流 / yt-dlp） | 标准库 `urllib`（可选 Playwright / yt-dlp 兜底） | 支持 `v.douyin.com` 短链、完整链接、`modal_id` 与纯数字 ID；默认 `1080p` 无水印（可选 `default`/`720p`），无水印失败自动回退水印版；SSR 失败依次退回访客 Chrome 抓流（`douyinvod.com` 直链或最高码率分离流经 `ffmpeg` 合并）与 `yt-dlp`（支持 `--cookies-from-browser`） |
| 小红书 `xiaohongshu` | 可用 | 可用（纯 Python，免登录直下） | 标准库 `urllib` | `www.xiaohongshu.com/explore/<ID>`；短链 `xhslink.com` 自动跳转一次；`download.json` 不写入多余查询参数 |
| 视频号 `shipinhao` | 可用 | 需外部工具（原版元宝换票链路 `wxchannels_download.py` + Playwright + 浏览器） | `scripts/wxchannels_download.py`（元宝换票 + iPhone 上下文抓流） | `weixin.qq.com/sph/<ID>`；首次加 `--login` / `--interactive-login` 扫码一次，后续复用 `--browser-profile` 会话；支持 `--chrome` / `--ffmpeg`；互动量拿不到时 `metrics` 兜底为空字典 |
| 其他 `other` | 可用 | 需外部工具（yt-dlp / 视频直链原生可下） | 本机 `yt-dlp`（支持 `--cookies-from-browser`） | 其他 http(s) 链接（如 B站）；一眼就是 `.mp4/.mov/.webm` 直链时无 `yt-dlp` 也能直接下；首页/搜索/推荐流不接 |

三条路线：

1. **本包原生可用**——解析公开链接、校验媒体、整理统一元数据，以及抖音免登录 SSR 无水印直下、小红书免登录直下、纯视频直链下载。零外部依赖、跨三系统。
2. **本机外部程序兜底**——Playwright、yt-dlp、ffmpeg/ffprobe：按本机已装程序检测与调用，缺了给清晰中文安装指引。
3. **本地文件兜底**——当所有自动通道都拿不到视频时，用中文大白话说明原因，请会员在 App 里保存到本地再继续。

## 分享链接的识别边界

- **离线解析只认完整公开链接**。短链（`v.douyin.com`、`xhslink.com`）离线解析这一步不发请求；`download` 命令会自动跟随跳转认出作品 ID。
- **推荐流 / 首页 / 搜索页不接**：这些页面里的视频经常不是会员以为的那一条。
- **带账号口令的链接拒绝**：例如 `https://账号:密码@host/...`，不读、不用。
- **元数据保持干净**：无关的查询参数与临时播放直链只留在内存里用于本次下载，不写进 `download.json` 或日志。
- **内容 ID**：抖音是数字 `aweme_id`，小红书是笔记 ID，视频号是分享 ID；其他平台取路径最后一段。对不上就拒绝。

## 外部工具说明

| 工具 | 用来做什么 | 来源 | 说明 |
| --- | --- | --- | --- |
| ffmpeg / ffprobe | 校验媒体（时长、编码、尺寸）、抖音分离音视频流合并与后续拆解 | https://ffmpeg.org/download.html | 作为本机外部程序调用，不随包分发 |
| yt-dlp | B站与其他平台下载，以及抖音第三层兜底 | https://github.com/yt-dlp/yt-dlp | 本机自装；需要时可显式传 `--cookies-from-browser` |
| Playwright | 视频号下载，以及抖音第二层访客浏览器兜底 | https://playwright.dev/python/ | `pip install playwright` + `playwright install chromium` |

元数据纪律：`download.json` 落盘前统一清理无关查询串并过 `mmb/redact.py`，避免把临时直链或冗余参数带进后续拆解。

## 媒体校验规则

下载回来的文件先过校验，任何一条不过就拒绝，并逐条说清：

- **占位动画**：文件名是 `uuu_265.mp4`（平台没下发视频时的常见占位）或时长不足 1 秒。
- **空文件 / 错误页**：大小小于 64 KB（抖音 SSR 无水印版本若小于 100 KB 会先自动回退水印版再校验）。
- **时长异常**：超过 3 小时，不像要拆解的单条短视频。
- **编码异常**：不是 H.264 / H.265 / AV1 / VP9 / VP8 / MPEG-4 中的一种，或读不出编码。
- **尺寸异常**：宽或高小于 240、大于 7680、是奇数，或画幅比例不在 0.2–5 之间。
- **作品对不上**：媒体元数据里的作品 ID 与链接里的不一致——可能是推荐流页或下错了作品。

数字是保守的「像不像一条能拆解的作品」，不是平台规则。要调整就改 `mmb/xiazai.py` 里的常量，
并同步 `tests/test_xiazai.py` 与 `tests/test_xiazai_platforms.py`。
