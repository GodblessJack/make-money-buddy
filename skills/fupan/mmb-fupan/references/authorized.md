# 授权读取（Authorized）

复盘的第二条通道：直接读取会员**自己账号**的后台数据。决策见 [ADR-0001](../../../../docs/adr/0001-authorized-review-via-member-browser-session.md)——
**三个平台默认都打开会员登录着的浏览器提取数据，官方 CLI 留作可选备选**，哪条路通走哪条。

## 使用原则

1. **目标导向**：以拿到会员目标作品的真实后台数据为准；浏览器提取、官方 CLI、手工导出（截图/CSV）三种通道按实际情况选用。
2. **精准匹配单条作品**：按内容记录的标题、发布链接或 `--作品` 只留对应的那一条作品，不把整个账号的全部作品混进同一条记录。
3. **日志与落盘脱敏**：落盘前过 `mmb/redact.py`，保持记录与报告干净整洁。
4. **失败明确兜底**：页面没登录、结构变了或缺少工具时，用中文说清缺什么，方便切换到其他通路或手工导出（截图 / CSV，见 `references/data-format.md`）。

## 三个平台：浏览器提取（默认）

Playwright 是可选依赖，缺了可直接安装或退回手工导出：

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
```

复用会员本机已登录的浏览器：

1. 完全退出日常浏览器。
2. 复制一份自己的浏览器配置到 `~/.mmb/browser-profile`（登录状态会一起带过去）。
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

脚本识别的后台域名（或用本机 `file://` 夹具做离线测试）：

| 平台 | 后台域名 | 默认打开的作品页 | 识别的页面路径 |
| --- | --- | --- | --- |
| 抖音 | `creator.douyin.com` | `https://creator.douyin.com/creator-micro/content/manage`（作品管理） | `/creator-micro/content/…`、`/creator-micro/data/…` 下的作品 / 数据页 |
| 小红书 | `creator.xiaohongshu.com` | `https://creator.xiaohongshu.com/new/note-manager`（笔记管理；旧的 `/creator/notes` 已失效，会跳回首页） | `/new/note-manager`、`/new/data/…`，以及原有的 `/creator/…`、`/new/creator/…` |
| 视频号 | `channels.weixin.qq.com` | `https://channels.weixin.qq.com/platform/post/list`（视频管理） | `/platform/…` 下的作品 / 数据页 |

### 影子区域（shadowRoot）也一起读

视频号后台用「无界（wujie）」框架：脚本在里层框跑，内容画在最外层 `<WUJIE-APP>` 的 `shadowRoot` 里，
只读 `page.content()` 读不到。MMB 用 `page.evaluate` 把最外层 HTML 与所有带 `shadowRoot` 元素的
`shadowRoot.innerHTML` 一并拼出来再提取。

### 读法：卡片优先，表格兜底

三个平台的真实作品列表都是**卡片**，不是表格。提取入口按平台先走各自的卡片读法，认不出卡片时
回退页面里的 `<table>`：

| 平台 | 卡片 | 标题 | 时间 | 指标 |
| --- | --- | --- | --- | --- |
| 抖音 | 最外层 `creator-work-card-*`（类名带哈希后缀、不含 `__`） | `creator-work-card__title-*` | `creator-work-card__publish-*`（如「2026年12月09日 19:14」，后面的「流量减少」这类状态标签只取日期） | `creator-work-card__metrics-*` 下成对的 `metric-label-*` / `metric-value-*`：播放、点赞、评论、分享、收藏，以及完播率、2秒跳出率、吸粉量等页面上出现的全部指标 |
| 视频号 | `post-feed-item` | `post-title` | `time-label` | `post-data` 下 5 个 `data-item` 里的 `count`，顺序固定：浏览、点赞、评论、转发、推荐 |
| 小红书 | `note-card` | `note-card__title` | `note-card__row--time`（如「2024-09-15 17:17」） | `note-card__row--stats` 下 5 个 `note-card__stat`，顺序固定：观看、评论、点赞、收藏、分享（只有图标没有文字，按位置认） |

- 类名带哈希后缀的按前缀认（`creator-work-card__title-<哈希>` 这类）。
- 五个累计指标归一成复盘的叫法：浏览 / 观看 / 播放 → 播放量，点赞 → 点赞量，评论 → 评论量，
  分享 / 转发 → 分享量，收藏 → 收藏量；视频号的「推荐」记成推荐量；率类与其余指标（完播率、
  2秒跳出率、吸粉量、弹幕、封面点击率、平均播放占比）照页面自己的叫法记。
- 数字里的千分位、`万` / `亿`、百分号会归一化（`1.2万` → `12000`，口径里注明页面原显示）。
- 表格兜底：表头有「作品 / 标题 / 视频 / 笔记」这类标题列，以及「播放量 / 点赞量 / 评论量 /
  分享量 / 收藏量」这类累计指标列；带「率」「平均」「时长」的列不是累计数，跳过。
- 页面结构变了、卡片与表格都认不出时，如实说「没找到能复盘的作品数据」，不猜。

## 抖音的可选备选：官方 CLI

装了官方 CLI `douyin-open-cli` 时，抖音也可以走它。本机没装时，脚本给官方安装说明与来源：

```text
https://lf-aihub.douyinpic.com/obj/developer/douyin-open-cli/douyin-open-cli-installation-guide.md
```

不装也没关系，抖音默认走上面的浏览器提取。装好以后先确认：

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
  超时或结果不确定不自动重发。CLI 读不到的，改走浏览器只读或手工导出都可以。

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

## 账号台账模式（一次读多条作品）

会员要账号级台账时用 `--台账`：

```bash
# 浏览器只读（默认主路，三平台）
python3 fupan.py --台账 --授权 browser --平台 抖音 --页面 <后台作品列表地址> [--保存] [--标签 作品=标签1,标签2 …]
# 抖音官方 CLI（仅可选备选）
python3 fupan.py --台账 --授权 cli --平台 抖音 [--保存] [--数量 20] [--标签 …]
# 会员多条导出（CSV/TSV，标题列必填）
python3 fupan.py --台账 --导入 作品导出.csv --平台 抖音 [--保存] [--标签 …]
```

- 浏览器只读打开后台作品列表页（卡片优先，`<table>` 兜底），一次提取多条作品；不从只支持抖音 CLI 的路子绑死。
- 保存时按**作品 ID 优先、标题其次**匹配 `brain/shipin/` 的内容记录；没有的新建，新作品阶段直接是「复盘」。
  同一批里出现重复对不上、或大脑里有多条同名记录时拒绝写入，不猜不串。
- 结构化字段写进内容记录 frontmatter：标题、平台、发布链接、作品 ID、发布日期、播放量、点赞量、收藏量、
  转发量、评论量、点赞收藏比、同类对比、数据来源、取数日期、标签；时间线只追加。
- 点赞收藏比 = 点赞 ÷ 收藏；收藏为 0 或缺指标写「未获取」。
- 同类对比：大脑 `duibiao/` 里已拆解的同赛道对标视频公开互动数据中位数优先；没有就用会员自己账号同标签/同赛道
  视频的中位数；都没有写「数据不足」。文本里标来源与取数日期。
- 标签由 agent 用 `--标签` 传入；不传时保留已有标签、新作品按标题关键词自动打基础标签。工作台台账页点改标签走
  同源接口 `/api/fupan/tags` 写回大脑，服务端校验同源、记录编号与标签合法性。
- 每日主动抓取本期不做；账号台账是随时刷一次的读取。

## 数据点与落盘

两条通道都归一化成复盘的五项数据点：**日期、来源、指标、数值、口径**。

- **日期**是**取数日期**（哪一天读到的数）。
- **来源**写「浏览器只读：平台「作品标题」」或「官方 CLI：作品标题（作品 ID）」。
- **一条内容记录只记它对应的那一条作品**：按内容记录的标题（CLI 有发布链接时优先用链接里的作品 ID）
  或 `--作品 作品ID或标题` 过滤；对不上就停下来让 agent 指定，不把整个账号的作品都记进一条记录。
- **指标**是播放量、点赞量、评论量、分享量、收藏量这类中文名；卡片上的率类指标照页面的叫法记。
- **口径**写页面上的标签 / 原始统计字段与「取数时」；展示了 `万` / `亿` 的会注明页面原显示；
  认得出发布日期的会注明「作品发布于」。
- 只追加进 `brain/shipin/<编号>.md` 的时间线；同样的观测（来源、指标、数值、口径都相同）
  **换一天再读到也不重复追加**；数值变了才留新的一条。
- 阶段推进到「复盘」，只前进、不倒退。
- 报告主稿必须标注来源是「浏览器只读」还是「官方 CLI」，并写清**这一次的取数日期**；
  脚本会查来源、也查日期对不对得上这次读取。

## 验证状况（2026-12-14，ticket 42）

- **卡片读法按三个真实后台页面校准**：2026-12-13 用产品负责人登录着的浏览器只读抓下三个平台的作品
  列表页（样本只留在本机，不进仓库），按它各写一种卡片读法——抖音 5 张、视频号 20 条、小红书 10 张
  离线跑提取器都能读出来；测试全部用**照结构另造的脱敏 HTML 夹具**，不含任何真实账号数据。
- 离线测试覆盖：三个平台的卡片提取（中文「万」与百分比的数值解析、发布日期解析、`want` 过滤、
  卡片外的干扰数字不读进来）；影子区域只读拼接（视频号卡片画在 shadowRoot 里也能读出来；拼快照的
  JS 机械核对严格只读）；抖音创作者中心地址放行；小红书新地址放行；没有卡片的页面回退 `<table>`；
  假 CLI（固定 JSON 夹具）的「检测 → 调用 → 归一化 → 数据点 → 报告」；Playwright 打开本机 `file://`
  夹具（没装 Playwright 时跳过）；标题 / 错误信息里的 token 不落盘、不输出。
- **真实登录会话的端到端读取没有在这台机器上跑通**：本机出口 IP 被平台门禁挡住，Playwright 连真实
  后台的整条链路（登录态 → 只读快照 → 卡片提取 → 落盘）没有在本机验证；真实 CLI 的返回字段若与上面的
  常见形状不同，需要在装了官方 CLI、能正常访问后台的机器上校准一次。
