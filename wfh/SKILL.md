---
name: wfh
description: "讨论科研设计、整理研究方案、安排和验收研究步骤、查看课题进度与 Excel 总览。按需衔接 ARS 检索、写作和审稿。简短的‘继续’或‘看看进度’仅在已有科研上下文时适用。"
---

# 研究设计、推进与交付

先按用户请求和当前对话确定目标。简短跟进沿用当前工作，指向不明时只问接续哪项工作。普通工作沿用原流程，用户指定其他能力时按其选择处理。独立科研请求直接办；需要课题状态时按 [动作分派 §2](../wfh-research/references/dispatch_protocol.md#2-课题定位与继续) 定位。进入科研流程后读 [研究者界面](../wfh-research/references/user_output_protocol.md)。

## 判断当前动作

| 用户目标或说法 | 动作与按需读取 |
|---|---|
| 讨论或比较研究设计 | [研究设计](../wfh-grill/SKILL.md)。讨论后的衔接按动作分派 §3.1 |
| 生成、更新研究方案或出草稿 | [研究方案](../wfh-spec/SKILL.md)。先识别草稿，再按动作分派 §3.1 处理正式方案 |
| 安排研究步骤 | [步骤安排](../wfh-tickets/SKILL.md) |
| 查进度、咨询怎么做或明确刷新能力清单 | [查询入口](../wfh-ask/SKILL.md) 的对应分支 |
| 打开或更新课题总览 | [课题总览](../wfh-research/references/overview_protocol.md) |
| 继续或完成明确的交付目标 | [执行协议](../wfh-research/references/execution_protocol.md) 默认分支。已有任务图时先按 §3.1 核对既有执行，再交给新子代理；单说“继续”只恢复当前步骤 |
| 从想法推进到成稿 | [动作分派](../wfh-research/references/dispatch_protocol.md) §1–3，按已授权目标衔接设计、方案、排程与执行 |
| 只准备接手说明 / 只演示 | 独立请求按动作分派 §1.1；已有课题分别读 [接手准备](../wfh-next/SKILL.md) 或 [高级执行](../wfh-implement-spec/SKILL.md) 的 `--dry-run` |
| 确认后只做指定一步 / 恢复上次等待 | 高级执行入口的常规执行或 `--resume`。明确要求独立会话时使用对应方式 |
| 检索、引用核对、写作、审稿、改稿、格式或明确要求苏格拉底式探索 | [ARS 能力选择](../wfh-research/references/ars_intent_map.md)，按所选模式准备 |
| “做完了”或只验收 | [验收](../wfh-close/SKILL.md)。目标不唯一时只问步骤标题 |
| 证据要求重议原解释或设计 | [回环](../wfh-research/references/reopen_template.md) 并交作者确认 |

用 Read 加载选中的高级入口实现。按该分支的授权和完成条件推进，收尾给实际结果、证据缺口及一个下一步。
