# 出处与许可证

这个 skill 的**账号诊断模式**参照公开开源项目 **`social-account-doctor`**，**按中文重写，没有复制它的代码、
脚本、平台阈值或数据源适配**。

- 上游：GitHub `JuneYaooo/social-account-doctor`，**MIT 许可**（包内 `LICENSE`：`Copyright (c) 2026 JuneYaooo`）。
  「野蛮姐文案拆解 Skills」包（打包日期 2026-11-20）里收了一份；本仓库的调研记录见
  `docs/research/2026-12-10-野蛮姐文案拆解-skills包解构.md`。
- 本 skill 学了它的**路子**：
  - `references/diagnosis.md` 的「漏斗分段 → top 与 bottom 对照 → 多维评分 → 分优先级行动清单」，
    按 MMB 的边界改写成「只看会员交来的截图与表格、不联网」；
  - 六个维度（曝光获取、封面点击、开头留存、完播与节奏、互动、涨粉与转化）是 MMB 自己按中文语境
    重新组织的一把尺子，不是上游的原文维度；
  - 上游的平台阈值（2026-04 的行业经验值）**一个都没有写死**进 MMB 的判断标准；真要引用，得标明
    来源与时间，并告诉会员那是经验值。
- 它的脚本、多模态 API 调用、TikHub / MediaCrawler 数据源适配**一份都没有收进来**；
  MMB 的引擎（`mmb/fupan.py`）是在本仓库重写的，只用 Python 标准库，不联网、不调用任何模型。
- **看图是 agent 的活**：会员给的截图由宿主模型直接看，脚本只校验文件、摆路径、记来源；
  不调用上游的 `analyze_image.py`，也不要求会员配任何 API key。

## 许可证声明

上游是 MIT。MIT 允许改写与再分发，条件是保留版权声明与许可声明。照 MIT 的要求，声明原文随包带上：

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

- **许可结论**：按「思路重写、不复制代码、随包带 MIT 声明」处理，跟 `mmb-xuanti`、`mmb-fabuwenan` 一致。
  如果产品负责人认为诊断模式的具体措辞仍与上游过近，可以再收窄到只保留「漏斗四段 + top/bottom 对照」。
- **数据点字段与口径**：五项（日期、来源、指标、数值、口径）是这一版定的最小集合；要不要加「平台」
  「内容编号」「采样时间」等字段，等真实后台截图见过几轮后再定。
- **平台阈值**：v1 不写死任何平台阈值。将来要不要把上游的经验值中文化后作为「参考区间」带进报告，
  需要产品负责人拍板，并注明来源与采集时间。
