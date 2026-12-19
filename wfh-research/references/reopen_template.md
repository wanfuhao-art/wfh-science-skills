# 回环包（REOPEN）

当可重复证据推翻主张（`CLAIM_REFUTED`）或暴露设计无法支撑结论（`DESIGN_INVALID`）时，先向作者展示并确认分类，再运行：
`wfhctl reopen <ws> --task <ID> --classification CLAIM_REFUTED --title "<摘要>"`

- 状态流转：`open` → `accepted` / `rejected` → `closed`（所有受影响方案与步骤同步有证据后才用 `wfhctl reopen-close --resolution closed` 关闭）。
- `open` 态回环包会自动阻断 `wfhctl next` / `start` 及总览下一步。
- 最小字段：标题 `# REOPEN-NNNN: <摘要>`、`- 日期：`、`- 状态：`、`- 来源任务：`、`- 分类：`，以及 `## 触发证据`、`## 受影响的任务`、`## 处理记录`。编号不复用、不删除。
