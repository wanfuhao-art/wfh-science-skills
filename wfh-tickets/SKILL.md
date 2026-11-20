---
name: wfh-tickets
description: "根据研究方案或审稿意见安排步骤、依赖和验收标准。"
disable-model-invocation: true
---

# 安排研究步骤

先读 [研究者界面](../wfh-research/references/user_output_protocol.md)。

## 判断与读取

- 默认从已确认方案与已有步骤增量安排；作者明确要求草稿时先在对话展示，保留未确认与未决项，不先要求研究确认。明确要保存时另存标明草稿的独立文件，不覆盖正式 tasks/ 或 FLOW.md、不纳入正式图；草稿不标阶段完成、不设置执行下一步，也不授权生产。
- 改稿从意见原文、现有稿件及其来源开始，不把“收到意见”误当已回应；外部意见不要求先运行本地模拟审稿。
- 建图读 [步骤规范](../wfh-research/references/tickets_template.md) §2–5、§6 的适用分支和 [状态规则](../wfh-research/references/state_protocol.md) §2–3；核对主张时读 [方案规则](../wfh-research/references/spec_template.md) §4.6。
- 写具体步骤时读 [类型模板](../wfh-research/references/tickets_types.md) 对应类型；需要样例时读 [任务样例](../wfh-research/references/tickets_examples.md)。
- 更新进度才读 [进度布局](../wfh-research/references/flow_template.md) §7 与 [进度细节](../wfh-research/references/flow_details.md) §8–9，不加载无关类型和示例。
- 短步骤清单按[动作分派](../wfh-research/references/dispatch_protocol.md) §1 交付。明确调用本入口建立正式步骤安排时，按进度细节 §9 从 BRIEF 展开；作者请求草稿或仅要建议时先交付草稿。

## 动作与输出

1. 按步骤规范 §6.1 核对本次课题范围，安排目标、输入和验收条件已能写清的工作。尚待厘清的问题留在进度的未决区。共用前置和人工测量单列；每步可独立交给子代理并验收。
2. 多步要复用同一证据、方法或交付方式时，按步骤规范 §6.8 选一个样板，明确它检验的假设及依赖其结果的步骤。材料不足先安排补件。引用集中核验，机械迁移按适用范围安排。
3. 核对唯一编号、依赖、无环、执行方式和验收。每条依赖声明步骤文件及必要完成证明。重新排程时按步骤规范 §6.7 补写本次证据已厘清的工作；保留旧编号、未决和取消历史。
4. 用中文展示步骤安排、前置和人工工作；有新的研究取舍、范围、预算或人工承诺时请作者确认并停下。只在已授权目标内做机械拆分和排程时沿用已有确认。
5. 正式安排记录确认依据后按进度细节 §9 保存步骤与索引。把已确认的优先验证映射到实际步骤编号，成为合法候选时写入 FLOW「下一步」；有前置时写实际所需的准备动作。短清单仅写入 BRIEF 或在回复中交付。
6. 改稿按意见簇组织，保留意见原文与作者回应策略，最后加整合检查；改科学说法先回到研究决定。
7. 保存后链接 FLOW 和实际步骤记录。课题已有总览时按[总览协议](../wfh-research/references/overview_protocol.md)用 `--refresh-existing` 同步；本次明确要求总览时才首次生成。

## 边界

不写论文正文、不代定研究判断、不执行生产，不改研究方案、术语和决定来源；已有课题只增量更新。
