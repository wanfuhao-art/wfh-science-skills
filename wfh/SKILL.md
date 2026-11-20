---
name: wfh
description: "讨论科研设计、比较证据路线、整理方案、推进或验收研究步骤。查看课题进度、预览接手说明或恢复原工作。按需衔接 ARS 检索、写作和审稿。简短的‘继续’或‘看看进度’仅在已有科研上下文时适用。"
---

# 研究设计、推进与交付

先按用户请求和当前对话确定目标。简短跟进沿用当前工作，指向不明时只问接续哪项工作。普通工作沿用原流程，用户指定其他能力时按其选择处理。独立科研请求直接办；需要课题状态时按 [动作分派 §2](../wfh-research/references/dispatch_protocol.md#2-课题定位与继续) 定位。进入科研流程后读 [研究者界面](../wfh-research/references/user_output_protocol.md)。

## 判断当前动作

| 用户目标或说法 | 动作与按需读取 |
|---|---|
| 讨论研究设计、比较能区分不同解释的证据 | [研究设计](../wfh-grill/SKILL.md)。讨论后的衔接按动作分派 §3.1 |
| 生成、更新研究方案或出草稿 | [研究方案](../wfh-spec/SKILL.md)。先识别草稿，再按动作分派 §3.1 处理正式方案 |
| 安排研究步骤 | 短清单按[动作分派](../wfh-research/references/dispatch_protocol.md) §1；正式排程读[步骤安排](../wfh-tickets/SKILL.md) |
| 查进度 | [动作分派 §2](../wfh-research/references/dispatch_protocol.md#2-课题定位与继续) 区分单文件与已有 FLOW；后者读[状态协议](../wfh-research/references/state_protocol.md) §1–4 |
| 咨询科研路径 / 更新能力清单 | [咨询协议](../wfh-research/references/routing_protocol.md)。咨询只读，只有明确要求更新时才写索引 |
| 打开或更新课题总览 | [课题总览](../wfh-research/references/overview_protocol.md) |
| 继续或完成明确的交付目标 | [执行协议](../wfh-research/references/execution_protocol.md) 默认分支。已有任务图时先按 §3.1 核对既有执行，再交给新子代理；单说“继续”只接续当前工作 |
| 排查已有分析的异常或重复失败 | [异常排查](../wfh-research/references/execution_protocol.md#41-定位异常再返工)。有步骤记录时按执行协议核对执行范围；纯验收仍走验收入口 |
| 从想法推进到成稿 | [动作分派](../wfh-research/references/dispatch_protocol.md) §1–3，按已授权目标衔接设计、方案、排程与执行 |
| 只准备接手说明 / 只演示 | 独立请求和单文件课题按动作分派 §1.1–2；已有 FLOW 按[状态协议](../wfh-research/references/state_protocol.md) §1–3、§5。演示在回复中交付 |
| 确认后只做指定一步 / 恢复上次等待 | [执行协议](../wfh-research/references/execution_protocol.md) §2、§3.1–3.2。确认后执行本步并按原标准验收；恢复先核对原工作 |
| 检索、引用核对、写作、审稿、改稿、格式或明确要求苏格拉底式探索 | [ARS 能力选择](../wfh-research/references/ars_intent_map.md)，按所选模式准备 |
| “做完了”或只验收 | [验收](../wfh-close/SKILL.md)。目标不唯一时只问步骤标题 |
| 证据要求重议原解释或设计 | [回环](../wfh-research/references/reopen_template.md) 并交作者确认 |

用 Read 加载当前动作所指的实现或协议。按该动作的授权和完成条件推进，收尾给实际结果、证据缺口及一个下一步。
