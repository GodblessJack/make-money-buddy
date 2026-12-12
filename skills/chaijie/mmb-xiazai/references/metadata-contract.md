# 统一元数据契约

一条作品下载完，交给下游拆解的只有这份元数据。拆解不判断平台下载细节，只读这里的字段。

## 五项必填

| 字段 | 类型 | 写什么 |
| --- | --- | --- |
| `platform` | 字符串 | `douyin` / `xiaohongshu` / `shipinhao` / `other` |
| `content_id` | 字符串 | 平台上的作品 ID；2–128 个字母、数字、连字符或下划线 |
| `author` | 字符串 | 作者名；认不出时可以留空字符串，但不能缺这一项 |
| `metrics` | 对象 | 点赞、评论、收藏这类指标；键是名字，值是数字或不超过 80 字的文字 |
| `media` | 对象 | 本地媒体信息，见下 |

`media` 里必填：

| 键 | 类型 | 写什么 |
| --- | --- | --- |
| `path` | 字符串 | 会员电脑上的本地文件路径；**不能是网址** |
| `duration` | 数字 | 秒数，大于 0 |
| `width` | 整数 | 像素，大于 0 |
| `height` | 整数 | 像素，大于 0 |
| `codec` | 字符串 | 例如 `h264`、`hevc`、`av1` |
| `size` | 整数 | 字节数，不小于 0 |

可选的 `media` 键：`container`（容器名）、`has_audio`（有没有音轨）。

## 脚本补上的字段

整理后会补上：

| 字段 | 写什么 |
| --- | --- |
| `schema_version` | 契约版本，当前是 `1` |
| `platform_label` | 平台中文名，例如「抖音」 |
| `video_key` | `平台-作品ID`，例如 `douyin-7123456789012345678` |
| `source_url` | 去掉查询参数与片段的公开链接 |
| `title` / `description` / `published_at` | 可选的文字信息 |

## 例子

```json
{
  "schema_version": 1,
  "platform": "douyin",
  "platform_label": "抖音",
  "content_id": "7123456789012345678",
  "video_key": "douyin-7123456789012345678",
  "author": "小美",
  "metrics": {"点赞": 1200, "评论": 34},
  "source_url": "https://www.douyin.com/video/7123456789012345678",
  "media": {
    "path": "/Users/xiaomei/Downloads/作品.mp4",
    "duration": 61.2,
    "width": 1080,
    "height": 1920,
    "codec": "h264",
    "size": 8000000,
    "container": "mov,mp4",
    "has_audio": true
  }
}
```

## 凭据纪律

- 落盘前统一过 `mmb/redact.py`。
- 文本里的每个网址都先剥掉查询参数与片段，再抹钥匙、Cookie、密码、邮箱、手机号这类内容。
- 带 token 的链接、临时播放直链不会出现在元数据、日志、报告或对话里。
- 不读取、不导出、不保存会员浏览器的 Cookie、会话或令牌。

## 校验与使用

```bash
# 校验一份元数据，输出抹净后的版本
python3 <本 skill 的目录>/scripts/xiazai.py --metadata 元数据.json

# 校验下载回来的媒体，通过后打印元数据并记工作日志
python3 <本 skill 的目录>/scripts/xiazai.py --probe 作品.mp4 --link "https://www.douyin.com/video/7123456789012345678"

# 外部工具没留下 <视频名>.download.json 时，直接告诉脚本它报告的作品 ID
python3 <本 skill 的目录>/scripts/xiazai.py --probe 作品.mp4 --content-id 7123456789012345678 --link "https://www.douyin.com/video/7123456789012345678"
```

`author` 与 `metrics` 可以由外部工具留下的 `<视频名>.download.json` 补齐；没有就留空字符串与空对象，等 agent
从页面或工具输出里补，再用 `--metadata` 校验。

不合格时脚本会逐条说清：缺哪个字段、`platform` 写了什么、`content_id` 为什么不合法、`media.path` 为什么不能是网址，
等等。下游拆解（`mmb-chaijie`）只认这份契约。
