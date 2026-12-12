# 分镜稿 `board.json` 规范

一页分镜稿就是整条片子。顶层四块：`meta`（片名与画幅）、`voice`（配音）、`scenes`（场景）、`captions`（字幕）；可选 `pip`（真人小窗）、`bgm`（垫乐）、`sfx`（音效）。所有时间单位都是**秒**（可以带小数，生成器会收到毫秒）。

## 完整样例

```json
{
  "meta": {
    "title": "三步装好 Make Money Buddy",
    "style": "paper",
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "brand": "Make Money Buddy"
  },
  "voice": [
    { "id": "vo1", "src": "raw/voice.wav", "at": 0.0 }
  ],
  "scenes": [
    {
      "id": "s1",
      "layout": "title",
      "start": 0.0,
      "end": 2.8,
      "title": "三步装好 Make Money Buddy",
      "subtitle": "复制一段话就够了"
    },
    {
      "id": "s2",
      "layout": "steps",
      "start": 2.8,
      "end": 7.2,
      "title": "怎么装",
      "items": [
        { "at": 3.2, "icon": "script", "heading": "复制那段话", "body": "官网首页，点一下就复制" },
        { "at": 4.6, "icon": "chat", "heading": "粘进 Claude Code", "body": "当作一句话发出去" },
        { "at": 6.0, "icon": "rocket", "heading": "整套自己装好", "body": "技能、目录、工作流一次到位" }
      ]
    }
  ],
  "captions": [
    { "start": 0.3, "end": 2.6, "text": "三步装好 Make Money Buddy" },
    { "start": 3.0, "end": 4.4, "text": "第一步，复制官网那段话" }
  ],
  "pip": { "src": "raw/koubo.mp4", "pos": "rt" },
  "bgm": { "src": "raw/bgm.mp3", "volume": 0.16 },
  "sfx": [
    { "src": "raw/pop.wav", "at": 4.6, "volume": 0.6 }
  ]
}
```

## `meta`

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `style` | 是 | 风格 id：`paper` / `ink` / `night` / `sunrise` / `studio`（见 `styles-and-layouts.md`） |
| `width` / `height` | 是 | 画幅，只支持 1080×1920、768×1344、1080×1440、1920×1080；口播长片默认 1080×1920 |
| `fps` | 否 | 默认 30；支持 24 / 25 / 30 / 50 / 60 |
| `title` | 建议 | 片名，出现在工程名与日志里 |
| `brand` | 否 | 品牌角标（左上角/片尾），如 `Make Money Buddy` |

## `voice`（至少一条，配音驱动）

| 字段 | 说明 |
| --- | --- |
| `src` | 配音文件路径（wav/mp3/m4a 都行；相对路径按 board.json 所在目录解析） |
| `at` | 放到影片的第几秒，默认 0 |
| `start` / `end` | 只取素材的哪一段（秒）；`end` 省略就是整条素材 |

**硬规则**：所有配音合起来要铺到片尾（差 0.5 秒以内可以），`end` 不得超过素材实际长度。字幕的每一行都必须落在某一条配音的时间范围里。

## `scenes`（从 0 秒首尾相接）

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 小写字母、数字、连字符，如 `s1`；也决定页面文件名 `pages/s1.html` |
| `layout` | 是 | 8 种版式之一（见 `styles-and-layouts.md`） |
| `start` / `end` | 是 | 场次起止；必须严格相接：下一场 `start` 等于上一场 `end`，第一场从 0 开始；单场 ≤36 秒 |
| `title` | 条件 | 除 `quote` 外的版式都要；显示为大标题 |
| `subtitle` | 否 | 片头副标题 / 补充说明 |
| `pip_pos` | 否 | 本场真人小窗位置：`rt` 右上 / `rb` 右下 / `lb` 左下 / `big` 大窗 |
| `items` | 条件 | 各版式的「拍」；`title` 版式不用 items，其余至少一条、至多按版式上限 |

### 每一条「拍」`items[]`

| 字段 | 说明 |
| --- | --- |
| `at` | 这一拍在本场里的**影片秒数**（不是场次内相对秒）；必须落在本场区间内 |
| `icon` | 图标名（可选，名单见 `styles-and-layouts.md`） |
| `heading` | 小标题/主文字；`points`、`steps`、`compare`、`quote`、`outro` 必填 |
| `body` | 说明文字（可选） |
| `value` | `stat` / `bars` 必填，必须含数字（如 `"3 步"`、`"40%"`）；大数字滚动与条形比例由它算 |
| `label` | `stat` 的数值说明 |
| `tone` | 颜色语义：`orange` / `gold` / `teal` / `blue` / `violet` / `rose` / `olive`，或语义名 `good` / `bad` / `up` / `down` / `hot` / `primary`，或十六进制 `#E07A3F`；不写按顺序轮色相 |

同一场相邻两拍至少隔 0.6 秒。

## `captions`

| 字段 | 说明 |
| --- | --- |
| `start` / `end` | 影片秒数，不能重叠、不能越过片尾 |
| `text` | 单行字幕；汉字按 2 列算，单行最多 40 列（约 20 个汉字），超了断成两条 |

字幕由生成器写成 `captions/captions.vtt` 字幕轨，**不进页面**；颜色会按风格明暗自动选黑字白底或白字深底。

## `pip` / `bgm` / `sfx`

| 字段 | 说明 |
| --- | --- |
| `pip.src` | 真人素材视频。素材短于片子时生成器会自动拆段并正放/倒放交替撑满，全程静音（只当画面） |
| `pip.pos` | 默认位置；各场可用 `pip_pos` 覆盖 |
| `bgm.src` / `bgm.volume` | 垫乐；循环铺到片尾并首尾淡入淡出，`volume` 建议 0.10–0.20 |
| `sfx[].src` / `at` / `volume` | 音效与落点（影片秒数）；同轨不重叠，生成器自动贪心分轨 |

## 校验

```bash
python3 <本skill目录>/scripts/board_check.py <工程>/board.json --extract-text
```

「必须改」清零才能组装；`--extract-text` 会按片名、品牌、每拍、每条字幕逐行抽出画面字，用来对照大脑里的专名表与禁用词。
