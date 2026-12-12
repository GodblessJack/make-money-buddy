# OpenFilm 工程契约与踩坑

本版本生成的是标准 OpenFilm 工程：**一个含 `film.html` 的文件夹**。OpenFilm 在工程目录里运行，渲染产物是 `<工程>/<文件夹名>.mp4`。

## `film.html`：片段表

- 每个 `<section>` 是一条**轨**；`film.html` 里的**第一个 section 在最上层**（字幕轨在最前，真人小窗其次，场景页、配音、垫乐、音效依次往下）。
- 轨里的片段只放 `iframe` / `video` / `img` / `audio`，`src` 是相对路径。
- `#t=入点,出点` 表示只取素材的这一段（秒）；`at` 表示这段放到影片的第几秒。**场景片段必须首尾相接**——片段之间留缝，渲染出来就是黑一帧。
- `style` 里写 `left/top/width/height`（px）与 `rotate`；`muted` 属性让片段出声为 0（真人小窗全程 `muted`，声音只认配音轨）。
- 片段上的样式**禁止**出现 `transition`、`position`、`transform`、`margin`：要动就写 `@keyframes` 并在 `style` 里 `animation: 名字 时长 …` 引用；`@keyframes` 必须真实存在（本件只在真人小窗换位时生成 `pip-move-*`）。
- 淡入淡出的动画时长不得超过片段本身的长度。

## 场景页 `pages/sN.html`：画面是 `t` 的纯函数

- 每页暴露：

  ```js
  window.film = { duration: 秒, frame: function (t) { … } }
  ```

  `frame(t)` 只依赖 `t`：同一个 `t` 必须画出同一幅画面，不能读时钟、不能累加状态。
- 有宿主（OpenFilm）在时，页面**不许自己起播放循环**（`requestAnimationFrame`）；生成器给的页面在 `filmHost` 缺失时才会自播，方便单独用浏览器预览。
- 页面**禁止** `transition` 与 CSS `@keyframes`（动画只能写在 `frame(t)` 里），禁止引用外部资源（页面必须自包含，脚本只读页面自己的数据）。
- 页面的 `duration` 必须等于场景时长，否则 `#t=0,length` 与页面各说各话。

## 字幕：字幕轨，不进页面

- 字幕写在 `captions/captions.vtt`，由 `<track kind="captions" …>` 挂载；时间**按影片的秒**计。
- 字幕样式（字色、底、描边、行位）由 VTT 的 `STYLE` 块与 `::cue` 控制，生成器按风格明暗自动选黑字白底 / 白字深底。
- 页面里**绝不**画字幕：字幕一进页面，导出与预览就会两套字幕叠在一起。

## `film_check.py` 守什么

在渲染前把静态检查（外加，安装了 Node.js 时，一个把页面脚本真跑一遍的冒烟）做掉：

1. 画幅、结构：`film.html` 有且仅有一个根，轨不嵌套，片段都在 section 里，id 不重复。
2. 文件存在；时间合法：出点不超过素材/页面时长；页面没声明 `duration` 时片段必须写 `#t=0,length`。
3. 同轨片段不重叠；场景轨从 0 开始、首尾相接（空了就报「空隙」）；声音不能比画面长。
4. 片段样式里的禁用项与 `@keyframes` 引用；淡入淡出长度。
5. 页面纯净性：剥掉自播块后，不许 `transition` / `@keyframes` / 外链；页面数据键与脚本引用一致。
6. 页面冒烟：在最小 DOM 桩里执行页面脚本、按几个时刻各画一遍 `frame(t)`，抓「引用了数据里没有的键」「frame 里抛异常」「页面自己起循环」这类静态查不出的错。
7. 字幕轨：`WEBVTT` 头、不重叠、不越过片尾、单行不超过 40 列。

红了就改 `board.json` 重新组装，不要手改生成物。`--selftest` 会拿 32 个坏样例验证检查器自己可信（每个坏样例都必须变红、好样例必须通过）。

## 渲染与巡检

```bash
npx -y openfilm@latest film look 0.5 3 8
npx -y openfilm@latest film look --full
npx -y openfilm@latest film render --workers 2 --loudness=-14
```

- `film look` 的「逐帧巡检」只认结论行：`✓ every frame watched at N fps: no white flash, jumping frame, still picture or black`。发现问题是 `!` 开头的提示行（白闪 / 跳变帧 / 静止画面 / 黑帧），硬错误才是 `✗`。退出码不可靠，交给 `final_check.py --judge-log` 或 `--project … --look-full` 判定。
- 第一次运行可能弹「在 Studio 里打开」；本机有别的任务在用共享 Studio 时，先 `touch .openfilm/opened` 让命令跳过打开。

## 终检

```bash
python3 <本skill目录>/scripts/final_check.py --project <工程> --fps 30 --look-full
```

写 `qa/report.txt` 与分镜拼图，核对：规格（宽×高、帧率、时长，误差 0.1 秒内）、响度 −15.5 ~ −12.5 LUFS、峰值 ≤ −1 dBFS、近黑帧为 0、逐帧巡检结论行确实属于这条片。
