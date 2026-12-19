---
name: wfh-writing
description: "写作与投稿：依据已确认结论和核验过的文献起草论文单节，核验参考文献，投稿前模拟审稿人挑刺；整稿、改稿与回复审稿意见交给 ARS。Draft a section, verify references, pre-submission critique."
disable-model-invocation: true
---

# 写作与投稿

先读 [研究者界面](../wfh-research/references/user_output_protocol.md)；术语参照 [方案模板](../wfh-research/references/spec_template.md) 与 [术语模板](../wfh-research/references/terms_template.md)。后台工具 `wfhctl.py`（同总入口）仅由 AI 调用。

| 需求 | 做法 |
|---|---|
| 写某一节（方法/结果/讨论） | 下方五步 |
| 查文献、整稿、改稿、回复审稿、格式转换 | 工具 `resolve "<课题>" <能力> --json`，按 [能力映射](../wfh-research/references/ars_intent_map.md) 与 [交接协议](../wfh-research/references/ars_handoff_protocol.md) 交给 ARS |
| 投稿前挑刺 | 工具 `review-prep "<课题>" --json` 后派只读审稿助手 `agents/wfh-reviewer2.md`（模拟，不等于录用） |
| 定稿核对 | [整稿交付检查](../wfh-research/references/integrity_selfcheck.md) |

## 单节起草五步

1. **备料**：`draft-prep "<课题>" --section "<节名>" --json`，读方案、术语、已验收步骤与计算记录；未转正的探索结果不得写成正式结论。
2. **核验文献**：优先复用 ARS 核验报告；否则 `cite-check "<课题>" --bib "<文献库>" --output "<报告>" --json`（离线加 `--offline`，不算已核验）。
3. **起草**：只写指定小节；不编造文献、不留 `[citation]`/`[TODO]` 占位、不超证据边界，每条引用可在文献库与报告中找到。
4. **检查**：`draft-check "<课题>" "<草稿>" --verified "<报告>" --json`，修到零错误。
5. **交付**：中文说明草稿位置、引用数、未解决提醒与下一步；仅用 `cite-check` 时必须说明：“仅核验了 DOI 与书目身份，未做全文蕴含。”
