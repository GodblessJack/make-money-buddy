# 出处与许可证

这个 skill 的方法论来自两处，**都是按思路重写的中文版，没有照搬原文**：

1. **团队自己的交接资料**：`docs/research/2026-12-10-三商业号剪辑交接说明.md`
   的 E 节「发布文案、交付与工程治理」——剪辑后默认准备小红书和抖音两版、包含标题/首句、正文、标签、置顶评论候选、
   只保留一个与成片一致的 CTA、标签必须与内容真实相关、不蹭无关流量词。这是本 skill 的产品口径来源。
2. **公开开源项目 `social-account-doctor`**（GitHub `JuneYaooo/social-account-doctor`，MIT）——「野蛮姐文案拆解 Skills」包
   （打包日期 2026-11-20）里收了一份。本 skill 只学了它的**路子**：
   - `references/copy-rules.md` 里的标题 10 公式、正文 3 骨架、开头 7 钩子，改写自它的 `references/scoring-vocab.md`；
   - `references/xiaohongshu.md`、`references/douyin.md` 里的平台口径（标题/正文/标签数量、标签公式、前 3 秒钩子），
     改写自它的 `references/platforms/xiaohongshu.md` 与 `douyin.md`；
   - `banned-words.md` 里的极限词、功效承诺、站外导流、误导夸大几类，参照了它的 `references/platforms/douyin-commerce.md`
     「禁用表达清单」以及团队的逐字稿 skill 里的同名提示表。

   它的脚本、数据源适配、评分脚本**一份都没有收进来**；MMB 的引擎（`mmb/fabuwenan.py`）是在本仓库重写的，
   不联网、不调用任何模型，只做机械检查与页面渲染。

## 许可证核查结论

- 上游是 GitHub 上的 **`JuneYaooo/social-account-doctor`**，**MIT 许可**（包内 `LICENSE`：`Copyright (c) 2026 JuneYaooo`）。
- MIT 允许改写与再分发，条件是保留版权声明与许可声明。照 MIT 的要求，原文随包带上：

```text
MIT License

Copyright (c) 2026 JuneYaooo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## 还需要产品负责人确认的事

- **平台阈值的时效**：源手册的阈值是 2026-04 采集的行业经验值，文档自己建议 6 个月复核。本 skill 的
  标题/正文/标签上限按它的建议落地（小红书 20/1000/3–8、抖音 55/500/2–6），并写明「不是官方规则」。
  如果产品负责人认为该收紧或放宽，改 `mmb/fabuwenan.py` 的 `PLATFORMS` 与两份手册即可。
- **标签纪律的默认值**：账号档案没有「## 标签纪律」时，本 skill 不给会员硬设标签，只在 brief 里提示
  「标签要跟内容真实相关、不蹭无关流量词」，并请 agent 问会员补上。默认值要不要固定成一组行业词
  （如个人IP、自媒体、AI），由产品负责人定。
