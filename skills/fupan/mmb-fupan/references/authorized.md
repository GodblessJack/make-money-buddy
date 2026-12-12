# 授权读取（Authorized）

复盘的第二条通道：只读会员**自己账号**的后台数据。决策见 [ADR-0001](../../../../docs/adr/0001-authorized-review-via-member-browser-session.md)
与它的 2026-12-10 修正段——**官方 CLI 为主力，浏览器已登录会话为补充，两条并行**。

## 四条硬纪律

1. **只读**：不发布、不修改、不点赞、不评论、不关注、不删除。浏览器通道只打开一页、只读内容，
   不点按钮、不填表、不提交。
2. **默认关闭、逐次显式开启**：每次读取前都要会员在对话里明确同意**当次**；同意只对这一次有效，
   MMB 不记住，也没有「以后都同意」。脚本没有收到 `--同意` 时**什么都不读**——不跑 CLI、不开浏览器，
   只打印风险说明。
3. **凭据不落盘、不输出**：不导出 Cookie、会话、令牌；不打印带 token 的直链；
   CLI 的登录状态由 CLI 自己管；落盘前过 `mmb/redact.py`。
4. **不绕过**：验证码、滑块、风控挑战一律不碰。平台不让读，就如实说清缺什么，
   并给出改用手工导出的路线（截图 / CSV，见 `references/data-format.md`）。

## 同意之前要说的话

脚本不带 `--同意` 时会打印下面这份说明，agent 用大白话讲给会员，问「这一次同意我读吗」：

- **能读什么**：抖音官方 CLI 读本账号作品列表（标题、发布时间，以及平台返回的播放、点赞、评论、
  分享、收藏这类统计）；浏览器只读读账号后台那一页上已经显示的作品数据。不读别人的账号。
- **风险**：平台可能把自动化访问当成异常，限制账号、让登录失效，或弹验证码 / 滑块。
  读取不改内容，但账号怎么判由平台决定；不同意就完全不用读。
- **读取失败怎么办**：CLI 没装给官方安装说明；没登录引导扫码；没权限 / 没数据如实说缺什么；
  Playwright 没装给安装说明；连不上已登录的浏览器给启动方法；被验证码挡住就停下，不硬闯。
- **不想授权怎么办**：用手工导出——会员自己从后台导出截图或 CSV，交给复盘。零授权、零风险。

## 抖音：官方 CLI

命令名：`douyin-open-cli`。本机没装时，脚本给官方安装说明与来源：

```text
https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
```

MMB 不替会员下载、不替会员安装。装好以后先确认：

```bash
douyin-open-cli --version
douyin-open-cli auth status
```

登录交给 CLI 自己（扫码 OAuth）：

```bash
douyin-open-cli auth login --begin      # 返回 pending 与二维码 PNG
# 把 data.qr_image_path 指向的 PNG 放进发给会员的同一条消息里，请他用抖音扫一扫
douyin-open-cli auth login --complete   # 会员回复「已确认」后检查一次
```

- 只有 `complete` 成功才算登录成功；`pending` 不算。
- 不打印、不保存、不转发 token 与私钥；不调用 `--debug-unsafe`。
- 登录过期就重新扫码，不伪造成功。

取数：

```bash
douyin-open-cli video list --count 20 --output json
```

- `--count` 一次 1–30 条；默认 20。
- 读取范围只有当前登录账号；不能拿它导出其他创作者的主页。
- 请求失败先看错误码：缺登录（`AUTH_REQUIRED` 等）给扫码说明；权限 / 范围问题如实说缺什么；
  超时或结果不确定不自动重发。

脚本认的返回形状（按官方接口的常见写法，实际以会员装的那版 CLI 为准）：

```json
{
  "ok": true,
  "data": {
    "item_list": [
      {
        "item_id": "7001000000000000001",
        "title": "作品标题",
        "create_time": 1765300000000,
        "statistics": {
          "play_count": 1200,
          "digg_count": 35,
          "comment_count": 6,
          "share_count": 2,
          "collect_count": 9
        }
      }
    ]
  }
}
```

- 作品数组认 `item_list` / `items` / `list` / `videos` / `aweme_list`。
- 统计字段认 `statistics` / `stats` / `metrics`（没有就退回作品对象本身），
  指标别名见 `mmb/shouquan.py` 的 `METRIC_ALIASES`。
- 认不出的统计字段跳过，不猜数字；一条都认不出时，如实说 CLI 没给出能复盘的数据。

## 小红书 / 视频号：浏览器只读

Playwright 是可选依赖，缺了不影响手工导出：

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
```

复用会员本机已登录的浏览器：

1. 完全退出日常浏览器。
2. 复制一份自己的浏览器配置到 `~/.mmb/browser-profile`（登录状态会一起带过去）。
   MMB 不读、不导出里面的 Cookie，只是让浏览器自己带着登录状态启动。
3. 用调试端口启动这份配置：

   ```bash
   # Linux
   google-chrome --remote-debugging-port=9222 --user-data-dir="$HOME/.mmb/browser-profile"
   # macOS
   "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --remote-debugging-port=9222 --user-data-dir="$HOME/.mmb/browser-profile"
   # Windows（PowerShell）
   msedge --remote-debugging-port=9222 --user-data-dir="$env:USERPROFILE\.mmb\browser-profile"
   ```

4. 在这个窗口里登录平台后台，确认能看到作品数据。

脚本只认这些后台域名（或用本机 `file://` 夹具做离线测试）：

| 平台 | 后台域名 | 只读的页面 |
| --- | --- | --- |
| 小红书 | `creator.xiaohongshu.com` | `/creator/…`、`/new/creator/…` 下的作品 / 数据页 |
| 视频号 | `channels.weixin.qq.com` | `/platform/…` 下的作品 / 数据页 |

路径也要在作品 / 数据页里；别的页面不打开。抖音不走浏览器：**官方 CLI 做不到时，明确说明缺什么，不偷偷切浏览器**。

只读的边界在代码里：对页面只调用 `goto`（打开）与 `content`（读内容），
不点击、不填表、不提交；只打开会员给的这一页，不逛别的页面。

提取逻辑认后台页面里的 `<table>`：表头有「作品 / 标题 / 视频 / 笔记」这类标题列，
以及「播放量 / 点赞量 / 评论量 / 分享量 / 收藏量」这类累计指标列；
带「率」「平均」「时长」的列不是累计数，跳过。数字里的千分位、百分号、`万` / `亿` 会归一化。
页面结构跟这个版本不一样时，如实说「没找到能复盘的数据表」，不猜。

## 数据点与落盘

两条通道都归一化成复盘的五项数据点：**日期、来源、指标、数值、口径**。

- **日期**是**取数日期**（哪一天读到的数）。
- **来源**写「官方 CLI：作品标题（作品 ID）」或「浏览器只读：平台「作品标题」」。
- **一条内容记录只记它对应的那一条作品**：按内容记录的标题（CLI 有发布链接时优先用链接里的作品 ID）
  或 `--作品 作品ID或标题` 过滤；对不上就停下来让 agent 指定，不把整个账号的作品都记进一条记录。
- **指标**是播放量、点赞量、评论量、分享量、收藏量这类中文名。
- **口径**写原始统计字段与「累计，取数时」；浏览器提取展示了 `万` / `亿` 的会注明页面原显示。
- 只追加进 `brain/shipin/<编号>.md` 的时间线；同样的观测（来源、指标、数值、口径都相同）
  **换一天再读到也不重复追加**；数值变了才留新的一条。
- 阶段推进到「复盘」，只前进、不倒退。
- 报告主稿必须标注来源是「官方 CLI」还是「浏览器只读」，并写清**这一次的取数日期**；
  脚本会查来源、也查日期对不对得上这次读取。

## 验证状况（2026-12-12，ticket 15）

- 离线测试覆盖：假 CLI（固定 JSON 夹具）的「检测 → 调用 → 归一化 → 数据点 → 报告」；
  假后台 HTML 的表格提取；Playwright 打开本机 `file://` 夹具（没装 Playwright 时跳过）；
  标题 / 错误信息里的 token 不落盘、不输出。
- **真实账号的真实会话读取没有做端到端**：这台机器的出口 IP 被平台门禁挡住（抖音弹登录 / 滑块），
  CLI 与 Playwright 的真实登录会话都没有在本机验证；真实 CLI 的返回字段若与上面的常见形状不同，
  需要在装了官方 CLI、能正常访问后台的机器上校准一次。
