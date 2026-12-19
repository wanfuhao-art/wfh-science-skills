# ARS + wfh 路由索引（生成文件）

仅定位，不证明已读取、已加载、已验证或研究已执行。推荐前读取目标 SKILL 与模式要求的支持文件。

- 来源 ARS：`未提供`；运行时显式提供当前根，不保存安装路径。
- ARS 状态：ARS_NOT_AVAILABLE
- 实际 ARS 模式记录：0；wfh 执行入口：5（默认 1，阶段 4）；可读入口：5
- 来源指纹 SHA-256：`43d4b69aae52b240a8fdb21d4ffb56c48a464e14f1af49315a287da0423527a7`；输入文件：28
- 刷新 / 只读检查：[路由协议](routing_protocol.md)；工具：[refresh_index.py](../scripts/refresh_index.py)

## 诊断

ARS_NOT_AVAILABLE: pass --ars-root from a verified current installation

## 5 个 wfh 执行入口（一个默认入口）

| 名称 | slash | frontmatter 描述 | 路径 | 主要支持协议 |
|---|---|---|---|---|
| wfh | /wfh | 科研助手总入口：选题与研究设计、研究方案、实验推进与验收、写作与投稿、查看课题进度。Research assistant: design a study, plan it, run and check experiments, write and submit. 简短“继续”“看看进度”仅在已有科研课题时适用。 | [SKILL](../../wfh/SKILL.md) | [dispatch_protocol](dispatch_protocol.md)、[state_protocol](state_protocol.md)、[execution_protocol](execution_protocol.md)、[routing_protocol](routing_protocol.md)、[overview_protocol](overview_protocol.md)、[ars_intent_map](ars_intent_map.md) |
| wfh-design | /wfh-design | 选题与研究设计：理清研究问题，比较假设与验证思路，查证关键事实，记录你确认的研究决定。Frame a research question, compare hypotheses and evidence routes, record confirmed decisions. | [SKILL](../../wfh-design/SKILL.md) | [grilling_protocol](grilling_protocol.md)、[decision_classes](decision_classes.md)、[grilling_tree](grilling_tree.md)、[terms_template](terms_template.md)、[mdr_template](mdr_template.md)、[reopen_template](reopen_template.md) |
| wfh-experiment | /wfh-experiment | 实验推进与验收：快速试错、按步骤推进、记录每次计算或分析、按原标准验收结果，结果不符时重议设计。Run trials, execute planned steps, log analyses, and check results against criteria. | [SKILL](../../wfh-experiment/SKILL.md) | [execution_protocol](execution_protocol.md)、[state_protocol](state_protocol.md)、[ars_handoff_protocol](ars_handoff_protocol.md)、[reopen_template](reopen_template.md) |
| wfh-plan | /wfh-plan | 研究方案：把已确认的研究决定整理成正式方案，安排步骤、先后顺序和验收标准；也可按审稿意见安排改稿步骤。Turn confirmed decisions into a study plan with verifiable steps. | [SKILL](../../wfh-plan/SKILL.md) | [spec_template](spec_template.md)、[tickets_template](tickets_template.md)、[flow_template](flow_template.md)、[overview_protocol](overview_protocol.md) |
| wfh-writing | /wfh-writing | 写作与投稿：依据已确认结论和核验过的文献起草论文单节，核验参考文献，投稿前模拟审稿人挑刺；整稿、改稿与回复审稿意见交给 ARS。Draft a section, verify references, pre-submission critique. | [SKILL](../../wfh-writing/SKILL.md) | [spec_template](spec_template.md)、[terms_template](terms_template.md)、[ars_intent_map](ars_intent_map.md)、[ars_handoff_protocol](ars_handoff_protocol.md)、[integrity_selfcheck](integrity_selfcheck.md) |

## ARS 模式

路径均相对上方 ARS 根；升级或迁移后重新 refresh，索引不把旧缓存路径当默认安装。
下列 slash 只列当前 commands 文件中可核对的映射。无 slash 的行可用「请使用 academic-research-skills:<技能>，mode=<模式>，<请求>」。
`(pipeline)` 是编排入口而非命名模式；`resume_from_passport=<hash>` 是恢复参数，使用前须读其 opt-in 协议。

| Skill | mode / 入口 | 注册表产出与触发 | 路径 | 真实 slash 命令文件 |
|---|---|---|---|---|

## 支持文件导航

导航指向真实目录；具体 mode 所需文件从 SKILL 对应分支读取，目录存在不等于模式契约已核验。

| Skill | 支持协议定位 |
|---|---|

wfh 支持协议见 [共享总览](../SKILL.md)。ARS 路由以当前根下 shared/references/routing_core.md 与 intent_clarification_protocol.md 为准。
