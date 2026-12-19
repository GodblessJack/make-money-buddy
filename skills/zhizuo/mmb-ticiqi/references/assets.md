# 提词器的本地资产：出处、体积与取舍

## 随包携带

**选定：随包。** `assets/runtime/` 里的文件随发布包一起进公开仓库，会员 clone 下来就能直接用，
不会因为上游地址失效而装不上。

代价：这一份 skill 约 **48 MB**，公开仓库的 clone 与发版包都会带上它。构成：

| 文件 | 体积 | 是什么 |
| --- | ---: | --- |
| `vosk-model.tar.gz` | 43.9 MB | Vosk 中文 small 0.22 模型（三段 model-part 按顺序拼成的完整 gzip 包） |
| `vosk.js` | 5.8 MB | vosk-browser 0.0.3，内含 Vosk 的 WebAssembly |
| `netguard.js` | 几 KB | 工作台配套脚本 |

镜头教练（MediaPipe）已按产品负责人 2026-12-12 的决定删除：只留语音跟读，不再要摄像头、脸部与嘴型分析，
相关的 34 MB 模型/WASM 也不随包。

## 字体

原 `teleprompter/assets/fonts/MiSans-subset.woff2` 未随包带，换成系统字体栈
（PingFang SC / 微软雅黑 / Noto Sans CJK / 思源黑体）。

## 每项资产的说明

| 资产 | 出处 | 说明 |
| --- | --- | --- |
| `vosk.js` | vosk-browser 0.0.3（GitHub `ccoreilly/vosk-browser`），内含 Vosk（`alphacep/vosk-api`）WASM | 本地语音识别运行时 |
| `vosk-model.tar.gz` | Vosk / Alphacephei 官方 `vosk-model-small-cn-0.22` | 中文轻量语音模型 |
| `MiSans-subset.woff2` | 小米 MiSans | **未随包**；换成系统字体 |
| `index.html` / `styles.css` / `app.js` | 团队自己的 `teleprompter/` | MMB 自己的代码；收编时换系统字体、加来源条并删掉镜头教练 |

## 工作台加载方式

- Vosk 的模型与 WASM 都由工作台同源路径 `/assets/mmb-ticiqi/...` 提供，麦克风声音在本机完成识别。
