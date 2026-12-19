# 执行与上下文隔离

## 1. 授权与停点
以用户当前请求为唯一授权边界。需新研究决定、ARS 原生确认、人工返回物、关键缺件或超范围时停下。缺 ARS 时报 `ARS_NOT_AVAILABLE`，不改用 `direct` 冒充生成论文正文。

## 2. 一步一新执行助手
有步骤安排时，每个 AI 步骤交给全新 **`wfh-executor`**（独立上下文，只写声明产出）；验收另开只读 **`wfh-verifier`**（禁 `Write/Edit/Bash`）。主会话只保留调度、摘要与验收结论。
- **只传指针，不传正文**：交接给出工作区路径、步骤记录、声明输入与产出、验收标准和本轮限制，不粘贴历史对话或材料全文。
- **职责硬隔离**：`wfh-executor` 只写声明产出与证据，禁止改 `FLOW.md`、`BRIEF.md`、`.wfh/` 或调用 `wfhctl` 状态变更命令（由 `hooks/hooks.json` 强制拦截）。
- **启动前检查**：运行 `wfhctl start <ws> --task <ID>` 核验无活跃执行、无图冲突、无 `open` 回环且前置已完成；如需排除读取文件（如盲分析），配合 `wfhctl scope start --deny-read ...`。
- **有界计算循环**：迭代寻优或参数扫描用 `wfhctl loop --max-iter N --budget-seconds S` 并显式设停止条件（`--stop-file` / `--stop-regex` / `--metric-spec`），不写无界循环。
- **投稿前预审**：定稿前运行 `wfhctl review-prep` 后派只读 **`wfh-reviewer2`**（禁 `Write/Edit/Bash`）做对抗式检查。
- **无独立助手环境降级**：明确告知未隔离并在当前会话按相同指针边界执行。

## 3. 收尾
执行返回后，主会话（或 `wfh-verifier`）读取实际产物并运行 `wfhctl close`。仅 `complete` 绑版本后解锁下游。

### 4.1 定位异常再返工
重复失败或结果矛盾时先保留原证据，构造最小可复现例子，每次缩小一个因素并配正常对照；若可重复且违背原预期，按[状态协议 §6.3](state_protocol.md#63-用证据调整后续安排)走回环。
