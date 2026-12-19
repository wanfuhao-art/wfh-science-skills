---
name: wfh-plan
description: "研究方案：把已确认的研究决定整理成正式方案，安排步骤、先后顺序和验收标准；也可按审稿意见安排改稿步骤。Turn confirmed decisions into a study plan with verifiable steps."
disable-model-invocation: true
---

# 研究方案与步骤安排

先读 [研究者界面](../wfh-research/references/user_output_protocol.md)、[方案模板](../wfh-research/references/spec_template.md) 与 [步骤规范](../wfh-research/references/tickets_template.md)；课题定位见 [动作分派](../wfh-research/references/dispatch_protocol.md)。后台工具 `python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/wfhctl.py"` 仅由 AI 调用。

## 整理方案

1. 只搬运已确认决定，缺值留 `[UNRESOLVED]`（对研究者说“待确认”），冲突交作者裁决；保留研究问题、主张清单、验证方式与原评分来源，不把四字段或 FINER 设成统一门槛。
2. 增量写入 `BRIEF.md`（保留手改历史与 `- 生成：YYYY-MM-DD`）；已建课题文件夹的随后运行工具 `sync "<课题>"`。

## 安排步骤

3. 确认范围后用工具 `add-task "<课题>" ...` 逐步创建（旧课题先 `migrate --dry-run`）。每步写清编号、前置步骤、所需材料、预期产出与可观察的验收标准；多步复用同一方法时先安排小样板。
4. 人工实验或作者裁决单列，等返回物前保持“待开始”；改稿按审稿意见分组，保留原文与作者策略。
5. 中文说明步骤顺序与需人工完成的部分；涉及新取舍或时间、经费承诺时请作者确认。已有总览时按 [总览协议](../wfh-research/references/overview_protocol.md) 刷新。本阶段不做实验、不写正文。
