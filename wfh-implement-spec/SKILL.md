---
name: wfh-implement-spec
description: "确认接手说明后执行并验收指定的一个研究步骤，支持演示和恢复。"
disable-model-invocation: true
---

# 在新执行上下文开展一步

先读 [研究者界面](../wfh-research/references/user_output_protocol.md)，按请求选择以下一个分支。

- **`--dry-run`** 按 [状态协议](../wfh-research/references/state_protocol.md) §1–3、§5 只读预检，展示接手摘要和缺件后结束。此分支不写说明文件、FLOW、等待记录或 Excel，不启动子代理或独立会话。
- **`--close <ID>`** 直接按 [验收入口](../wfh-close/SKILL.md) 处理指定步骤。
- **`--resume`** 按 [执行协议](../wfh-research/references/execution_protocol.md) §3.1–3.2 核对等待记录、实际执行状态和产物，继续或收尾原工作。
- **执行指定一步** 按下列顺序处理。

1. 按 [状态协议](../wfh-research/references/state_protocol.md) §1–3 定位课题和指定步骤，未指定时选合法当前步骤。按 §5 在回复中展示目标、读取范围、产出、验收及缺件。人工步骤交付人工动作与返回物要求。
2. 接手摘要获确认后，按 [执行协议](../wfh-research/references/execution_protocol.md) §3.1 重核既有执行和本轮边界。默认交给新子代理，用户明确要求可观察的独立会话时按 §3.2 处理。ARS 步骤按状态协议 §5 的相应契约交接。
3. 实际产物返回后，按验收入口验收并结束本次指定步骤。
