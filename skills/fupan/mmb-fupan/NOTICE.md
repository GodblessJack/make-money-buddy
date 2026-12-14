# 出处说明

这个 skill 的账号诊断模式参考了 **`social-account-doctor`**（GitHub `JuneYaooo/social-account-doctor`），
按中文口播语境重新组织。`references/diagnosis.md` 第五、六节的两张表另参考了：

- **留存曲线诊断表**（第五节：悬崖 = 钩子失败、中段低谷 = 节奏、锯齿 = 主动再吸引）——参考 `AgriciDaniel/claude-youtube` 的留存指南；
- **发布后复盘归因表**（第六节：现象 → 优先核对 → 可测试的文案修改 → 不能直接下的结论）——参考 `AzenYes/leaderai-media-toolkit` 的 `lead-media-script` 审稿清单。

引擎实现在 `mmb/fupan.py` 与 `mmb/shouquan.py`，图片分析由宿主视觉能力完成，平台阈值不写死为硬标准。
