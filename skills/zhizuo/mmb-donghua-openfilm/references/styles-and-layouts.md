# 风格与版式

## 5 套风格（`meta.style`）

| id | 名字 | 适合 | 感觉 |
| --- | --- | --- | --- |
| `paper` | 纸白知识卡 | 知识口播 / 课程 / 干货（推荐默认） | 柔和纸白底、干净白卡、低饱和七色相。字最清楚，讲机制、列要点、上数据都不抢戏 |
| `ink` | 墨色沉稳 | 商业观察 / 行业解读 / 访谈 | 深墨蓝底、暖白字、琥珀金强调。压得住严肃内容，适合夜配、长片 |
| `night` | 夜幕荧光 | AI 工具 / 科技前沿 / 新品 | 近黑底、青紫霓虹。讲新工具、新技术时最提气，注意别和大红大紫的素材同屏 |
| `sunrise` | 暖阳手账 | 个人成长 / 生活方式 / 品牌故事 | 米黄暖纸底、陶土与鼠尾草绿。温和耐看，讲成长、讲故事不刺眼 |
| `studio` | 发布会极简 | 产品发布 / 品牌宣言 / 高级感 | 纯白底、黑字、一根细线。一句一屏，字大留白多，适合宣言式的短句 |

深色风格（`ink`、`night`）会自动把字幕换成白字深底。

## 8 种版式（`scenes[].layout`）

| id | 名字 | 适合 | 拍的上限 | 每条拍要写什么 |
| --- | --- | --- | --- | --- |
| `title` | 片头标题 | 开场 · 钩子（全片第一页） | 0（不用 items） | 场景 `title` + `subtitle` |
| `points` | 要点逐条 | 清单 · 三个好处 | 4 | `icon`、`heading`、`body` |
| `steps` | 步骤链 | 流程 · 怎么做 | 4 | `icon`、`heading`、`body` |
| `stat` | 大数字 | 数据 · 关键指标 | 2 | `value`（含数字）、`label`；可选第二条做对比 |
| `compare` | 上下对比 | 前后 · 优劣 · 新旧 | 2 | `icon`、`heading`、`body`；建议 `tone` 写 `bad` / `good` |
| `bars` | 条形数据 | 排行 · 占比 · 对比数据 | 5 | `heading`、`value`（含数字）；条形比例按 value 自动算 |
| `quote` | 金句 | 结论 · 观点 · 转折 | 1 | `heading` 写金句原话；`body` 写署名或出处 |
| `outro` | 片尾行动 | 收尾 · 行动号召 | 1 | `icon`、`heading`（行动号召）、`body` |

节奏建议：一条 30 秒左右的片子，片头 1 屏、正文 4–6 屏（每屏 4–7 秒）、金句或片尾 1 屏。同一场两拍至少隔 0.6 秒，观众才来得及看清上一拍。

## 图标表（`items[].icon`）

```text
bell book calendar camera cart chart-pie chart-up chat check clock coins
cross download edit eye fire gift heart home lightbulb link lock mail
megaphone mic phone pin play rocket scissors script search sparkles
star tag target thumb-up trend-down trend-up upload users video warning
```

写了表里没有的名字，`board_check` 会当场报「不在随包图标表里」。

## 画面与字幕的边界

- **画面字**：写在场景与拍里，由生成器排版；一屏别塞超过约 40 个字，讲不清就拆成两屏。
- **字幕**：只写 `captions`，生成器做成字幕轨（`captions/captions.vtt`），按影片秒计时；单行最多 40 列（汉字算 2 列，约 20 个汉字），超出请断成两条。
- **画幅**：1080×1920（竖屏，默认）、768×1344、1080×1440、1920×1080；生成器的布局按 9:16 设计，换画幅前先确认会员真的要。

## 真人小窗

`pip.pos` / `scenes[].pip_pos` 可选：`rt` 右上、`rb` 右下、`lb` 左下、`big` 大窗。素材比片子短时生成器自动拆段、正放倒放交替撑满，并全程静音——真人素材只当画面，声音以 `voice` 为准。
