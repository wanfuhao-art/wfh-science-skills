# 步骤规范（tasks/）

用 `wfhctl add-task` 创建，顶部为严格 JSON frontmatter，正文只保留必要研究信息：

```markdown
---
{
  "id": "T01",
  "title": "标题",
  "kind": "prep",
  "status": "todo",
  "stage": 4,
  "deps": [],
  "executor": "direct",
  "inputs": ["BRIEF.md"],
  "outputs": ["tasks/assets/T01/result.md"]
}
---
# T01 — 标题
## 目标
...
## 验收标准
- [ ] 可观察通过条件与原判定规则。
## 结论
待执行
## 完成记录
```

- **类型**：`prep` / `claim` / `ec` / `review` / `revision` / `integrate` / `finalize`。
- **执行方式**：`direct` / `human` / `ARS:<skill>:<mode>`（`human` 等待返回物前保持 `todo`，仅资源受阻时标 `blocked`）。
- **依赖与样板**：每条 `deps` 须在 `inputs` 声明完成证明路径；多步复用同一方法时先跑小样板。
- **产出位置**：附件放 `tasks/assets/T<nn>/`；仅 `direct` 的 `revision` 与终端 `integrate` 可串行更新 `artifacts/05-draft.md`、`artifacts/09-response.md`。
- **验收原则**：交付完成与主张支持分开，否定结果满足原检验标准亦可验收通过；旧任务迁移运行 `wfhctl migrate`。
