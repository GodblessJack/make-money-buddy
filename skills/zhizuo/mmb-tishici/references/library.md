> 存档说明：这是原知识库 `GodblessJack/talking-head-prompts` 的 README，随包保留以存出处。
> 原文里的安装方式（`cp -r`）与「用 WebFetch 现场抓取」的步骤 MMB 不照做：MMB 的模板全文随包，
> 分类索引的链接只作出处，全程离线。检索规则见 `retrieval.md`。

# talking-head-prompts — 口播/访谈视频提示词知识库

面向 Claude Code 的 skill 形态知识库：收录**人物出镜类** AI 视频提示词——口播（含 UGC 带货口播）、访谈（街头访谈/播客/纪录片访谈）、走路跟拍/vlog。精选模板全文内化、离线可用，另附全量分类索引（MMB 不联网抓取，链接只作出处）。

## 安装

```bash
# 复制到 Claude Code 全局 skills 目录
cp -r talking-head-prompts ~/.claude/skills/

# 之后在任意对话中提到「口播 prompt」「访谈视频」「talking head」等即自动触发
```

## 结构

```
talking-head-prompts/
├── SKILL.md                      # 触发描述 + 三级检索路由 + 五段结构速记
└── references/
    ├── structure.md              # 口播 prompt 五段结构方法论（与音频驱动模型的分工）
    ├── template-talking-head.md  # 口播模板全文 ×7（UGC 六段/数字人 persona/双引用/H3 分镜等）
    ├── template-interview.md     # 访谈模板全文 ×3（街头访谈问题阶梯/播客主持/对话节拍）
    ├── template-walking-vlog.md  # 跟拍模板全文 ×4（handheld vlog/前后摄翻转/mockumentary）
    ├── failure-modes.md          # 踩坑 ×10（含实测数据 + 症状速查表）
    ├── by-model.md               # 模型差异 ×6（Seedance/Veo3/Kling/H3/Wan/即梦）
    ├── catalog.md                # 全量分类索引（58 条，带链接可现场抓取）
    └── sources.md                # 来源溯源表（50 条，含刷新方法）
```

## 三级检索路由

1. **命中精选层**（口播/访谈/跟拍）→ 直接读对应 template 文件拿全文，零网络依赖
2. **未命中** → 读 `catalog.md` 按分类定位 → 链接只作出处（MMB 不联网抓取），用条目说明 + 五段结构自行组装
3. **索引也无** → 回退 `structure.md` 五段结构 + `by-model.md` 模型差异自行组装

## 模板条目格式

每条模板统一包含：适用场景 / 目标模型 / 模板全文（占位符原样保留）/ 占位符说明 / 溯源链接。

## 与音频驱动模型（pi-H3 / MiniMax H3）的分工

**prompt 管「人怎么演」，H3 管「嘴怎么动」**：prompt 负责人物锁定、场景光线、镜头语言、动作节拍、约束尾；台词的语音与口型由音频链路驱动。配合 pi-H3 使用时，从模板摘 ①②③⑤ 段 + ④ 的动作部分，台词段删除。

## 来源与版权

全部内容来自公开发布的 prompt 模板（GitHub repo、X 帖子、提示词网站），每条带溯源链接；X 帖子正文因登录墙标注「未经直接核验」。完整来源清单与刷新方法见 `references/sources.md`。调研底稿含 30+ repo 评测与 star 实测。

## 刷新

按 `references/sources.md` 头部说明重跑：GitHub API 核对 star → 抓 raw 更新模板 → 对照 catalog 检查失效链接。
