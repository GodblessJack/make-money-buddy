# 跟拍 / Vlog 模板全文（精选层）

> 覆盖走路跟拍、手持 vlog、运动镜头。核心方法论：**用相机缺陷买真实感**（手持晃动、对焦拉扯、曝光呼吸），同时显式关闭电影感修饰。

## 1. Handheld UGC vlog 六段结构（132 归档案例）

- **适用场景**：日常感素材——生活、旅行、健身、做饭、GRWM；目标是「像真人拍的」而非「看起来贵」
- **目标模型**：Seedance 2.5 / 2.0
- **模板全文**：

```text
I want a handheld, everyday vlog. [On camera: a woman in her twenties wearing an
oversized hoodie.] [Scene: making pour-over coffee in her own kitchen on a weekend
morning.] I will attach reference images if I have them. Using the prompt template
below, rewrite it into one ready-to-use Seedance video prompt for me:

#### Handheld UGC vlog

Buy believability with camera defects. Name a specific consumer camera era, list
its flaws as requirements, and switch cinematic polish off by hand.

Guidance:
- Use camera defects as the realism switch: hand shake, focus hunting, exposure
  breathing, drifting composition, uneven zooms, occasional accidental face
  cropping. 23 cases reach phone-footage texture with this vocabulary.
- Name the gear era rather than asking for realism: mini DV camcorder, 16mm, VHS,
  iPhone 16 Pro, chest-mounted action cam. A named device carries a whole optical
  signature that the word "realistic" does not.
- Switch cinematic polish off explicitly: no cinematic emulation, no stabiliser,
  no film-style camera moves, no beauty filter, no skin smoothing.
- Write a monotonic body-state progression as an irreversible time cue — sweat
  only increases and never goes back, tracked shot by shot.
- Attach one spoken line per storyboard row rather than a separate dialogue block,
  so speech and action stay welded together.

Structure:
1. CAMERA: mount, era, handling flaws
2. LOOK: tape or film texture, grain, halation, contrast, exposure behaviour
3. STYLE: pacing and mood in one or two lines
4. SUBJECT and SETTING: who and where, kept short
5. STORYBOARD: short rows like `→ (3s, propped medium shot)` plus one spoken line
6. AUDIO NOTES and REALISM NOTES: ambient sound list, then body-language and
   imperfection list

Pitfalls:
- Never ask for handheld authenticity AND 4K cinematic lighting in the same
  prompt — two different light logics, result lands in plastic territory.
- Ban extreme close-ups: faces filling the frame expose AI faces. Cap tightest
  framing at chest-up.
- Ban digital zoom as a transition: add explicit ban on digital zoom, sudden
  push-ins and invisible cuts if you want a single take.
- Keep each spoken line under ~8 words.
```

- **占位符说明**：`[On camera: ...]` 人物；`[Scene: ...]` 场景事件；参考图可选
- **溯源**：https://github.com/LearnPrompt/awesome-seedance/blob/main/docs/templates/en/handheld-ugc-vlog.md

## 2. 前后摄翻转行走 vlog（单镜头长拍的走路跟拍标杆）

- **适用场景**：走路跟拍+街头见闻——自拍视角与后摄 POV 物理翻转，无剪辑长镜头；H3 库中结构最完整的行走 vlog 范例
- **目标模型**：MiniMax H3（多引用 `<<<image_N>>>` 语法为 H3 特有）
- **模板全文**（骨架段，节拍可替换）：

```text
Vertical 9:16 smartphone vlog, shot on iPhone 17 Pro. ONE SINGLE UNINTERRUPTED
HANDHELD TAKE, ~30 seconds, no cuts, no editing — every transition happens only
through the vlogger panning, tilting, zooming or walking. Brisk, snappy pacing:
quick whip pans, each beat lands in a few seconds, the camera never lingers.
Sunny daytime city street <<<image_2>>> — [场景细节]. The filming style is the
core of the video: natural hand micro-shake and walking bounce, slightly floaty
digital stabilization, deep focus with everything sharp — no cinematic bokeh,
no film look, no color grading. Natural HDR daylight, sky highlights slightly
clipped, auto exposure and white balance visibly re-adjusting on every pan
between shade and sun, quick autofocus hunting on fast pans, digital zoom
bringing a slight quality drop and extra shake. Audio: raw street ambience only
— traffic, distant horns, footsteps, chatter, wind brushing the mic. No music
track, no captions, no watermark.

IMPORTANT CHARACTER AND POV LOCK:
The vlogger is ALWAYS <<<image_1>>>, the same person throughout. He is the person
physically holding and operating the single camera.

The vlogger's phone IS the camera — it never appears on screen. When the front
camera is active, the viewer sees the vlogger in selfie view. When the rear
camera is active, the viewer sees ONLY the environment in front of him. This is
a continuous real-world camera transition, not a cut.

0:00–0:05 — FRONT CAMERA / SELFIE POV:
The vlogger films himself at arm's length while walking down the sidewalk.
[start事件] He reacts: "…What was that?" He keeps walking.

0:05–0:09 — FLIP TO REAR CAMERA / PHYSICAL POV:
WITHOUT CUTTING, the vlogger physically flips the phone from front camera to
rear camera. The image transitions naturally from selfie view into the
rear-camera view of exactly what is in front of him.

0:09–0:13 — REAR CAMERA / CONTINUOUS POV:
WITHOUT CUTTING, the vlogger continues physically panning along the street.
[下一个见闻事件；autofocus hunts during quick digital zoom]

0:13–0:17 — REAR CAMERA / FOLLOW HIS GAZE:
FIRST frame the person, THEN follow their gaze: the movement must clearly
communicate MAN LOOKS UP → CAMERA FOLLOWS HIS GAZE → TARGET.

0:17–0:21 — REAR CAMERA / RETURN TO STREET LEVEL:
WITHOUT CUTTING, tilt back down to street level, returning to the same sidewalk.
```

- **占位符说明**：`<<<image_1>>>` vlogger 参考图；`<<<image_2>>>` 街景参考；`<<<image_3~N>>>` 各节拍出镜的人物/动物参考图；节拍事件自由替换，但保留「无剪辑、镜头翻转物理化、运动缺陷清单」三要素
- **溯源**：https://github.com/BeatAPI/awesome-minimax-h3-prompts/blob/main/prompts/use-cases/vlog-social.md

## 3. 超现实 mockumentary vlog（固定机位反转喜剧）

- **适用场景**：伪纪录片 vlog+超现实反转（日常场景里埋一个 bug 时刻）；固定机位类的反差型写法
- **目标模型**：Seedance 2.0
- **模板全文**：

```text
【Style】Mockumentary (Vlog Style), hyperrealism, fixed-camera real-shot feel,
natural lighting, with a slight suspenseful comedy tone.
【Duration】15 seconds
【Main Character】An ordinary young beautiful woman, in front of the bathroom
sink at home.

[00:00-00:06] Shot 1: Daily setup (Normalcy).
Scene: In front of a regular bathroom mirror.
Action: The protagonist is brushing her teeth, mouth full of foam. She makes
various funny faces at the mirror while brushing her teeth.
Key detail: the reflection in the mirror is completely normal, movements
synchronized.

[00:06-00:11] Shot 2: BUG appears (The Glitch).
Action: She lowers her head to spit out foam, then turns to leave.
High-impact moment (core climax): just as her real body has left the mirror
frame, the "reflection" doesn't move! It still holds the tooth-brushing pose,
mischievously raising eyebrows at the camera for a full 2 seconds, before
panicking and "fast-forwarding" to catch up with her movements.
Director's note: create an extremely realistic "network delay" feel, as if the
reflection has independent consciousness.

[00:11-00:15] Shot 3: Comedic callback (The Punchline).
Action: She senses something wrong, turns back to look at the mirror.
Result: The mirror is completely normal now. She scratches her head in
confusion, showing a life-questioning expression toward the camera. Freeze on
her confused face.
```

- **占位符说明**：三段式=日常铺垫→超现实 glitch→喜剧回收；时间码分段是 Seedance 多镜头标准写法，事件可整体替换
- **溯源**：https://github.com/ZeroLu/awesome-seedance（§4.1，原帖 @johnAGI168：https://x.com/johnAGI168/status/2020788951678607813）

## 4. 走路跟拍通用要点（自整理）

- **适用场景**：从上述模板提炼的跟拍/运动镜头通用约束，任何模型可用
- **要点清单**：

| 维度 | 写法 |
|---|---|
| 镜头类型 | `handheld follow shot from behind`（背后跟随）/ `side tracking shot`（侧跟）/ `selfie walking POV`（自拍行走） |
| 真实感 | `natural hand micro-shake and walking bounce`（手抖+步行颠簸是两个必备缺陷词） |
| 防修饰 | `no stabiliser, no cinematic bokeh, no color grading, no film look` |
| 步速同步 | 镜头速度与人物步速一致：`camera pace matches walking pace` |
| 转场 | 长镜头用 `pan/tilt/flip camera` 物理转场，禁 `cut/digital zoom transition` |
| 对焦 | 快速运动加 `quick autofocus hunting`；数字变焦加 `slight quality drop and extra shake` |
| 音频 | `raw street ambience only` + 环境音清单（脚步/风声/远处车流）；`no music track` |

- **溯源**：自整理，依据模板 1-3 的节拍段（LearnPrompt handheld-ugc-vlog、BeatAPI H3 vlog、ZeroLu 4.1）
