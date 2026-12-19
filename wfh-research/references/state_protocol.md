# 状态、核验与证据协议

图校验、拓扑排序、锁定、CAS 和派生物刷新由 `wfhctl.py` 执行，不再人工维护双表。

## 1. 核心命令
- `status <ws> --json` / `next <ws> --json` / `doctor <ws> --json` / `graph <ws>` / `impact <ws>`：只读查询、血缘图与影响分析。
- `init` / `add-task` / `start` / `close` / `reopen` / `reopen-close` / `sync` / `migrate`：原子写盘（`.wfh/locks/` + `--expected-rev`）。
- `lock` 与 `scope`：并发锁与 `PreToolUse` 范围策略。

## 2. 状态与不变量
- 步骤状态五值：`todo / doing / done / blocked / dropped`。`partial` 仅是验收结果（对应保持 `doing`）。
- `dropped` 不自动解锁下游，需显式调整依赖。
- **交付完成与主张支持分开**：检验本身按原标准完成后，否定结果也可记为检验完成；改变研究解释须作者确认。
- 新课题 `FLOW.md` 由 `wfhctl sync` 单向派生；旧课题用 `wfhctl migrate --dry-run` 预览后迁移。

### 6.2 证据版本
`wfhctl close --result complete` 自动校验前置与产出（含目录），计算 SHA-256 并写入 JSON frontmatter 的 `evidence_versions`。只读核对可用：
```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/wfhctl.py" check-evidence "<课题目录>" "tasks/T01-<slug>.md"
```
证据缺失、为空或变更时 `doctor` 报待复核并暂停依赖放行。

### 6.3 用证据调整后续安排
若样板或新证据推翻后续前提、使步骤冗余或暴露冲突：暂停受影响步骤，在完成记录说明依据；需改研究设计或解释时运行 `wfhctl reopen` 交作者裁决，保留原编号与历史。
