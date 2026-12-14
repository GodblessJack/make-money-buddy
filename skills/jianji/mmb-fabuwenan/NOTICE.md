# 出处说明

这个 skill 的方法论参考了两处，按中文口播与 MMB 结构重新整理：

1. **团队自己的交接资料**：`docs/research/2026-12-10-三商业号剪辑交接说明.md`
   的 E 节「发布文案、交付与工程治理」——剪辑后默认准备小红书和抖音两版、包含标题/首句、正文、标签、置顶评论候选、
   只保留一个与成片一致的 CTA、标签必须与内容真实相关、不蹭无关流量词。
2. **`social-account-doctor`**（GitHub `JuneYaooo/social-account-doctor`）：
   - `references/copy-rules.md` 里的标题 10 公式、正文 3 骨架、开头 7 钩子，参考其 `references/scoring-vocab.md`；
   - `references/xiaohongshu.md`、`references/douyin.md` 里的平台口径，参考其平台参考文档；
   - `banned-words.md` 里的极限词、功效承诺、站外导流、误导夸大几类，参考其禁用表达清单及逐字稿提示表。

引擎实现在 `mmb/fabuwenan.py`。平台阈值为行业经验值，如需调整改 `mmb/fabuwenan.py` 的 `PLATFORMS` 与两份手册即可。
