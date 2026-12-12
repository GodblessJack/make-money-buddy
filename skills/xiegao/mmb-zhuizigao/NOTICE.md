# 出处与许可证

这个 skill 里讲写法的三份资料——[references/workflow.md](references/workflow.md)、[references/gates.md](references/gates.md)、[references/humanizer.md](references/humanizer.md)——是从 `scriptwriting-gates` 这个 skill 的方法改写过来的：它是「野蛮姐文案拆解 Skills」包（打包日期 2026-11-20）里的一个。**改写成了中文，按中文口播重新写过，没有照搬原文**；编号照原样保留（闸门 G1–G30、开头四项 H1–H4、观众席七问 D1–D7、去 AI 腔的 1–33 项）。

同包自带的校验脚本没有收进来：它的检查全是按英文写的，对中文稿不起作用。本 skill 的几道机械检查（在 `mmb/zhuizigao.py` 里）是照中文口播另写的；其中「网址与账号」「念不出来的符号」（破折号、表情符号的字符范围）两处的匹配式，参照了原包 `scripts/validate.py` 里的写法——都是事实性的字符范围，判断的逻辑没有照搬。

## 原包里的许可声明

`scriptwriting-gates` 的目录里带着一份 MIT 许可证，还有一份 NOTICE，里面保留了它所依据的 humanizer 项目的 MIT 声明。照 MIT 的要求，两份声明原文随包带上：

```text
MIT License

Copyright (c) 2026 Scriptwriting Gates contributors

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

```text
MIT License

Copyright (c) 2025 Siqi Chen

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

## 还没定的事

- 调研时没有找到 `scriptwriting-gates` 的公开上游；那个包是被打包售卖的，打包者有没有权利用 MIT 发布它，无从核实。
- 所以这几样东西（三份资料，连同上面说的两处匹配式）能不能随发布包带出去，由产品负责人定。**现在是按「带」做的**：skill 离了这三份资料写不了稿，发布包的清单里有它们；发版本来就要他点头，他点头之前不会出门。
- 他要是定「不带」：把三份资料换成不参照原包、独立另写的一版，两处匹配式也另写，再删掉上面两份声明。
