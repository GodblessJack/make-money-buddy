# 出处与许可证

## 收编来源

提示词库收编自团队自己的私有知识库 **`GodblessJack/talking-head-prompts`**
（GitHub，私有仓库，调研时 HEAD `19cbe21fccac4e6bb3d975cceda2a72f35e2c942`，2026-12-08 建）。
作者是 `GodblessJack`——与本仓库 `plugin.json` 的 `author`、公开仓库的所有者是同一个 GitHub 账号，
因此按**团队自有内容**处理，不是第三方作品。

| 维度 | 事实 |
| --- | --- |
| 仓库 | `GodblessJack/talking-head-prompts`，private，无 `.claude-plugin`、无脚本、无依赖 |
| License | **没有 LICENSE 文件**（`licenseInfo: null`），也没有单独的授权说明 |
| 体量 | 11 个 Markdown、约 100 KB、1082 行；无二进制、无字体、无图片 |
| 收编方式 | 全文随包（不改内容），放在本 skill 的 `references/`；根目录 `sources.md` 与 `references/sources.md` 是同一份内容的重复，只收一份 |
| 收编后的组织 | 新增 `index.json`（机器索引）、`retrieval.md`（检索规则与取舍）、`NOTICE.md`（本文件）；原 README 存档为 `references/library.md` |

收进来的文件：

- `references/template-talking-head.md`（口播 7 条全文）
- `references/template-interview.md`（访谈 3 条全文）
- `references/template-walking-vlog.md`（跟拍 4 条全文）
- `references/structure.md`（五段结构与音频驱动分工）
- `references/by-model.md`（7 个模型的写法差异）
- `references/failure-modes.md`（10 条踩坑与症状速查）
- `references/catalog.md`（全量分类索引，带出处链接；其中 41 条四列条目可检索）
- `references/sources.md`（来源溯源表 50 条与刷新方法）
- `references/library.md`（原 README 存档）

## 许可结论

- **可以随包**：内容由团队自己编写/整理，作者账号与本仓库同一所有者；没有第三方源码、
  没有需要单独授权的字体或图片。收编保留原文件与出处，README 存档、来源表都随包。
- **原库知识本身来自公开模板**：每条模板都在 `references/sources.md` 或模板条目里带溯源链接
  （GitHub repo、X 帖子、提示词网站）；这是原库的做法，MMB 原样保留。若原库某条模板的外部
  来源另有更严格的授权要求，需要产品负责人决定是保留出处、还是从发布包中撤下该条。
- **没有改动模板正文**：MMB 只加了索引与检索规则。唯一的文字改动是把原库说明里的「用 `WebFetch`
  现场抓取」改成 MMB 的离线规则（分类索引的链接只作出处，脚本与页面都不联网），并删掉指向维护者
  本机路径的「本仓库关联」；模板、结构、模型差异、踩坑与来源表的正文原样保留。

## 体积

`skills/zhizuo/mmb-tishici/` 约 **100 KB**（9 份参考 Markdown + 索引 + 脚本），随发布包进公开仓库，
不需要像提词器那样单独做资产策略；没有视频、字体、图片等大件。

## 需要产品负责人拍板

1. **团队自有内容的再分发确认**：原库没有 LICENSE 文件；虽然作者与 MMB 是同一账号，仍需产品负责人
   明确一句「这 100 KB 可以随 MMB 发布包发给会员」。
2. **外部来源的授权边界**：模板条目来自公开 GitHub / X / 提示词网站，原库逐条带链接；如果产品负责人
   要求逐条复核外部授权，需要指定哪些条目保留、哪些撤下（脚本与索引会同步改）。
3. **时效性**：模型能力矩阵是 2026-10 版；Sora 2 的 API 已于 2026-09-24 停服。2026-12-12 产品负责人决定：会员可见的说明里不再列出 Sora 2，原库的 prompt 只作风格参考。
