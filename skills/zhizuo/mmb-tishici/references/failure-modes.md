# 口播/访谈 prompt 踩坑清单（failure-modes）

> 每条格式：症状 → 根因 → 修法。按「预打补丁」原则，核心补丁语句默认加上，不要等出问题才加（预打补丁显著降低重抽率）。

## 1. 手伸向镜头

- **症状**：prompt 写「近距离自拍、双手做各种自然手势」→ AI 把手伸向镜头怼脸
- **根因**：镜头语言歧义——「自拍+手势」让模型自由解释镜头与人体的关系
- **修法**：「镜头不动、保持照片原距离、手放低」；自拍类写明 `arm's length distance, camera completely static`
- **溯源**：https://x.com/ai_xiaomu/status/2122653224997937307（⚠️ X 登录墙，正文未经直接核验，转写自调研摘要）

## 2. 口型滑动（lip-sync desync）

- **症状**：台词说到后半口型对不上、人物「说完就闭嘴」或嘴乱动
- **根因**：一句台词超过 ~8 个词塞进 3 秒节拍必 desync；台词与动作节拍脱节
- **修法**：**删短句子，不要加形容词补救**（「清晰发音」等形容词无效）；每句台词内嵌到说出它的节拍；一个节拍只给一个人台词（两人同拍分掉 lip-sync 预算，另一个给肢体反应）；模型自带的 lip-sync 用上传音频轨驱动时写明 `lip sync follows the actual vocal in the audio rather than the written text` + 器乐段闭唇
- **溯源**：https://github.com/LearnPrompt/awesome-seedance（ugc-creator-review / dialogue-performance-beats 两模板 Pitfalls）

## 3. 中文口型漂移

- **症状**：中文台词口型按英文音素动，对不上
- **根因**：模型默认英文音素表
- **修法**：精确指定语言口音（`Mandarin, Taiwan accent`）+ 音节级同步（`Lip-sync precise to each Mandarin syllable`）+ 放慢语速 + 缩短句子；补丁句：`Mouth movement strictly synchronized to dialogue per shot — closed and still otherwise.`
- **溯源**：https://github.com/Simon-ByteBrewer/sd2.5--Enhanced-Human-Likeness

## 4. 画面冒出乱码文字 / logo

- **症状**：画面里浮现象不清的文字、错误 logo、UI 元素
- **根因**：单条 `NO text` 会被软性理解；模型倾向「填充」细节
- **修法**：**负面轰炸堆 6 条以上**（实测：1 条否定 → 47% 出现乱码文字；3 条 → 18%；6 条以上 → 0%，N=12），且镜头块内和提示词结尾各写一遍（结尾重读，近因效应激活强度约 3 倍）；每条 NO 配正向替代（只说不要会留真空，模型用变体填回来）；真需要屏幕文字→HTML 做版截图当首帧或后期叠加，**永不指望模型写对**（专有名词和数字是生成台词里最不可靠的部分）
- **溯源**：https://github.com/Simon-ByteBrewer/sd2.5--Enhanced-Human-Likeness；LearnPrompt dialogue-performance-beats

## 5. 跨镜头人脸漂移

- **症状**：多段/多镜头生成后同一人物变脸
- **根因**：人物描述内联埋在各镜头里，被当叙事细节而非全局事实
- **修法**：**三段锁定**（角色/场景/声音）提到镜头脚本之前的独立区块——实测置顶区块 7 镜头一致性 92 分，同样细节内联写掉到 68 分；结尾重申；分段间加 `Same room as Segment A.`
- **溯源**：https://github.com/Simon-ByteBrewer/sd2.5--Enhanced-Human-Likeness

## 6. 「一眼 AI」+「一眼广告」双死穴

- **症状**：塑料皮肤/崩手/假光（一眼 AI）；棚拍光/干净台面/完美构图（一眼广告）
- **根因**：模型默认审美偏美颜+棚拍；通用灯光（均匀受光）不存在于现实
- **修法**（四大支柱）：①混合光源——指定色温+方向+质感，`cool daylight from window camera-left + warm overhead lamp, uneven shadows, no fill light`（禁 `professional lighting/studio lighting/三点布光`）；②场景塞带使用痕迹的杂物，禁 `clean background`；③皮肤主动要毛孔——`Skin shows natural texture with pores and subtle imperfections` + `NOT AI-art aesthetic, NOT 3D render` 两句都要；④声明手机拍摄——`shot on iPhone, slight motion blur, handheld shake, lens smudge`
- **溯源**：https://github.com/Simon-ByteBrewer/sd2.5--Enhanced-Human-Likeness

## 7. 街头访谈「穿帮词」泄漏

- **症状**：生成的「街头实录」看起来像付费广告片
- **根因**：prompt 含 cine 词汇——`cinematic`、`bokeh`、`dolly`、`steadicam`、`color grade`、`dramatic lighting`、`anamorphic` 等词自带剧组/设备暗示
- **修法**：全面禁用上述词表；构图故意稍偏（subject off-center，偶发 mid-shot 小修正）——干净构图是「有人付钱」的最大破绽；光线写 `overcast daylight`
- **溯源**：https://github.com/mikefutia/street-interview-skill

## 8. 手持真实感与电影感混用

- **症状**：想要手机实拍感却得到塑料质感画面
- **根因**：同一 prompt 同时要求 `handheld authenticity` 和 `4K cinematic lighting`——两种光逻辑打架
- **修法**：二选一；选手机感则同时显式关修饰：`no cinematic emulation, no stabiliser, no beauty filter, no skin smoothing`；命名设备时代（`mini DV camcorder` / `iPhone 16 Pro` / `VHS`）比写 `realistic` 更有效——具名设备自带整套光学特征
- **溯源**：https://github.com/LearnPrompt/awesome-seedance（handheld-ugc-vlog Pitfalls）

## 9. 内容过滤拒稿

- **症状**：Seedance prompt 被平台拒（mitte.ai 统计约 37% 的 Seedance 2 prompt 因内容过滤被拒）
- **根因**：触发词误伤（人体描述、品牌、功效词等被过滤规则命中）
- **修法**：规避写法见原帖；⚠️ X 登录墙，正文未经直接核验，具体规避词表请查原帖或 lanshu 各模型过滤说明
- **溯源**：https://x.com/mitte_ai/status/2026254164481716476

## 10. 症状 → 修复速查表

| 症状 | 一句话修复 |
|---|---|
| 手伸向镜头 | 镜头完全不动 + 保持原距离 + 手放低 |
| 口型对不上 | 删短台词句（≤8 词/节拍），别加形容词 |
| 中文口型漂 | 指定 Mandarin 口音 + 音节级同步 |
| 乱码文字/logo | 负面轰炸 ≥6 条，块内+结尾各一遍 + 正向替代 |
| 跨镜头变脸 | 三段锁定置顶 + 结尾重申 + `Same room as Segment A.` |
| 一眼广告感 | 混合光 + 塞杂物 + 偏心构图 + 声明手机拍摄 |
| 皮肤塑料感 | 毛孔纹理正向句 + NOT AI-art 否定句，都要 |
| 眼神闪烁 | `Eyes remain stable and focused without flickering` |
| 手指不对 | `Hands have natural anatomy with five fingers` + 改简单手势 |
| 街拍像广告 | 禁 cine 词表 + 构图故意偏 + 阴天光 |
| 分段背景漂移 | `Same room as Segment A.` + 转场 0.6-0.8s |
| 台词专有名词乱 | 品牌名/数字移到后期字幕，台词里删掉 |

**重抽 3 次仍失败**：问题可能不在 prompt——换生成档位 / 换分辨率 / 换参考图 / 换模型。
