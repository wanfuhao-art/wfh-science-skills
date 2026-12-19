# 失败翻译表

内部标记只用于记录与后台工具输出；面向研究者按右列用中文说明，不念出标记本身。

| 内部标记 | 对研究者说明与一个动作 |
|---|---|
| `ARS_NOT_AVAILABLE` | 文献检索/写作扩展尚未安装或未确认。请按安装指引启用；已装在别处可告诉我位置，我来登记（后台 `link-provider`）。 |
| `PROVIDER_UNAVAILABLE` | 这项能力暂时没有可用的扩展或内置替代。请安装对应扩展，或改用明确标注局限的替代做法。 |
| `SKILL_NOT_LOADED` | 本次会话没有加载该扩展，读到说明不等于能运行。请在已启用扩展的新会话继续。 |
| `HANDOFF_INCOMPLETE` | 还缺这一步必需的材料。请补充具体缺项后继续。 |
| `TASK_ID_INVALID`, `TASK_INDEX_INVALID` | 步骤编号或步骤记录有误/重复。我先核对步骤记录再继续。 |
| `TASK_DEPENDENCY_INVALID`, `TASK_GRAPH_CYCLE` | 步骤先后顺序不成立或互相等待。请确认调整后的顺序。 |
| `FLOW_TASK_CONFLICT`, `FLOW_CACHE_STALE` | 进度表与步骤记录对不上。我先核对差异并更新进度表。 |
| `INPUT_DECLARATION_INCOMPLETE`, `INPUT_MISSING` | 缺少前置材料或材料位置。请补齐后继续。 |
| `EVIDENCE_GAP`, `TASK_DONE_UNVERIFIED` | 预期产出缺失，或验收后文件被改动。需重新核对受影响步骤。 |
| `TASK_BLOCKED` | 前置步骤未完成、另一步正在进行或外部条件未到位。请先处理当前卡点。 |
| `CLAIM_REFUTED`, `DESIGN_INVALID`, `reopen_required` | 检验已完成时如实说明证据不支持原说法；需改研究决定时请作者确认是否重议。 |
| `LOCK_HELD` | 另一操作正在写入同一课题。请稍候再试。 |
| `SCOPE_DENIED` | 这一操作超出本轮允许的范围。请按约定范围操作，或由研究者放宽限制。 |
| `STATE_CHANGED` | 记录刚被更新。我重新读取最新状态后再执行。 |
| `EXECUTION_FAILURE` | 这次计算或操作没有完成。我摘出出错原因，请决定是否重做。 |
| `INDEX_STALE`, `INDEX_INVALID` | 外部扩展目录已过期或不一致。我先核对实际可用的扩展。 |

未知失败：说明动作未完成、结果无法确认，并给出一个可做的检查动作。
