# 口播模板全文（精选层）

> 使用方式：直接复制模板全文，替换占位符即可用。每条标注目标模型；配合 pi-H3/MiniMax H3 使用时，删除台词段、由音频链路驱动（见 structure.md 分工原则）。
> 台词内嵌节拍是所有口播模板的公共核心；口型滑动翻车先查 `failure-modes.md`。

## 1. UGC creator review 六段结构（带货口播标准模板）

- **适用场景**：带货 review / creator 口播——人物拿取、旋转、试穿产品且产品全程保持一致
- **目标模型**：Seedance 2.5 / 2.0（结构适用于所有参考图模型）
- **证据强度**：16 个归档案例支撑（LearnPrompt 490+ 跨模型复测）
- **模板全文**：

```text
I want a UGC creator review that sells a product. [My product is a bottle of shampoo;
I am sending you the product photos.] [On camera: a woman with long hair, talking while
she uses it in front of the bathroom mirror.] Using the prompt template below, rewrite
it into one ready-to-use Seedance video prompt for me:

#### UGC creator review with spoken lines

A creator unboxes, handles and endorses a product on camera. Two independent locks are
needed — one on the person, one on the product — and the spoken lines are welded into
the actions.

Guidance:
- Lock the product separately from the person and decompose it into parts (frame shape,
  lenses, hinges, colours, materials, proportions; lock the retail box and case as
  their own references).
- Put each line inline at its moment — the line lands on the second the creator does
  the action, not in a separate dialogue section.
- Write the copy as first-person sensation rather than ad language:
  "The finish feels amazing, and they're incredibly lightweight", not a slogan.
- End on a fixed two-part hero beat: the product alone in frame, then the creator
  holding it and looking at the camera.
- Add `realistic hands` explicitly — product handling is where finger count fails.

Structure:
1. Character lock paragraph (face, hair, makeup, skin tone, proportions, full outfit)
2. Product lock paragraph, structurally decomposed
3. Setting and light: room, time of day, handheld smartphone feel
4. Beat flow: unbox, detail rotation, wear or use, mirror or camera check, place-back
5. Spoken lines placed inline at the beat where they are said
6. Requirements tail: aspect ratio, duration, realistic hands, no logos or watermarks

Pitfalls:
- Never hold a macro shot on printed label text (it renders garbled).
- Don't ask the creator to walk and do fine product manipulation in one beat — split them.
- When lip sync slips, cut the sentence rather than adding lip-sync adjectives.
- Never request on-screen slogans; leave a clean tail frame and add text in post.
```

- **占位符说明**：`[product ...]` 产品名与参考图说明；`[On camera: ...]` 人物一句话锁定（配合六段结构第 1 段展开）
- **溯源**：https://github.com/LearnPrompt/awesome-seedance/blob/main/docs/templates/en/ugc-creator-review.md

## 2. 数字人口播 persona 模板（固定主播全流程）

- **适用场景**：固定数字人主播口播（同一人物反复出镜），一条照片+一段话→成片；≤15s 分段生成
- **目标模型**：Grok Video 1.5（结构适用于所有图生视频+lip-sync 模型；与 pi-H3 音频链路互补）
- **模板全文**（persona.json 中的 prompt_template，`{}` 为运行时变量）：

```text
The young woman in {ref} talks straight into her phone's front camera, same selfie
framing, lighting and outfit as the reference, like a friendly Chinese tech vlogger
{purpose}: {act}. Handheld selfie feel with only a very slight natural sway. She
speaks Mandarin Chinese, clearly lip-synced, in a {voice}:
"{line}"
Sound: only her voice and quiet room tone, no music, no subtitles, no on-screen text.
```

- **占位符说明**：`{ref}` 参考图（正脸、闭嘴、头发不挡脸的一帧）；`{purpose}` 本条口播目的；`{act}` 动作集（例：`warm eye contact, expressive face, natural hand gestures` / 解说态 `calm explaining tone, small nods, occasionally glancing down as if reading a screen, small pointing gestures` / vlog 态 `relaxed lifestyle vlogger sharing a favorite tool, natural small head tilts and nods`）；`{voice}` 音色描述（例：`young friendly female voice, clear and patient but lively, natural pace`）；`{line}` 台词
- **横屏演播室变体**（同一 repo 的 16:9 主播模板）：

```text
The man in {ref} talks straight to the camera, same framing, gray studio backdrop,
navy polo shirt, glasses and soft lighting as the reference, like a friendly tech
blogger {purpose}: {act}. Locked-off camera, no zoom. He speaks {language}, clearly
lip-synced, in a {voice}:
"{line}"
Sound: only his voice and quiet room tone, no music, no subtitles, no captions,
no on-screen text of any kind.
```

- **工程要点**（同 repo 实测）：口播按 **≤15s 分段**生成再拼接；新闻播报态只需换 voice 为 `deep, serious male TV news-anchor voice`；多语言台词**提前翻好再写进提示词**（实测 whisper 回听准确率 en/ja/fr/es 100%、ko 94%、ar 99%）；配音纠错只替换读错的分句并拉伸到原时长，保证口型不滑
- **溯源**：https://github.com/andyhuo520/digital-human-koubo（persona.json 全文见 repo `skills/digital-human-koubo/persona.json`）

## 3. 数字人双引用模板（人物参考 + 音频参考）

- **适用场景**：给参考人物喂一段音频让其自然说出台词（音色随音频）
- **目标模型**：即梦/Seedance 系
- **⚠️ 正文未经直接核验（登录墙），结构以搜索摘要为准**
- **模板全文**（摘要转写）：

```text
根据【人物参考】生成人物口播视频，使用【音频参考】作为音色参考，让人物自然说出
下方指定的完整台词。保留真实皮肤纹理、面部结构、年龄感，全程保持角色一致性。
```

- **占位符说明**：【人物参考】上传人物照片；【音频参考】上传音色样本；台词写在 prompt 末尾（配合 pi-H3 时台词省略、音频走管线）
- **溯源**：https://x.com/zhu185178/status/2129121005570605153

## 4. 音频驱动开口一句话模板（最简同构）

- **适用场景**：参考人物 + 场景参考 + 音频，三引用一句话搞定（与 pi-H3「音频是输出」思路直接同构）
- **目标模型**：Seedance 2.0
- **模板全文**：

```text
[Image2] is in the interior of [Image1] where he is kept the style of [Image2],
but the realism of [Image1] remains. He says [Audio1].
```

- **占位符说明**：`[Image1]` 场景照片（提供真实感）；`[Image2]` 风格化人物图（保持人物画风）；`[Audio1]` 台词音频
- **溯源**：https://github.com/ZeroLu/awesome-seedance（§4.2）；原出处 Replicate Blog：https://replicate.com/blog/seedance-2

## 5. UGC creator review 完整分镜范例（墨镜 · 15s/9:16）

- **适用场景**：模板 1 的完整落地范例——人物锁定+产品锁定+逐秒分镜+台词内嵌
- **目标模型**：MiniMax H3（音频台词原生口型同步；结构与模板 1 完全一致）
- **模板全文**（节选关键段，完整 15s 分 8 个 shot）：

```text
Use the attached girl as the exact character reference. Preserve her facial identity,
facial features, eye color, long wavy brown hairstyle, makeup, skin tone, body
proportions, jewelry, and overall appearance consistently across every shot.

Use the attached sunglasses as the exact locked product reference. Preserve the black
oval-shaped frames, dark lenses, gold detailing at the temples, hinge structure,
proportions, materials, and finish exactly. The sunglasses must remain identical in
every frame.

Create an ultra-realistic luxury UGC creator review filmed entirely in an elegant
modern lounge area, not a bedroom: cream boucle sofa, marble coffee table, elegant
floor lamp, large windows, warm late-afternoon sunlight entering from the side.

STORYBOARD — 15 SECONDS

SHOT 1 — 0–2 sec | Casual introduction
Medium handheld smartphone shot. She sits on the sofa, sunglasses box on the table,
looks into camera with a genuine smile and says:
"Okay, these are way nicer than I expected."

SHOT 2 — 2–4 sec | Picking up the packaging
She leans in and picks up the box, turns it toward the lens, opens it. She says:
"Even the little details feel so well done."

SHOT 3 — 4–6 sec | Case reveal
Close-up from slightly above her hands revealing the leather case inside.

SHOT 4 — 6–8 sec | Sunglasses reveal
She removes the sunglasses; cut to macro product shot, slowly rotate to show front
frame, lenses, gold temple detail, hinges. She says:
"And they're ridiculously light."

SHOT 5 — 8–10 sec | Putting them on
Medium shot; she puts them on naturally, adjusts the temples, subtle confident smile.

SHOT 6 — 10–12 sec | Sunlight test
She stands by the window wearing them; smooth handheld follow; angles her face so
the lenses catch realistic reflections. She says:
"They actually feel this good on."

SHOT 7 — 12–14 sec | Lifestyle moment
She walks back to the sofa, removes and places them beside the case on the table.

SHOT 8 — 14–15 sec | Final hero beat
Product alone in frame, then her holding it and looking at the camera.
```

- **占位符说明**：人物参考图、产品参考图按锁定段描述上传；台词三句内嵌在对应 shot
- **溯源**：https://github.com/BeatAPI/awesome-minimax-h3-prompts/blob/main/prompts/use-cases/vlog-social.md（原帖 @codewithhajra 系列实测）

## 6. 极简产品口播（一句话版）

- **适用场景**：最快的口播带货写法——风格锚点+人物动作+台词三件事
- **目标模型**：Veo 3
- **模板全文**：

```text
tiktok 风格的影响者视频。一位年轻的中国女性举起并谈论这个产品，她用清晰的中文说到：
"欢迎大家来尝试我们家新出的 katon 音响，音质超一流，支持 ChatGPT"，
用手机拍摄的低质量业余视频。
```

- **占位符说明**：产品名与卖点替换台词；「低质量业余视频」是 UGC 真实感锚点词，不要删
- **溯源**：https://github.com/songguoxs/awesome-video-prompts（案例 41，原帖 @hellokaton：https://x.com/hellokaton/status/1979076853341024466）

## 7. Kling talking-head 七要素结构

- **适用场景**：可灵全系口播/UGC 头像视频（lip-sync 3.0 起 S 级）
- **目标模型**：Kling 3.0 / 4.0
- **七要素模板**（videoai.me 实测 12 条提炼）：

```text
[Style anchor] Handheld vertical UGC selfie            ← 竖版带货；品牌内容换 "Clean editorial 50mm"
[Setting] sunlit kitchen / bathroom / cafe / desk
[Lighting] soft window light from camera-left          ← 最可靠灯光写法
[Subject+product] use reference image as identity condition
[Action beats]
  0–1.5s: body action (touches / picks up the product)
  1.5–3s: transition micro-action (looks down then up, tucks hair)
  3–5s: one short spoken line + direct eye contact
[Dialogue] one short colloquial hook, e.g. "this one actually works"
[Negative prompt] frozen lips, jittery eyes, warping fingers, plastic skin,
                  unnatural blinking, floating product
```

- **实测要点**：无 action beats 的静态 talking head 观看完成率低 40%；台词必须短促口语化
- **⚠️ 此条为文章要点提炼，完整逐条模板见原文（正文动态加载仅抓到节选）**
- **溯源**：https://videoai.me/blog/kling-ai-talking-head-prompts

---

## 未收录条目（索引降级）

以下条目调研确认存在但未抓到全文，需要时从 catalog.md 或 sources.md 的链接取：

- lanshu「Wan 数字人对口型样板」「Wan 新闻播报数字人」「Wan 真实采访风」「红绿双柱信息图励志口播（veo-3）」→ https://github.com/cclank/lanshu-awesome-ai-video-kit（prompts/ 目录按模型分文件夹）
- Feicai 帖子的完整台词模板正文（登录墙未能核验）→ https://x.com/zhu185178/status/2129121005570605153
