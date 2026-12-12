# 出处与许可证

这个 skill 收编的是 `project-report` 这个 skill 的思路：以 Markdown 为唯一主稿，渲染出一页离线的 HTML 报告；指标卡片、提示引用、「表格是数据的唯一来源、图表只引用它」的格式约定，都是从它学来的。它是「野蛮姐文案拆解 Skills」包（打包日期 2026-11-20）里的一个，公开上游是 GitHub 上的 `yxue301603/project-report-skill`。

**代码是本仓库自己重写的**：原实现依赖 `markdown-it-py`，而 MMB 面向会员的脚本只用 Python 标准库，所以 Markdown 解析、页面模板与 SVG 图表都在 `mmb/baogao.py` 里另写了一份，没有照搬它的代码，也没有带它的依赖。格式的约定（`report:metrics`、`report:table`、`report-chart` 这几样写法）照原样保留，原来写给它的主稿在这里也能渲染。

## 原项目的许可声明

`project-report` 带着一份 MIT 许可证（版权人 yxue301603）。照 MIT 的要求，声明原文随包带上：

```text
MIT License

Copyright (c) 2026 yxue301603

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

- 原项目的 MIT 许可证是明确的（不像 `scriptwriting-gates` 那样找不到公开上游），照它做派生并保留声明，风险低。**现在是按「带」做的**：发布包的清单里有这份声明；发版本来就要产品负责人点头，他点头之前不会出门。
- 他要是定「不带」：把格式的约定也换掉（指标卡片、提示引用、图表的写法另起一套），再删掉这份声明。
