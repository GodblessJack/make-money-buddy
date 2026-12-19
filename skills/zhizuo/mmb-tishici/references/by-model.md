# 各模型口播/访谈写法差异速查（by-model）

> 模型能力矩阵来自 lanshu 24 模型实测速查（2026-10 版）+ 各模型实测模板。选型口诀：口播带货选 Seedance/Kling，数字人对口型选 Wan/MiniMax H3，多人对话播客选 Veo 3.1。

## Seedance 2.0 / 2.5（字节 · 即梦底层 · 综合 SOTA）

- **能力**：60s 2K；音视频一次推理同步生成；lip-sync 覆盖 8+ 语言（含普通话/方言）；原生中文 ★★★
- **引用上限**：9 张参考图 + 3 段视频 + 3 段音频 = 12 文件同代——多模态引用是它的独门优势
- **5 层堆栈**（官方 6 要素公式的社区精简版，排序有权重）：
  `Subject → Action → Camera → Style → Constraints`
  Subject 先钉住重心 → Action 给运动锚 → Camera 第三锁定构图 → Style 靠后加风味 → Constraints 收尾兜底
- **引用语法**：
  ```
  @Image1 角色参考（保持精确面部特征与服装）
  @Image2 环境参考（匹配光线与色调）
  @Video1 运镜参考（复现运镜弧线）
  @Audio1 背景音乐（转场对齐节拍位置）
  ```
  每个上传文件必须在 prompt 里给显式角色——没有 @ 标签的图会被模糊处理，歧义产生平均化（画面糊掉的根源）。**首尾帧技术**：`@Image1` 首帧 + `@Image2` 尾帧，描述中间过程，模型自动插值连贯运动。
- **时间码分段多镜头**（单次 15s 生成内导播）：
  ```
  [0-4s]: wide establishing shot, static camera, ...
  [4-9s]: medium shot, slow push-in, ...
  [9-15s]: close-up, orbit shot, ...
  ```
  每个镜头写三件事：机位 + 人物动作 + 光线状态。15s 高潮弧线：wide → tighter → tight → closest。
- **口播关键灯光词**：`soft key from 45 degrees`（讨喜的 talking-head 打光）、`golden hour`（性价比最高的质量提升词）、`overcast daylight`（消除亮场闪烁）
- **降级词黑名单**：单独的 `cinematic`、`epic`、`amazing/beautiful/stunning`、`glow/glimmer/glints`（换 `steady intensity`）、无限定的 `fast`（只允许一个元素快）；写「感觉」的词模型无法渲染——写「看到什么」而不是「感到什么」
- **约束尾社区标准后缀**：`sharp clarity, natural colors, stable picture, no blur, no ghosting, no flickering`；正向约束（`avoid X` / `maintain Y`）比否定列表更可靠
- **Talking Head (UGC) 官方可运行示例**：
  ```
  15 seconds UGC style review video, filmed on smartphone, natural bedroom
  window lighting, casual handheld selfie angle, a young woman with brown
  hair pulled back, natural skin with visible texture, wearing a casual grey
  t-shirt, in her cozy bedroom, she holds a product up to the camera with
  genuine excitement, quick jump cut slightly closer angle, she applies it
  showing the texture, jump cut she leans into the camera with a natural
  smile, the lighting is soft natural daylight no ring light no filters,
  direct phone mic audio room ambience natural voice
  ```
- **迭代规则**：一次只改一个变量（机位/灯光/速度），2-3 个基线里选优再改下一个——同时改四个变量永远不知道哪个起了作用
- **溯源**：https://medium.com/@philipp.sch.3/prompt-bible-for-seedance-2-0-064dee13e11d（Prompt Bible）；https://github.com/ZeroLu/awesome-seedance

## Veo 3 / 3.1（Google DeepMind · 原生音频最强）

- **能力**：原生音频最强 ★★★★★ + 多人对话；148s chained；中文 ★★（中文口播弱项）
- **六要素结构**：`subject / action / setting / camera / lighting / timing`（X JulianGoldie 长文，⚠️ 登录墙摘要级：https://x.com/JulianGoldieSEO/article/2080501849715822956）
- **口播/访谈适配**：多人对话播客首选（原生多说话人）；台词直接写进 prompt 用引号包裹，结尾加 `no subtitle` 防 自动字幕；`no subtitle` 已成为社区约定收尾（见 template-interview.md 播客模板）
- **参考图**：Veo 3 仅文本+图像引用（无音频引用轨），音色靠 prompt 描述

## Kling 3.0 / 4.0（快手可灵 · 中文最强 lip-sync）

- **能力**：中文 ★★★★★（五模型最高）；图生视频 + 48fps 1080p；lip-sync S 级；2 分钟时长
- **Kling 4.0 新增**：omni reference 多引用叙事、match-cut 藏转场、9 语言 lip sync
- **口播/访谈适配**：中文口播带货首选；七要素结构 + 负面 prompt（`frozen lips, jittery eyes, warping fingers, plastic skin`）——Kling 有独立负面词槽，见 template-talking-head.md 模板 8
- **溯源**：https://videoai.me/blog/kling-ai-talking-head-prompts；lanshu 速查表

## MiniMax H3（音视频统一 reference · 与 pi-H3 同族）

- **能力**：音视频统一 reference、原生精准台词、口型自动同步（台词+口型不用分开管）；vlog/UGC 实测活跃
- **引用语法**：`<<<image_N>>>` 标签（见 template-walking-vlog.md 模板 2 实例）；人物/产品/场景各自锁定段落
- **结构惯例**（BeatAPI 550 条实测）：`FORMAT:` 画幅时长 → `STYLE:` 风格 → `PRODUCT/CHARACTER CONSISTENCY — CRITICAL:` 锁定段 → `SHOT-BY-SHOT` 时间码分镜 → `NEGATIVE PROMPT:` 否定块
- **与 pi-H3 的分工**：H3 的原生台词+口型同步适合「文字进 prompt 出声音」的轻量路径；pi-H3 音频驱动适合「已有配音/音色克隆」的精确路径。用 pi-H3 时 prompt 删台词段（见 SKILL.md 使用规则）
- **溯源**：https://github.com/BeatAPI/awesome-minimax-h3-prompts

## Wan 2.6 / 2.7（阿里通义 · 数字人 lip-sync 最准）

- **能力**：数字人 lip-sync 最准（lanshu 24 模型实测评价）；2.6 开源 / 2.7 最新；15s
- **R2V**（reference-to-video）：视频+图片+音频多引用——2.6 起支持
- **口播/访谈适配**：对口型数字人样本（新闻播报/采访风）lanshu 有实测条目；中文 ★★★
- **溯源**：https://github.com/cclank/lanshu-awesome-ai-video-kit（prompts/wan-2.6/ 与 methodology/13-六大模型公式速查.md）

## 即梦 AI（字节剪映）

- **能力**：即梦底层就是 Seedance 2.0；中文 ★★★★★；剪映集成；60s 2K
- **口播/访谈适配**：中文口播无脑选型入口；Feicai 双引用模板（template-talking-head.md 模板 3）即针对即梦系；写法与 Seedance 节完全通用
