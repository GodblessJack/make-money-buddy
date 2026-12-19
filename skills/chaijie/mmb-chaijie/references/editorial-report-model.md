# HTML + PDF 报告数据模型

`scripts/render_editorial_report.py` 接收一个 JSON 对象，并从同一份内容生成杂志风自包含 HTML 与成对 PDF。两者都使用第一版强视觉模板 `assets/report-template-v1.html`。本文件只定义交付数据结构，拆分口径见 `references/report-blueprint.md` 与 `references/hooks-and-structure.md`。

## 必填字段

- `title`：视频标题。
- `deck`：2–3 句摘要。
- `verdict`：核心判断。
- `hook.dimensions`：视觉、文字、口播、剧情等权重（非空数组，每项含数值型 `weight`）。
- `beats`：时间结构（非空数组）。
- `formula`：可复用内容公式（非空数组）。
- `mechanics`：有效机制（非空数组）。
- `copyable`：可以复刻的动作（非空数组）。
- `avoid`：不要照抄的风险（非空数组）。
- `transcript`：清理后的逐字稿段落（非空数组）。
- `scope`：分析边界。

## 可选字段

- `platform`：规范化平台标识，例如 `shipinhao` / `wechat_channels`、`douyin`、`xiaohongshu`、`bilibili`。
- `platform_label`：对应平台中文名，用于动态 eyebrow 和品牌栏。
- `content_id`、`source_url`：规范内容 ID 和公开来源链接；不要放临时媒体 URL。
- `meta`：作者、时长、画幅、形式等。
- `metrics`：公开互动数据。
- `highlight_metric`：需要高亮的指标索引。
- `summary_cards`：三条摘要卡。
- `evidence`：关键帧（图片路径相对于 JSON 文件解析，渲染器会内嵌为 `data:` URI）。
- `interaction_ratio`、`interaction_note`、`interaction_bars`：公开互动结构。
- `visual_system`：画面系统分析。**注意：`visual_system` 的五个子字段 `stats`、`layers`、`devices`、`rhythm`、`best_practices` 必须全部是数组（`list`）**——绝不要写成字符串或对象，否则前端模板调用 `.map()` 时会异常（渲染器也会在落盘前自动把字符串/None 规整为数组做兜底，但模型本身应直接写标准数组）。
  - `stats`：`[{"value": "...", "label": "...", "note": "..."}]` —— 场景变化、字幕/镜头量化统计
  - `layers`：`[{"index": "L01", "name": "...", "role": "..."}]` —— 人物、录屏、标题卡、章节栏、字幕、强调元素等画面图层
  - `devices`：`[{"time": "0:03–0:10", "name": "...", "purpose": "...", "structure": "..."}]` —— 贴片/信息图/对照卡/步骤轨/CTA
  - `rhythm`：`[{"time": "0:00–0:03", "base": "...", "change": "...", "information": "..."}]` —— 镜头与视觉节奏切换
  - `best_practices`：`[{"status": "good" | "watch", "name": "...", "verdict": "...", "action": "..."}]` —— 移动端可读性与最佳实践对照
- `evidence_trace`：判断、时间、逐字稿、画面和置信度。
- `cost`：拍摄、灯光、剪辑、文案、表演和风险成本。
- `storyboard`：全片联系表和镜头说明。
- `method`：分析框架来源。

图片路径相对于 JSON 文件解析。渲染器会把图片内嵌进 HTML。
`transcript` 的每一项可以是字符串，也可以是 `{time, text}` 对象；后者会显示时间戳。

默认产物：

```text
工程目录/teardown-v1.html
工程目录/<中文标题>-内容拆解.pdf
~/.mmb/deliverables/mmb-baogao/<编号>-v<版本>/index.html（以及伴随 PDF 与 manifest.json）
```

PDF 文件名来自 `title`，保留中文和标题符号，只清理文件系统不允许的 ASCII 字符。生成 PDF 时会自动展开逐字稿，并应用仅供打印使用的紧凑分页样式：章节标题与首个关键块绑定，机制卡允许按卡片续排，时间轴压缩间距，长逐字稿可在段落之间自然分页，复刻成本、逐字稿和分析边界尽量合并，避免空白页和半页空尾；HTML 的交互折叠状态不受影响。普通报告使用 85% 缩放，`beats >= 8`、机制卡 `>= 6` 或逐字稿 `>= 600` 字时自动改用 75%。

## 示例

```json
{
  "title": "示例视频标题",
  "platform": "douyin",
  "platform_label": "抖音",
  "content_id": "7674476723324547065",
  "source_url": "https://www.douyin.com/video/7674476723324547065",
  "eyebrow": "Content Teardown · 抖音",
  "deck": "一条固定机位口播视频，通过冲突判断、生活细节和悖论结尾完成传播。",
  "meta": [
    {"label": "作者", "value": "示例作者"},
    {"label": "时长", "value": "40.29 秒"},
    {"label": "画幅", "value": "720 × 1280"}
  ],
  "metrics": [
    {"label": "点赞", "value": "3,409", "note": "公开页面数据"},
    {"label": "收藏", "value": "3,315", "note": "接近点赞量"},
    {"label": "转发", "value": "9,077", "note": "约为点赞量 2.66 倍"},
    {"label": "评论", "value": "337", "note": "公开页面数据"}
  ],
  "highlight_metric": 2,
  "overview_intro": "这条视频的内容力主要来自口播。",
  "verdict": "先制造身份焦虑，再把日常退步包装成人生失控，最后用悖论收尾。",
  "summary_cards": [
    {
      "label": "传播资产",
      "title": "一句可复述的对称判断",
      "text": "用同一句式完成身份对比。"
    }
  ],
  "evidence_intro": "三段画面分别承担开场、升级和收尾。",
  "evidence": [
    {
      "image": "frames/开头-01.jpg",
      "alt": "视频开头",
      "title": "开场",
      "caption": "人物直面镜头，直接提出判断。"
    },
    {
      "image": "frames/开头-02.jpg",
      "alt": "视频中段",
      "title": "中段",
      "caption": "风险从局部升级到整体。"
    },
    {
      "image": "frames/开头-03.jpg",
      "alt": "视频结尾",
      "title": "结尾",
      "caption": "用悖论拒绝给出安全答案。"
    }
  ],
  "visual_system": {
    "intro": "固定中近景口播叠加关键词大字字幕，靠信息层级支撑手机端阅读。",
    "stats": [
      {"value": "3 处", "label": "硬切次数", "note": "主要发生在段落转折处"},
      {"value": "3 层", "label": "画面图层", "note": "真人中近景 + 顶栏标题 + 底部字幕"}
    ],
    "layers": [
      {"index": "L01", "name": "真人中近景", "role": "建立信任与情绪张力"},
      {"index": "L02", "name": "底部高对比字幕", "role": "放大核心判断句，降低静音观看门槛"}
    ],
    "devices": [
      {"time": "0–5.6s", "name": "开场大字标题贴片", "purpose": "首屏定调", "structure": "白字黑描边居中"}
    ],
    "rhythm": [
      {"time": "0–5.6s", "base": "固定中近景", "change": "首句叠加红字强调", "information": "定调与站队"}
    ],
    "best_practices": [
      {"status": "good", "name": "视觉层级", "verdict": "主标题与口播字幕字号差清晰", "action": "保持两档字号，别堆超过 3 种颜色"},
      {"status": "watch", "name": "移动端安全区", "verdict": "底部字幕贴近平台描述区", "action": "底部字幕抬高到画幅下 22% 以上"}
    ]
  },
  "hook": {
    "intro": "钩子是四维共同作用的结果。",
    "name": "身份焦虑型反差钩",
    "insight": "口播负责抛判断，视觉负责提供人物背书。",
    "badge": "Voice-led · Text-amplified",
    "dimensions": [
      {"name": "口播钩", "weight": 45, "note": "主驱动力"},
      {"name": "文字钩", "weight": 30, "note": "金句与字幕"},
      {"name": "视觉钩", "weight": 20, "note": "人物背书"},
      {"name": "剧情钩", "weight": 5, "note": "因果推演"}
    ]
  },
  "structure_title": "40 秒结构",
  "structure_intro": "六个节拍不断加压。",
  "beats": [
    {"time": "0–5.6s", "title": "定调与站队", "text": "第一句直接抛出判断。"},
    {"time": "5.6–14.9s", "title": "生活细节", "text": "用三个变化制造自查。"},
    {"time": "14.9–20.8s", "title": "风险升级", "text": "从小失控推演到大后果。"},
    {"time": "20.8–22.2s", "title": "重新命名", "text": "给问题加上高级名词。"},
    {"time": "22.2–33.0s", "title": "镜像论证", "text": "换一个群体证明同一机制。"},
    {"time": "33.0–40.2s", "title": "悖论收尾", "text": "同时否定两个极端。"}
  ],
  "interaction_ratio": "2.66×",
  "interaction_note": "转发量 / 点赞量",
  "interaction_bars": [
    {"label": "转发", "value": "9,077", "percent": 100},
    {"label": "点赞", "value": "3,409", "percent": 38}
  ],
  "evidence_trace": [
    {
      "claim": "开场直接站队",
      "time": "0–5.6s",
      "transcript": "女人脸在江山在；男人钱在江山在",
      "visual": "直视镜头，字幕同步",
      "confidence": "高"
    }
  ],
  "formula_title": "内容公式",
  "formula_intro": "复刻结构，不照抄事实主张。",
  "formula": [
    "一句反常判断",
    "三个自查细节",
    "升级大后果",
    "重新命名",
    "镜像证明",
    "悖论收尾"
  ],
  "quote": "开头负责站队，中段负责加压，结尾负责争论。",
  "mechanics_title": "为什么容易记住",
  "mechanics_intro": "句子短、判断狠、结尾不闭环。",
  "mechanics": [
    {"title": "对称句", "text": "观众听一遍就能复述。"},
    {"title": "生活细节", "text": "抽象焦虑变成具体自查。"}
  ],
  "storyboard": {
    "image": "联系单.jpg",
    "alt": "全片关键帧联系表",
    "intro": "全片没有明显场景切换。",
    "notes": [
      {"label": "景别", "text": "固定中近景。"},
      {"label": "字幕", "text": "大字号白字黑边。"}
    ]
  },
  "replicate_intro": "学习结构，不复制绝对因果。",
  "copyable": [
    "第一句必须能独立传播",
    "中段必须给三个自查信号"
  ],
  "avoid": [
    "绝对因果",
    "性别刻板印象"
  ],
  "cost": [
    {"label": "拍摄", "value": "低：单人、固定机位"},
    {"label": "文案", "value": "高：依赖判断句和结尾反转"}
  ],
  "transcript_intro": "根据字幕与语音重建。",
  "transcript": [
    {"time": "00.00–05.72", "text": "第一段逐字稿。"},
    {"time": "05.72–14.96", "text": "第二段逐字稿。"}
  ],
  "scope_intro": "单条内容拆解，不做账号诊断。",
  "scope": "公开互动量不等同于播放量或商业表现。",
  "method": "由 Make Money Buddy（MMB）拆解引擎生成，采用杂志风视觉拆解模板。"
}
```
