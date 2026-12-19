# 访谈模板全文（精选层）

> 覆盖三类访谈：街头访谈（带货向）、播客主持、对白表演节拍（访谈/对话通用）。街头访谈完整方法论来自唯一专项 repo（mikefutia/street-interview-skill），其「问题阶梯」结构可复用于任何访谈脚本。

## 1. 街头访谈四段提示词链（问题阶梯法）

- **适用场景**：产品带货街头访谈——陌生人被拦下、回答尴尬问题、拿到产品、现场反应；60s 成片由 4 条 Seedance prompt 顺序生成拼接
- **目标模型**：Seedance 2.0
- **核心原则**：说服力来自「承认」而非产品——前两段严禁出现产品；受访者永远不说品牌名（品牌名只由镜头外采访者说）
- **四段问题阶梯**：

| 段 | 名称 | 内容 | 规则 |
|---|---|---|---|
| 1 | Concession（承认） | 问行为，不问产品。「昨天吃蔬菜了吗？」「上次补防晒是什么时候？」 | 诚实答案须有点尴尬，且让观众也中枪 |
| 2 | Dead product（死产品） | 问他们买过又弃用的旧方案。「试过 greens 粉吗？」「买过特大罐，像草味，还在柜子里」 | 异议处理伪装成好奇 |
| 3 | Handover（递入） | 产品第一次进入画面；对方须明显不信才接过 | 转折才有价值 |
| 4 | Ruling（裁决） | 与第 2 段的死产品对比后选这个，克制表达 | 品牌名由采访者说 |

- **Segment prompt 骨架**（每段同构）：

```text
Vertical 9:16, 15 seconds, one unbroken take. UGC style, iPhone handheld at
arm's length by the interviewer, chest height.

@image1 is the person being interviewed.        ← 段2起换 @video1 = 上一段结尾 2-4s

Beat 1 (0-5s) [3-4 full sentences, naming @image1 as subject, never a pronoun]
Beat 2 (5-10s) [3-4 sentences]
Beat 3 (10-15s) [3-4 sentences; leave the face clean — last frame is next segment's reference]

Sound: Two voices. Interviewer, off camera — [full voice description, restated
in full every segment]. Interviewee — [full voice description matching @image1].
[Ambience for the location, same density across all segments]. Unhurried rhythm,
real pauses.
Interviewer: "[short clipped question]"
Interviewee: "[longer hedged answer with filler and self-deprecation]"
```

- **写法红线**：
  - 节拍内用 `@video1`/`@image1` 称呼人物，不用代词（防脸漂移）
  - 每节拍 3-4 个完整句子——薄 prompt 是瑕疵来源
  - 禁词清单：`cinematic`、`bokeh`、`dolly`、`steadicam`、`color grade`、`dramatic lighting` 及一切暗示剧组/设备的词——这是一个手机一只手拍的画面
  - 对白用缩写、犹豫、自嘲、说一半重启；「Wait — hold on. That's... okay, that's actually good?」成立，「It's completely transformed my daily routine」毁掉一切
  - 引用链：段 1 只挂 `@image1`（生成的受访者图）；段 2 只挂 `@video1`（段 1 结尾 2-4s 裁剪）；段 3-4 挂 `@video1` + 产品实拍 `@image1`
  - 选角图生成要点：抓拍构图、毛孔/不均匀肤色/歪笑、平光阴天、服装写到磨损度；显式排除 logo/文字/墨镜/完美牙齿
- **溯源**：https://github.com/mikefutia/street-interview-skill（SKILL.md 原文）

## 2. 播客主持口播（完整 prompt）

- **适用场景**：播客/节目主持类口播——固定镜头、对麦克风说话
- **目标模型**：Veo 3
- **模板全文**（中文版，英文原文附后）：

```text
正面静态镜头，一名女性在书桌前主持播客，用低沉的语调轻声对着麦克风说话，低语。
她戴着耳机，微笑着说："自信？哦，亲爱的，我不走进房间——我像拥有 Wi-Fi 一样滑进去。"
柔和的影棚灯光，温馨、俏皮，充满赋权的播客能量。播客氛围。无字幕
```

```text
Front static shot, a woman hosts a podcast at a desk, speaking softly into a mic
with low tones, whispering. Wearing headphones, she grins and says: "Confidence?
Oh, honey, I don't walk into a room—I glide in like I own the Wi-Fi." Soft studio
lighting, cozy, playful, and empowering podcast energy. podcast vibe. no subtitle
```

- **占位符说明**：台词替换；结构四要素=正面静态镜头 + 麦克风低语 + 耳机 + 影棚灯光 + `no subtitle` 结尾——换台词即可复用整个结构
- **溯源**：https://github.com/songguoxs/awesome-video-prompts（案例 2）

## 3. 对话表演节拍（访谈/对话通用）

- **适用场景**：任何「一句话必须被听见」的场景——访谈对答、双人对话、对镜头发言；207 归档案例中 78 个带内嵌对白，16 个显式管理 lip-sync
- **目标模型**：Seedance 2.5 / 2.0
- **模板全文**：

```text
I want an acted scene with dialogue. [Characters: two former lovers meeting again
in a cafe on a rainy night.] [Lines: He says, you have not changed. She says,
neither have you.] [The mood moves from guarded to softening.] Using the prompt
template below, rewrite it into one ready-to-use Seedance video prompt for me:

#### Dialogue and performance beats

Declare the spoken language, tag the speaker, write the reaction as a causal
chain rather than a list of expressions, and close each beat with an explicit
end state.

Guidance:
- Declare the language on its own line before the line itself
  ("Natural English dialogue only"), and wrap the line in quotes so it is not
  read as scene description.
- With an uploaded audio track: state that lip sync follows the actual vocal in
  the audio rather than the written text; require closed lips during instrumental
  passages; restrict lip sync to ONE performer so background characters do not
  start mouthing.
- Write the reaction as a causal chain: hears it, brief pause to understand,
  expression starts to shift, body follows, residue of the previous expression
  lingers, then the next state. Listing eyebrows/eyes/nose/mouth separately
  produces sticker-style switching.
- Close every beat with an explicit end state line so the next beat has a
  defined starting point.
- For emotional states, specify the behaviour, not the symptom: not "blushing"
  (yields a uniform pink filter) but "eyes look away, mouth corner slips,
  speech slows, hand pauses" (yields shyness).

Structure:
1. Language and audio-source declaration, before any line
2. Speaker tags, one per character
3. Per beat: the causal reaction chain, then the line, then the end state
4. Global performance principles: what the character does and does not know
5. Negative: no voice-over, no silent gaps, no expression-sticker switching

Pitfalls:
- Continuous dialogue needs explicit `no silent moments and no voice-over`,
  otherwise the model delivers music plus a mouth moving.
- Proper nouns and digits garble most — move brand names and numbers into
  on-screen text added in post.
- Two characters speaking in the same beat splits the lip-sync budget. Give
  one the line, the other a physical reaction.
- A line longer than ~8 words in a 3-second beat will desync. Shorten the
  line before touching anything else.
```

- **占位符说明**：`[Characters]`/`[Lines]`/`[情绪弧线]` 三处替换即可让 AI 按结构重写成品 prompt
- **溯源**：https://github.com/LearnPrompt/awesome-seedance/blob/main/docs/templates/en/dialogue-performance-beats.md

---

## 未收录条目（索引降级）

- lanshu「90 年代纪录片访谈（sora-2）」「Wan 真实采访风（带环境音）」——具体条目在 repo prompts/ 子目录 → https://github.com/cclank/lanshu-awesome-ai-video-kit
- Filmora Veo3 街头访谈画廊 30+ 条（页面动态加载，静态抓取仅得 2 条示例）→ https://filmora.wondershare.com/ai-prompt/ai-street-interview.html
