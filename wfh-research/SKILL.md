---
name: wfh-research
description: "内部共享资料：科研流程规范、模板、学科检查清单与后台工具，不单独调用。Internal shared research protocols, templates, and domain packs."
disable-model-invocation: true
user-invocable: false
---

# 科研流程共享资料

本包不单独调用，由 `wfh`、`wfh-design`、`wfh-plan`、`wfh-experiment`、`wfh-writing` 按需读取。后台工具位于 `scripts/`（主工具 `wfhctl.py`，另有总览、工作台、检查清单与外部能力索引工具），只由 AI 调用；学科检查清单位于 `packs/`（`materials-electrochem` 材料与电化学、`empirical-stats` 实证统计）。自动保护规则在插件根 `hooks/hooks.json`，独立执行与核查助手在 `agents/`（`wfh-executor.md`、`wfh-verifier.md`、`wfh-reviewer2.md`）。

| 场景 | 读取 |
|---|---|
| 回复用语与安装指引 | [研究者界面](references/user_output_protocol.md) |
| 出错时怎么说 | [失败翻译](references/failure_translation.md) |
| 规模判断与入口边界 | [动作分派](references/dispatch_protocol.md) |
| 咨询与 ARS 定位 | [咨询协议](references/routing_protocol.md)、[能力索引](references/skills_index.md) |
| 研究设计与判别证据 | [盘问协议](references/grilling_protocol.md)、[决定分类](references/decision_classes.md)、[盘问树](references/grilling_tree.md) |
| 方案 / 步骤 / 进度 / 总览 | [方案模板](references/spec_template.md)、[步骤规范](references/tickets_template.md)、[进度视图](references/flow_template.md)、[课题总览](references/overview_protocol.md) |
| 推进、记录与验收 | [状态协议](references/state_protocol.md)、[执行协议](references/execution_protocol.md)、[整稿交付检查](references/integrity_selfcheck.md) |
| 外部科研能力交接 | [意图映射](references/ars_intent_map.md)、[交接协议](references/ars_handoff_protocol.md) |
| 术语 / 决定 / 重议 | [术语模板](references/terms_template.md)、[方法决定](references/mdr_template.md)、[回环模板](references/reopen_template.md) |
