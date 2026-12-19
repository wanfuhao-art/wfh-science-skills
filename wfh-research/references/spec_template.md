# 研究方案模板（BRIEF.md）

仅搬运与压缩已有确认内容；缺值保留 `[UNRESOLVED]`。

## 3. 模板

```markdown
# <课题标题> — Research Brief

- 课题 slug：<slug>
- 生成：YYYY-MM-DD
- 状态：草稿 / 已确认

## RQ Brief

**Research Question**: <一句疑问句；或 [UNRESOLVED]>

**Sub-Questions**:
1. <子问题 1>
2. <子问题 2>

**FINER Scores**: Feasible: [UNRESOLVED], Interesting: [UNRESOLVED], Novel: [UNRESOLVED], Ethical: [UNRESOLVED], Relevant: [UNRESOLVED]
- 作者原评分与来源：缺失如实标记；AI 建议另列。

**Scope**:
- In scope: <...>
- Out of scope: <...>
- Domain: <...>

## 主张清单（Claim Ledger）
| # | 主张 | 证据状态 | 证据来源 | 验证方式 | 风险 | 溯源 |
|---|---|---|---|---|---|---|

## 未决问题
- [UNRESOLVED] <字段>：<原因与解决者>
```

### 3.1 单文件课题
新课题默认只维护一份 `BRIEF.md`，包含研究决定（含 `decision_key`）、主张清单、待核验项与下一步；需要依赖图或隔离执行时再用 `wfhctl init --mode full` 展开 `tasks/`。材料学扩展仅在适用时作为可选小节追加。
