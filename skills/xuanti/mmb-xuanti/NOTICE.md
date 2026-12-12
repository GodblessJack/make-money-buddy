# 出处与许可证

这个 skill 的「找对标」与选题评分思路来自公开开源项目 **`social-account-doctor`**，
**按中文重写、没有复制原文，也没有收进它的任何代码或数据**。

- 上游：GitHub `JuneYaooo/social-account-doctor`，**MIT 许可**（包内 `LICENSE`：`Copyright (c) 2026 JuneYaooo`）。
  「野蛮姐文案拆解 Skills」包（打包日期 2026-11-20）里收了一份；本仓库的调研记录见
  `docs/research/2026-12-10-野蛮姐文案拆解-skills包解构.md`。
- 本 skill 学了它的**路子**：
  - `references/topic-rules.md` 第一节「找对标五步」（内容本质 → 搜索词 → 找到 → 相似度/体量过滤 → 人工挑），
    按 MMB 不联网、只读大脑的边界改写成「在大脑里找 + 请会员给线索」；
  - 第二节的五个评分维度、第三节「标题与角度」、第五节钩子类型速查，参照它的评分词典与四维钩子思路，
    用中文重新组织；
  - 选题的「抄了什么、改了什么」纪律，来自它 `adapt` 环节的做法。
- 它的脚本、数据源适配（TikHub / MediaCrawler 等）、平台阈值与评分脚本**一份都没有收进来**；
  MMB 的引擎（`mmb/xuanti.py`）是在本仓库重写的，只用 Python 标准库，不联网、不调用任何模型。

## 许可证核查结论

- 上游是 **MIT**。MIT 允许改写与再分发，条件是保留版权声明与许可声明。照 MIT 的要求，原文随包带上：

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

- **选题评分尺子要不要给会员看**：v1 只在 agent 内部用来比较候选，页面上不显示分数；如果产品负责人
  希望会员看到「这条为什么排前面」，可以在选题页加一列评分，但要先确认它不会被误当成平台数据。
- **找对标的范围**：v1 不联网，只能在 `brain/duibiao/` 与会员给的链接里找；要不要在 v2 接平台搜索或
  付费数据接口，是产品负责人的决定，本 skill 不预设。
- **热点口径**：v1 不抓平台热点。会员口述的热点可以用，但理由里要标明来源；要不要做「热点订阅」不在本 ticket 的范围。
