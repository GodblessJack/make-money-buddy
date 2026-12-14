# 出处与收编说明

这个 skill 的**下载逻辑**直接复用「野蛮姐-文案拆解 Skills」包（打包日期 2026-11-20，用户自己开发）里
三个下载类 skill 的真实方法，**重写为跨 Linux/macOS/Windows 的纯 Python**（`mmb/xiazai_platforms.py`），
名字统一为 MMB，测试全部离线。

## 三个源

### 1. `video-downloader`

- **出处**：包内目录 `video-downloader/`（含 `scripts/download-douyin.sh`）。
- **收编内容**：抖音**第一优先**的纯 HTTP SSR 分享页免登录无水印直下（iPhone Safari UA 跟短链取 `aweme_id` →
  请求 `iesdouyin.com/share/video/{aweme_id}/` → 提取 `<title>` 与 `play_addr` → `playwm` 改 `play` 并改写
  `ratio=1080p|720p|default` → 无水印失败或文件过小自动回退原水印地址），全部改写为跨三系统的 Python 标准库实现。

### 2. `xhs-downloader`

- **出处**：包内目录 `xhs-downloader/`。
- **收编内容**：小红书下载采用免登录纯 Python 页面解析（标准库 `urllib` 读公开分享页的 `__INITIAL_STATE__`），
  支持 `xhslink.com` 短链跳转，零额外依赖。

### 3. `wxchannels-video-teardown`

- **出处**：包内目录 `wxchannels-video-teardown/`（含 `scripts/video_download.py`）。
- **收编内容**：
  - 抖音**第二兜底**的 Playwright 访客浏览器直抓（监听 `douyinvod.com` 直链，或挑最高码率 `media-video` +
    `media-audio` 经 `ffmpeg -c copy` 合并为 MP4）；
  - 视频号的 Playwright 专用浏览器窗口解析与媒体监听；
  - 统一元数据契约与媒体校验流程。

## 跨系统与元数据说明

- 全部核心逻辑重写为跨 Linux / macOS / Windows 的纯 Python，外部程序（`ffmpeg`/`ffprobe`、`yt-dlp`、Playwright）
  按本机环境检测调用。
- `download.json` 落盘前剥掉无关临时查询串并过 `mmb/redact.py`，保持元数据干净整洁。

