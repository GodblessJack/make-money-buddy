# 模板索引来源

`index.jsonl` 一行一条整片模板，共 38 条（**MMB 自有现成工程 1 条 + 外部现成工程 14 条 + 提示词模板 23 条**），由 `scripts/build_index.py` 汇总：

| 来源 | 条数 | 说明 |
| --- | --- | --- |
| Make Money Buddy 自有 | 1 | `mmb/knowledge-speaker`：真人知识口播，工程在 `templates/mmb-knowledge-speaker/`，检查通过，可直接复制改写 |
| awesome-hyperframes-prompt（GitHub，MIT 仓库） | 28 | 5 条是 HyperFrames 时间线结构（`usable: true`，跑「源码直用三步修复」后可直用，算**现成工程模板**）；其余 23 条是**提示词模板**：15 条带演示页（照 `prompt.md` 的提示词重建），8 条仅提示词 |
| HyperFrames 官方整片广告模板（注册表 `ad-template`） | 9 | `install` 字段给出 `npx hyperframes add <名字>`；实测全部挂载后通过（notes-reveal 的布局遮挡报错时点敏感，复跑通过） |

以上为 2026-12-12 全量实测结论，复跑用 `scripts/test_templates.py`。

媒体字段（`poster` / `video`）：MMB 自有模板带一张实测抽帧；官方 9 条指向本地缓存的 `hf-*.jpg/mp4`；awesome 28 条无预览媒体，页面显示文字卡片。

MMB 自有记录单独保存在 `mmb_templates.jsonl`，所以重跑外部索引不会把自有模板覆盖掉。

## 重建

```bash
python3 scripts/build_index.py \
  --awesome <awesome-hyperframes-prompt 克隆目录> \
  --hf-ad   <官方广告模板数据.json>
```

官方广告模板数据：`node <hyperframes skill>/scripts/plugin-cli.mjs registry --json --tag ad-template`。

## 在线库

Scenes 这类在线库不在这个索引里，也不需要预先导出：会员用自己的账号接它的官方 MCP，现场取描述后由本 skill 重建（见 SKILL.md「外部库」）。本机自己攒的参考缓存放自己电脑上，不是这个目录的一部分。
