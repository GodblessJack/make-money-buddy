# 口播 prompt 五段结构方法论

从 LearnPrompt/awesome-seedance（2786★，1000+ 溯源案例）、Medium《Prompt Bible for Seedance 2.0》与多处实测经验中提炼的公共骨架。所有口播类 prompt（含 UGC 带货、数字人、新闻播报）都可按这五段组装。

## ① 人物锁定段

分项描述，不要写成一句笼统的「一个年轻女性」：

- **脸型与五官**：round face with soft features / 高鼻梁 / 单眼皮……（挑 2-3 个最有辨识度的）
- **发型发色**：shoulder-length black hair, slightly wavy
- **服装**：plain white oversized t-shirt（口播带货常配「居家感」服装）
- **皮肤纹理**：natural skin texture with visible pores and slight imperfections（写「自然皮肤纹理」是去 AI 感的关键句）
- **年龄感**：mid-20s / mid-40s，配合状态描述而非仅数字

> 若使用参考图模型（Seedance/H3），改用引用式锁定：`[Image1] 为人物参考，全程保持同一人物的面部结构、发型与服装，不换脸`。

## ② 场景光线

- **自然窗光**：soft natural window light, bedroom or living room, daytime——UGC 口播默认选择
- **影棚三点光**：studio lighting, key light + fill light, podcast mic visible——访谈/播客类默认
- **手机闪光灯**：harsh phone flash at night——夜景街头访谈
- 光线要与「设备感」一致：手机自拍配窗光，影棚访谈配三点光，错配会立刻假

## ③ 镜头语言

歧义是口播 prompt 最高频失败点（见 failure-modes.md 第 1 条），写法必须消除歧义：

- **固定机位口播**：`camera completely static, tripod-locked, subject centered, medium close-up`——明确写「完全不动」
- **手持自拍口播**：`front-facing phone selfie view, arm's length distance, slight handheld shake`——明确「手臂长度距离」，防止 AI 把手伸向镜头
- **跟拍/vlog**：`handheld follow shot from behind / side tracking shot`，见 template-walking-vlog.md
- 焦段提示：`shot on phone camera, slight wide angle` 增强 UGC 真实感

## ④ 台词内嵌节拍流

把每句台词绑定到动作节拍上，而不是把台词堆在结尾：

```
0-2s: [人物对镜头微笑，举起产品] "大家好，今天给你们看一个我用了两周的东西"
2-6s: [镜头切近，手指产品细节] "最让我意外的是这个部分……"
6-10s: [人物转向窗户光，展示使用动作] "你们看这个效果——"
```

要点：
- 每个节拍 = 动作 + 台词 + 可选镜头切换
- 台词口型对不齐（lip-sync 滑动）时，**删短句子，不要加形容词补救**（LearnPrompt 490+ 复测经验）
- 配合 pi-H3/MiniMax H3 时台词不写进 prompt：台词由音频链路驱动（见下方分工原则），节拍流只写动作与镜头

## ⑤ 约束尾

固定收尾，逐项写全：

```
9:16 vertical, 15 seconds, realistic hands, consistent face throughout,
no subtitle, no watermark, native audio with room ambience
```

- 画幅：口播带货/短视频 9:16，解说/播客 16:9
- `realistic hands`：手部畸形高频翻车点的保险句
- `consistent face throughout`：跳剪/多节拍时防换脸
- `no subtitle`：模型爱自动加字幕，口播类几乎都要写

## 与音频驱动模型的分工（pi-H3 / MiniMax H3）

**prompt 管「人怎么演」，H3 管「嘴怎么动」。**

- prompt 负责：人物锁定、场景光线、镜头语言、动作节拍、约束尾
- H3 音频链路负责：台词的语音与口型（`<d>` 标签驱动）
- 因此用 pi-H3 生成口播时：从模板中摘出 ①②③⑤ 段 + ④ 的动作部分，台词段删除，音频直接喂给管线

## 反模式（三条）

1. **镜头语言歧义**：「近距离自拍、双手做各种自然手势」→ AI 把手伸向镜头。改为「镜头不动、保持照片原距离、手放低」。
2. **形容词堆砌代替删句**：口型滑了加「清晰发音」等形容词无效，删句才有效。
3. **台词与口型脱节**：台词写在 prompt 末尾而不内嵌节拍，模型会让人物「说完就闭嘴」或口型乱飞。

---

**溯源**：
- 本文库调研底稿在团队另一个私有仓库（`minimaxH3`），不随 MMB 发布包；本文件是随包的溯源记录。
- LearnPrompt/awesome-seedance：https://github.com/LearnPrompt/awesome-seedance
- Medium《Prompt Bible for Seedance 2.0》：https://medium.com/@philipp.sch.3/prompt-bible-for-seedance-2-0-064dee13e11d
