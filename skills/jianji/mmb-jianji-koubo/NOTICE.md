# 出处说明

这个 skill 收编的是团队自己的两条剪辑线的规则与工序：

- `makemoneybuddy-video-editor`（GitHub: GodblessJack/makemoneybuddy-video-editor）——视频剪辑总入口。
- `cangshu-koubo-wudongxiao`（经 `交接文档/参考/` 交接）——剪辑规则来源：词边界落刀、删前留后、情绪停顿保留、全片重叠窗口 NG 扫描、碎片删除、开头空白处理。

核心引擎实现在 `mmb/edl.py`、`mmb/ngscan.py`、`mmb/zhuanxie.py`、`mmb/jianji.py`；转写采用跨平台的 `faster-whisper`。
