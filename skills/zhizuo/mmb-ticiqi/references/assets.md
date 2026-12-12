# 提词器的本地资产：出处、体积与取舍

## 随包，还是首次下载

**选定：随包。** `assets/runtime/` 里的文件随发布包一起进公开仓库，会员 clone 下来就能用，运行时零联网，
不需要「同不同意下载」这一步，也不会因为上游地址失效而装不上。

代价：这一份 skill 约 **48 MB**，公开仓库的 clone 与发版包都会带上它。构成：

| 文件 | 体积 | 是什么 |
| --- | ---: | --- |
| `vosk-model.tar.gz` | 43.9 MB | Vosk 中文 small 0.22 模型（三段 model-part 按顺序拼成的完整 gzip 包） |
| `vosk.js` | 5.8 MB | vosk-browser 0.0.3，内含 Vosk 的 WebAssembly |
| `netguard.js` | 几 KB | MMB 自己写的网络守卫 |

镜头教练（MediaPipe）已按产品负责人 2026-12-12 的决定删除：只留语音跟读，不再要摄像头、脸部与嘴型分析，
相关的 34 MB 模型/WASM 也不随包。

## 字体

原 `teleprompter/assets/fonts/MiSans-subset.woff2` **没有随包带**，换成系统字体栈
（PingFang SC / 微软雅黑 / Noto Sans CJK / 思源黑体）。少 72 KB，也少一个授权问题。

## 每项资产的说明

| 资产 | 出处 | 说明 |
| --- | --- | --- |
| `vosk.js` | vosk-browser 0.0.3（GitHub `ccoreilly/vosk-browser`），内含 Vosk（`alphacep/vosk-api`）WASM | 文件内保留了 Microsoft / MIT / BSD 三段声明 |
| `vosk-model.tar.gz` | Vosk / Alphacephei 官方 `vosk-model-small-cn-0.22` | 官方模型页的口径 |
| `MiSans-subset.woff2` | 小米 MiSans | **未随包**；换成系统字体 |
| `index.html` / `styles.css` / `app.js` | 团队自己的 `teleprompter/` | MMB 自己的代码；收编时去字体、去联网、加来源条与网络守卫，并删掉镜头教练 |

## 隐私与联网

- 页面在加载任何库之前先加载 `netguard.js`：只允许同源（工作台）、`blob:`、`data:`、`file:`，
  其他 `fetch` / XHR / WebSocket / EventSource / sendBeacon 一律拒绝。
- Vosk 的模型与 WASM 都从工作台同源加载；麦克风的声音只在本机识别，不录制、不上传。
- 页面本身没有外部地址；交付物判定只放行清单里声明过的 `/assets/mmb-ticiqi/...` 脚本。
