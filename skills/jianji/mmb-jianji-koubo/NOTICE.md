# 出处与许可证

这个 skill 收编的是团队自己的两条剪辑线的**规则与工序**：

- `makemoneybuddy-video-editor`（GitHub: GodblessJack/makemoneybuddy-video-editor）——视频剪辑总入口。
  它的「五问澄清漏斗」与意图路由的思想，已上升为 MMB 全局模式（采访与问问），老仓库按 ADR-0005 废弃。
- `cangshu-koubo-wudongxiao`（苍述口播无动效基座，经 `交接文档/参考/` 交接）——剪辑规则的一手来源：
  词边界落刀、删前留后、情绪停顿保留、全片重叠窗口 NG 扫描、碎片删除、开头空白处理。

这两份都是**团队内部的交接资料**（作者就是 MMB 的产品负责人本人，见
`docs/research/2026-12-10-三商业号剪辑交接说明.md` 的方法一节），不是第三方项目，
没有许可证冲突。本 skill 的**代码是在本仓库重写的**（`mmb/edl.py`、`mmb/ngscan.py`、
`mmb/zhuanxie.py`、`mmb/jianji.py`），没有照搬老仓库的代码：

- 转写从 macOS 限定的 mlx-whisper 换成跨平台的 **faster-whisper**（MIT，第三方；会员机器上
  经会员同意后由 pip 安装，**不随包分发**；模型第一次用经会员同意后联网下载，也不随包）。
- 纯剪边界（ADR-0003）之内用不到字幕，因此**不带任何字体文件**：老产线的「猫啃网烟波宋-B」
  授权未确认，一律不进包；将来字幕/封面需要字体时，用思源黑体（Noto Sans CJK，SIL OFL，
  可随包分发或首次用时经会员同意下载），那是封面 skill 的事，不在本 skill。
- 苍述基座里约一半的版式代码（9:16 嵌框、进度条、呼吸推拉、换景别、字幕管线、敏感词表）
  按 ADR-0003 不进入移植范围；动效版（cangshu-koubo-motion-edit，含 Remotion 的许可提醒）
  是 v2 的事，同样不进。
