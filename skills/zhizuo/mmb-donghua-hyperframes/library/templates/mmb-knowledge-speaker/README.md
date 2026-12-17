# MMB 知识口播模板

Make Money Buddy 自有的 HyperFrames 工程模板。它把「真人知识口播 + 图形解释」固定成一套可复用画面语法，供会员把净剪后的口播直接改造成 3:4 知识成片。

## 文件

- `index.html`：可直接检查、抽帧、渲染的 HyperFrames 时间线；18 秒、1080×1440。
- `template.json`：规格、主题和可替换槽位。
- `prompt.md`：给制作 Agent 的改写规则，避免把它做成纯动画或普通 PPT。

## 本地预览

```bash
npx hyperframes check --json --dir .
npx hyperframes snapshot --review --dir .
npx hyperframes render --dir .
```

## 接入真实口播

模板默认用抽象人物示意，保证工程自包含。正式制作时，将 `#a-roll` 中的人物示意换成会员净剪后的视频，并把视频设为静音，原声放到另一条 audio 轨。不要在图形段继续叠人物画面；图形段必须完整接管，字幕始终留在固定安全区。

模板只负责画面与节奏，不负责去除口误、停顿、生成配音或补写没有依据的数字。
