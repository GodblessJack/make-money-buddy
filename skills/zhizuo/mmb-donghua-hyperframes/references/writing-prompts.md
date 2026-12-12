# 给 HyperFrames 写提示词的骨架（动画·HyperFrames 版内部参考）

> 依据 HyperFrames 官方 Prompting 文档整理，原文与本机完整文档见文末链接。
> 用法：把会员的「内容 + 变量」按这个骨架组装；有模板时先取模板记录里的三段（怎么动 / 换什么 / 什么样）。

## 一条强提示词的六段骨架

1. **路由**——在自己的 agent 里先调 `/hyperframes`（工作台/Studio 里不需要），让施工规矩生效。
2. **规格**——开头就写死时长与分辨率。默认 1920×1080 / 30fps；竖屏写 1080×1920。
3. **节拍**——每个 beat 带时间段，写清每个 beat 里发生什么、何时「停住呼吸」。
   例：`0–4s 钩子 · 4–6s 演示 · 6–10s 证据 · 10–15s 收尾`。
4. **逐字文案**——屏幕上出现的字全部加引号原样给出，换行用 `/`。
   不加引号的文案一定会被改写。
5. **技法**——指名素材库里确切的 block 名称（先查 registry）；没有名字就写清手法与参数。
6. **禁令**——把「不要什么」说死：无旁白、无音乐、无外部图片视频等。含糊的禁令等于没说。

## 三句话版本（会员不想深聊时）

一句话也能出片：AI 自选风格、节奏与结构。只在「必须逐字不变」的地方加细节。

例：
> 做一条 15 秒 1080×1920 的影片。0–4s 深色终端里逐字打出一行命令，打完停住；4–10s 命令拆成三块卡片依次亮起；10–15s 大字口号落在纯色底上。文案逐字：`"复制 → 帮我装好 MMB"`、`"正在装 13 个 skill…"`、`"复制即安装"`。无旁白，无音乐。

## 竖屏（抖音/视频号/小红书）附加规则

- 画幅 1080×1920；主信息放在中间偏左，右边给互动按钮留白（安全区左右各留约 200/300px）。
- 前 2 秒是封面，第一帧不能是黑屏或纯 logo。
- 字号：主标题 ≥ 72px，正文 ≥ 34px；一屏只讲一件事。
- 结尾停住 2–3 秒，落品牌名 + 一句话 + 网址。

## 有模板时的改写流程

1. 取模板记录：`about` 三段 = 分镜 / 可改变量 / 美术方向。
2. 把会员的 `变量` 一对一替换进文案与配色；结构、节拍、缓动不动。
3. 模板有源码（awesome 那批）：直接在 `index.html` 上改，比重新生成稳。
4. 只有描述没有源码：按三段重建，做一版先抽帧对比预览视频再打磨。

## 官方原文

- Prompting 总览：https://hyperframes.heygen.com/prompting/overview
- 动效与转场：https://hyperframes.heygen.com/prompting/motion
- 文字、字幕与代码：https://hyperframes.heygen.com/prompting/captions-catalog
- 品牌与模板：https://hyperframes.heygen.com/prompting/design-systems
- 验证过的示例提示词：https://hyperframes.heygen.com/prompting/examples
- 一镜到底完整影片示例：https://hyperframes.heygen.com/prompting/capstone
