# 研究意图与能力映射

> 仅涉及科研生产或扩展解析时读取；设计讨论、探索记录与本地进度不依赖外部插件。先运行 `wfhctl.py resolve "<ws>" <capability> --json` 选定提供者。模式清单见 [能力索引](skills_index.md)。

| 研究能力 | 外部扩展（ARS 常见模式） | 内置/本地回退与边界 |
|---|---|---|
| `literature.search` | `deep-research`: quick / full / lit-review / systematic-review | 无内置回退；缺扩展报 `PROVIDER_UNAVAILABLE` |
| `paper.retrieve` | `deep-research`: fact-check / three-way-scan | 无内置回退；不伪造全文 |
| `citation.verify` | `academic-paper`: citation-check（含全文蕴含） | `wfhctl cite-check`：**仅核验 DOI 与书目身份，不做全文蕴含** |
| `manuscript.draft` | `academic-paper`: full / plan / outline-only / abstract-only | `/wfh-writing`：受约束单节起草，经 `draft-prep`/`draft-check` 门控 |
| `manuscript.review` | `academic-paper-reviewer`: full / quick / methodology-focus / re-review | 无内置全文审稿；只读预检可用 `wfhctl review-prep` + `wfh-reviewer2`（不等于录用） |
| `manuscript.export` | `academic-paper`: format-convert / disclosure | 本地 `pandoc`/`typst`/`xelatex`/`pdflatex`（自动探测） |
| `analysis.run` | 外部计算/MCP（若已显式登记） | `wfhctl run`：零依赖运行留档、输入输出核对与图表说明 |

整稿改稿（`revision` / `rebuttal-audit`）或全流程（`academic-pipeline`，仅明确要求时）仍须外部扩展；无可用提供者时如实报 `PROVIDER_UNAVAILABLE` 或 `ARS_NOT_AVAILABLE`。
