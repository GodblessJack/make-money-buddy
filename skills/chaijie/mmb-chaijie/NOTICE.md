# 出处说明

这个 skill 的流程与报告结构参考了「野蛮姐-文案拆解 Skills」包（2026-11-20）里的
`wxchannels-video-teardown`，以及同包的 `social-account-doctor` 里讲钩子与结构的方法，
按 MMB 的架构统一用中文与 Python 标准库重写实现。

## 1. `wxchannels-video-teardown`

- 借鉴要点：
  - 先校验媒体再分析：内容 ID、时长、编码、画幅都对上才开始拆，拒绝占位动画或错误作品；
  - 证据包：关键帧、联系单、16k 音轨、带时间戳的转写，先取证再下结论；
  - 报告结构：一页结论、数据快照、关键画面、画面系统、四维钩子、时间结构、骨架与复刻公式、证据追踪、可复刻 / 不可复刻、完整逐字稿、分析边界；
  - 不伪装完成：缺数据就标未知，不把公开互动量当成播放量或 GMV。
- 实现落点：`mmb/chaijie.py` 与 `references/`；关键帧由 ffmpeg 现场抽，报告交 `mmb-baogao` 渲染。

## 2. `social-account-doctor`

- 借鉴要点：四维钩子（视觉 / 文字 / 口播 / 剧情）、开头钩子的类型词表、结构分段的写法、可复刻 / 不可复刻的拆分，整理成 `references/hooks-and-structure.md`。
- 平台阈值仅作行业经验参考，不写成硬规则。

## 3. 分工

- 转写复用 `mmb/zhuanxie.py`（faster-whisper + 简体提示语）；关键帧、场景检测、联系单、元数据校验、大脑页面与报告由 `mmb/chaijie.py` 实现。
- 下载交由 `/mmb-xiazai` 完成。
