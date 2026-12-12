# 出处与说明

## 收编来源

提词器的前端实现来自团队自己仓库根下的 `teleprompter/`（网页提词器），设计、验收参数与踩坑记录见
`交接文档/专题/01_网页提词器.md`。MMB 收编时保留了它的滚动与语音校准做法，只做了这几件事：

- 去掉 MiSans 字体，换成系统字体栈；
- 把「首次下载约 44 MB 模型」改成随包携带的本地资产，运行时零联网；
- 把 Vosk 的模型地址改成工作台同源的 `/assets/mmb-ticiqi/...`；
- 页面最前面加 `netguard.js`，只放行同源 / `blob:` / `data:` / `file:`，拦住任何外部请求；
- 把导入的逐字稿、来源条与「换稿清空识别状态、重新说开始」写进页面；
- 加了一层 `window.__prompterDebug` 与页面级验证用的钩子（不影响会员看到的界面）；
- **删掉镜头教练**（产品负责人 2026-12-12 决定）：不再要摄像头、脸部与嘴型分析，相关的 MediaPipe 模型与 WASM 也不随包。

页面脚本在 `assets/page/`，确定性的导入与交付物逻辑在仓库的 `mmb/ticiqi.py`。

## 随包的第三方资产

| 资产 | 出处 | 说明 |
| --- | --- | --- |
| `assets/runtime/vosk.js` | vosk-browser 0.0.3（GitHub `ccoreilly/vosk-browser`），内含 Vosk（`alphacep/vosk-api`）WASM | 文件内保留 Microsoft / MIT / BSD 声明 |
| `assets/runtime/vosk-model.tar.gz` | Vosk / Alphacephei 官方 `vosk-model-small-cn-0.22` | 官方模型页的口径 |
| `assets/runtime/netguard.js` | MMB 自己写的 | 与 MMB 其余代码同一份版权与使用约定 |

Vosk 与模型的单独说明见 `assets/runtime/NOTICE-vosk.txt`、`assets/runtime/NOTICE-model.txt`。

## 没有随包的

- `teleprompter/assets/fonts/MiSans-subset.woff2`（小米 MiSans）：换成系统字体。
- `teleprompter/` 下的 `_headers`、`favicon.svg`、原 `README.md`：Cloudflare Pages 的部署配置与源站首页，提词器页不需要。

隐私边界：麦克风的声音只在本机处理；页面不向任何外部地址发请求。
