# 苍述版 `plan.json` 规范

`plan.json` 是苍述版 3:4 动效片的唯一分镜与叠层驱动文件。先经 `plan_check.py` 校验，再交 `render_cangshu.py` 渲染。

## 顶层结构

```json
{
  "meta": {
    "title": "为什么多数人做短视频卡在剪辑",
    "style": "dark",
    "brand": "MMB 知识局",
    "wall": true,
    "width": 1080,
    "height": 1440,
    "fps": 30,
    "captionStyle": "pop"
  },
  "source_video": "koubo_34.mp4",
  "chapters": [
    { "title": "痛点", "start": 0.0, "end": 4.0 },
    { "title": "拆解机制", "start": 4.0, "end": 9.0 },
    { "title": "结论行动", "start": 9.0, "end": 12.0 }
  ],
  "segments": [
    {
      "id": "s1",
      "world": "person",
      "start": 0.0,
      "end": 4.0,
      "zoom": [1.0, 1.06],
      "overlay": {
        "metric": { "label": "剪辑耗时占比", "value": "68%", "note": "实测样本统计", "ratio": 0.68 },
        "bigText": { "main": "别再硬磨时间线", "sub": "先定结构再出画面" }
      }
    },
    {
      "id": "s2",
      "world": "graphic",
      "start": 4.0,
      "end": 9.0,
      "layout": "chain",
      "title": "三条链跑通一条片",
      "subtitle": "从逐字稿到 3:4 成片",
      "items": [
        { "badge": "01", "heading": "先净剪口播", "body": "去掉气口和口误，保留真节奏", "tone": "blue" },
        { "badge": "02", "heading": "穿插图形段", "body": "机制和数字用视觉链演出来", "tone": "gold" },
        { "badge": "03", "heading": "自动出分镜质检", "body": "安全区、字幕、响度一次核完", "tone": "teal" }
      ]
    },
    {
      "id": "s3",
      "world": "person",
      "start": 9.0,
      "end": 12.0,
      "zoom": [1.06, 1.0],
      "overlay": {
        "sticker": { "title": "核心结论", "body": "真人定信任，图形讲机制" }
      }
    }
  ],
  "captions": [
    { "start": 0.2, "end": 3.8, "text": "很多人拍完口播，[六成时间]都耗在剪辑上" },
    { "start": 4.2, "end": 8.8, "text": "把机制拆成[三条视觉链]，观众一秒看懂" },
    { "start": 9.2, "end": 11.8, "text": "记住：[真人定信任]，图形讲机制" }
  ]
}
```

## 字段说明

- `meta.style`：10 套主题之一（`wall / dark / lux / white / chalk / news / blue / neon / water / toon`）
- `meta.wall`：布尔，图形段是否开品牌字墙（需配合 `meta.brand`）
- `source_video`：真人素材视频路径（相对 `plan.json` 所在目录或绝对路径）；纯图形片时可省略或设为空，并在 `meta.duration` 写总秒数
- `segments[].world`：`"person"`（真人段）或 `"graphic"`（图形段）
- `segments[].overlay`（仅真人段）：支持 `metric`（左上毛玻璃数据卡）、`bigText`（前景大字）、`infoBox`（左上要点框，含 `title` 与 `items`）、`sticker`（结论便签）。**禁止 `tag` 和 `pill`**
- `segments[].layout`（仅图形段）：`chain`（竖向流程链）、`compare`（上下对比卡）、`stat`（大数字证据卡）、`cards`（要点卡组）
- `captions[]`：每条 `start / end / text`；用 `[重点词]` 标出需要亮黄放大 1.32 倍的关键词；每条建议 ≤14 字
