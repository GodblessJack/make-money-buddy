# 三个平台怎么发：能力、上传页、填表口径

## 官方 CLI 的能力边界（2026-12 核对）

来源：`交接文档/参考/抖音CLI/SKILL.md`、`references/auth.md`、`references/cli.md`、
`references/user.md`、`references/video/read.md`。

`douyin-open-cli` 的**全部**命令与子命令：

| 命令 | 做什么 |
| --- | --- |
| `auth login` / `auth status` / `auth logout` | 扫码授权、看登录状态、退出 |
| `video list` | 读自己账号的作品列表 |
| `video text` / `video parse` | 读一条作品的文本（同一接口） |
| `user favorites` | 读收藏的作品 |
| `self update` | 检查新版、更新 CLI 与 Skill |
| `help [命令路径...]` | 逐层看帮助 |

结论：**没有 publish / upload，也没有任何「发布作品」「上传视频」的接口。**
它只能读、不能发；发作品的动作只能发生在平台创作者后台。

脚本 `mmb/fabu.py` 的能力矩阵会：
1. 用 `mmb/tools.find_tool` 找 `douyin-open-cli`；
2. 找到的话跑一次 `<cli> --help`（help 不访问网络），看里面有没有 `publish` / `upload` / `发布` / `上传`；
3. 有就照实说「可以交给 CLI」，具体参数以它当次的 help 为准；没有就说「它这一版不支持发布」，
   三平台都走浏览器辅助。

**MMB 不猜 CLI 的命令与参数。** 哪天 CLI 加了发布命令，先 `douyin-open-cli help <命令>` 看实际用法，
再按它的输出做；没核实过的命令不写进流程。

## 上传页

| 平台 | 创作者后台上传页 | 登录域名 |
| --- | --- | --- |
| 抖音 | `https://creator.douyin.com/creator-micro/content/upload` | `creator.douyin.com` |
| 小红书 | `https://creator.xiaohongshu.com/publish/publish` | `creator.xiaohongshu.com` |
| 视频号 | `https://channels.weixin.qq.com/platform/post/create` | `channels.weixin.qq.com` |

浏览器辅助只连本机调试端口（默认 9222），打开上表里的页面；不经任何第三方接口、不上传会员数据到别处。

## 文案字段怎么填

文案来自 `/mmb-fabuwenan` 写好的那份 JSON（小红书、抖音各一版）：

| 上传页上的项 | 取自文案的哪一项 |
| --- | --- |
| 标题 | 那一版的「标题」 |
| 正文 / 作品描述 | 那一版的「正文」，末尾接 `#标签`（每个标签前面加井号，空格隔开） |
| 标签 | 那一版的「标签」（写进正文末尾；平台的「#话题」联想控件可能要会员手动确认一下） |
| 封面 | 不在文案里；上传页上自己选，或由三个封面 skill 出的封面页里取 |
| 置顶评论 | 上传页填不了；发布后去评论区置顶，脚本只把候选随身带着 |
| CTA | 已经在正文里；不额外再填 |

视频号没有单独一版文案时，沿用抖音版，脚本会提醒会员看一眼标题长度与语气。

## 选择的元素（平台改版就会变）

脚本按一组常见选择器依次找：`input[type="file"]` 选视频；标题优先
`input[placeholder*="标题"]`；正文优先 `div[contenteditable="true"]`，其次带「描述 / 正文」占位的
`textarea`。找不到或填不进去的项会逐条列进「没填上」，**不猜、不点发布**。

平台改版后：
- 先看脚本说哪一项没填上；
- 在那个已经打开的页面上手动补齐；
- 交给会员检查后由他点「发布」。

## 浏览器准备

- 完全退出日常在用的浏览器，复制一份自己的浏览器配置（登录状态会一起带过去）。
- 用调试端口启动，例如：

  ```bash
  google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.mmb/browser-profile"
  ```

  在这个窗口里登录平台后台，确认能看到「发布 / 上传」入口，再运行脚本。
- 连不上时脚本会打印 macOS / Windows 的对应写法（与 `mmb/shouquan.py` 的
  `browser_setup_guidance` 同一套）。

## 发布之后的内容记录

`--记录发布 <编号> --平台 <平台> [--链接 <链接>]` 会写这些地方：

- `brain/shipin/<编号>.md` 的 frontmatter：`阶段: "已发布"`（已经「复盘」的保持「复盘」，
  阶段只前进不倒退）、`发布链接: "<链接>"`；
- 同一页的时间线：`<日期> 发布：已在<平台>发布，链接 <链接>。`（没有链接时写「链接还没拿到，拿到后补」；
  同一个链接再运行不会重复追加）；
- `brain/log/<月份>.md` 工作日志一条。

问问、复盘都读 `阶段` 与 `发布链接`，所以发完这一步，会员的处境就更新了。

## 全自动的边界

- 官方 CLI 支持发布的平台才交给 CLI 全自动；**现在不支持**，所以没有全自动路径。
- 浏览器辅助的最后一步永远是会员亲手点「发布」。全自动发出去有风控与审核的不可预期性，最后一击留给人最稳。
- 脚本不向任何第三方 API 发请求；能力矩阵只读本机 CLI 的 help。
