# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目性质与权威来源

这是科研流程技能插件，主要实现是 Markdown 中的路由、执行协议和模板。Python 3.9 或以上提供本地 Excel 总览导出及维护工具，均使用标准库。样式随技能目录分发。

本文件仅供源码仓库维护，不作为安装后插件的运行时上下文；`.gitattributes` 将其排除在 Git 导出归档之外。发布前对实际导出包执行清单严格校验与隔离安装；直接校验源码目录时，CLI 可能对根目录 `CLAUDE.md` 给出不会被插件加载的警告。

先读 `README.md` 了解产品边界。现行行为以各入口 `SKILL.md` 和 `wfh-research/references/` 共享协议为准；`MIGRATION.md` 说明兼容要求。`docs/SPEC.md`、历史审计及发布记录用于理解设计背景，不能覆盖现行协议。

## 常用维护命令

以下命令均从仓库根目录运行。

协议、插件清单、技能调用边界及包内链接检查：

```bash
python3 -I evals/check_contracts.py
```

评估工具回归测试：

```bash
python3 -I evals/test_eval_tools.py
```

总览导出回归：

```bash
python3 -I evals/test_overview.py
```

确定性内核 `wfhctl.py` 回归：

```bash
python3 -I evals/test_wfhctl.py
```

宿主钩子 `wfh_hook.py` 与权限边界回归：

```bash
python3 -I evals/test_hooks.py
```

工具层（SPI、`run`、`cite-check`、`draft-prep`/`draft-check`）回归：

```bash
python3 -I evals/test_wfh_tools.py
```

P3 科学智能（`graph`/`impact`/`loop`/`packs`/`review-prep`/`workbench`）回归：

```bash
python3 -I evals/test_p3.py
```

P4 离线盲评飞轮（`blind_harness.py`、`triggers.json`、`benchmark_tasks.json`、`citation_bench.json`）回归：

```bash
python3 -I evals/test_eval_harness.py
```

工作簿样式模板由 `evals/build_overview_template.py`（Python 3.9+ 标准库，无私有包依赖）生成。仅调整样式时运行 `python3 -I evals/build_overview_template.py wfh-research/assets/overview-template.xlsx`（可通过 `--font` 指定字体，默认 `Microsoft YaHei`）。研究工作区运行时使用打包模板和 Python 标准库。

运行单个工具测试（此脚本接受 unittest 的类名或方法名）：

```bash
python3 -I evals/test_eval_tools.py OutputChecks.test_manifest_keeps_missing_replies_visible
```

### 能力索引

以下命令要求 `$ARS_ROOT` 已指向由宿主安装信息或其他可靠来源确认的 ARS 文档根，其中应有 `MODE_REGISTRY.md` 和 `.claude-plugin/plugin.json`。不能把历史审计路径或猜测的版本缓存目录当作当前安装。

只读检查索引是否与来源一致：

```bash
python3 -I wfh-research/scripts/refresh_index.py --ars-root "$ARS_ROOT" --check
```

重新生成 `wfh-research/references/skills_index.md`：

```bash
python3 -I wfh-research/scripts/refresh_index.py --ars-root "$ARS_ROOT"
```

索引工具回归，包括目录迁移、来源指纹、清单不一致与只读检查：

```bash
python3 -I evals/verify_index.py --ars-root "$ARS_ROOT"
```

`refresh_index.py --check` 返回 0 表示一致，1 表示过期，2 表示来源或清单存在诊断问题。省略 `--check` 会写文件，即使缺少 ARS 也会写入带诊断的索引；不要用省略 `--ars-root` 的刷新覆盖现有完整索引。脚本使用 `Path.is_relative_to` 和 `str.removesuffix`，维护环境需 Python 3.9 或以上。

### 合成案例与回复检查

生成独立的合成科研工作区；输出目录必须尚不存在，`.scratch/` 已被 Git 忽略：

```bash
python3 -I evals/prepare_cases.py --output .scratch/ux-cases
```

在案例工作区完成宿主演练，并将实际回复保存到 `eval-NN/with_skill/outputs/response.md` 后检查：

```bash
python3 -I evals/check_outputs.py --results .scratch/ux-cases --cases .scratch/ux-cases/evals.json --output .scratch/ux-report.json
```

`prepare_cases.py` 只生成材料，不运行模型。`check_outputs.py` 只检查已保存回复的词汇、文件用途说明及缺失情况，不能判定科研行为正确。另一个文件 `evals/evals.json` 是带模拟 ARS 的协议演练案例集，不是已执行结果。离线检查、源码核对、宿主真实调用应分别报告；真实行为验证需重新加载插件后演练，重点见 `docs/RELEASE-3.2.2.md`。

两份历史评估 HTML 在 `docs/` 下，可单文件打开。修改 [评估查看器模板](docs/templates/eval-review.html) 后，从根目录执行 `python3 -I evals/render_eval_reports.py`。脚本保留两份报告各自的内嵌证据并重建页面，`--check` 只检查模板与页面是否同步。用桌面和窄屏浏览器检查汇总、断言展开、标签页刷新后的草稿恢复和反馈导出。缺失或未测量的指标留空或省略，单组汇总显示实际配置。

## 核心架构

- **插件发现层**：`.claude-plugin/plugin.json` 与 `marketplace.json` 的版本和目录清单须同步。`check_contracts.py` 同时核对实际目录和调用角色。
- **默认入口与阶段入口**：`wfh/SKILL.md` 是可被自然语言触发的统一入口，按四个科研阶段分派，并直接承接查询、接手准备、演示、分步确认和恢复。`wfh-design`（选题与设计）、`wfh-plan`（研究方案与步骤安排）、`wfh-experiment`（实验推进与验收）、`wfh-writing`（写作与投稿）为四个手动阶段入口，默认入口通过 Read 加载对应实现。`wfh-research/SKILL.md` 同时设置 `user-invocable: false` 和 `disable-model-invocation: true`，供入口按需加载协议。
- **确定性内核、工具层、科学智能与宿主守卫**：`wfh-research/scripts/wfh_core.py` 集中管理解析、严格 JSON frontmatter、路径校验、SHA-256 指纹、DAG 和范围策略；`wfh_tools.py` 实现 7 项能力解析、`execute_run`（不采集 git 状态）、`execute_loop`、`cite-check`（仅核验 DOI/书目身份，不做全文蕴含）与 `draft-prep`/`draft-check`；`wfh_graph.py` 构建探索/确证与主张–证据关联图、影响分析（`impact`）与 `review-prep`；`wfh_packs.py` 管理 `wfh-research/packs/` 学科检查清单（`materials-electrochem`、`empirical-stats`）；`wfh_workbench.py` 生成单文件离线 XSS 安全工作台（`课题工作台.html`）；`wfhctl.py` 暴露全部确定性子命令（含 `graph / impact / loop / pack / review-prep / workbench`）。`FLOW.md` 由 `wfhctl sync` 单向派生。插件根 `hooks/hooks.json` 驱动 `wfh_hook.py`（`PreToolUse` / `PostToolUse` / `SubagentStop`），`agents/` 自动发现 `wfh-verifier.md`、`wfh-reviewer2.md`（均严格只读，禁 `Write/Edit/Bash`）与 `wfh-executor.md`（在当前课题文件夹内以独立上下文执行，不依赖 git worktree）。
- **离线盲评套件（P4）**：`evals/blind_harness.py` 与 `evals/triggers.json`、`evals/benchmark_tasks.json`、`evals/citation_bench.json` 支撑防泄题准备、确定性盲评打包、缺失指标保留 `null` 的评分与 mock 引文基准（排除在发布归档之外）。
- **共享协议层**：`wfh-research/references/` 精简至 19 份手写核心协议（总计 ≤ 25 KB）+ 自动生成的 `skills_index.md`。入口、协议、内核和契约检查共同构成实现。
- **研究工作区层**：早期试错使用 `experiments/E<NN>-*/`（`exploratory`）；新课题默认 `BRIEF.md`；正式排程经 `wfhctl` 维护 JSON frontmatter `tasks/` 并单向派生 `FLOW.md`；旧工作区通过 `wfhctl migrate` 升级并备份原 `FLOW.md`。
- **课题总览**：首次由用户明确要求时生成，随后保存记录后按[总览协议](wfh-research/references/overview_protocol.md)更新同名 Excel。总览工具另提供只读证据版本命令，供验收与复核使用。
- **外部能力与索引层**：ARS 提供检索、写作、审稿和专业核验，本仓库不包含其生产代码。`refresh_index.py` 从本插件入口、共享文档以及显式提供的 ARS 文档生成导航与内容指纹；`skills_index.md` 是生成文件，不能手工维护，也不证明技能已被宿主加载。修改入口、共享协议、清单或索引生成器后均可能需要刷新索引。

## 修改行为时必须保留的边界

- 独立小请求直接处理。单独 `/wfh-design` 止于讨论记录；只有明确要求方案或目标包含方案时才整理正式方案。单文件课题可在 BRIEF 追加讨论记录，保留正式方案和已确认历史。
- 查询和演示只读；接手准备默认在回复中交付，明确要求保存时才更新「下一步」及总览；`/wfh-experiment` 验收阶段只验收不补做；要求先确认接手摘要时，在确认后执行指定一步。单说“继续”只接续当前工作；明确授权的多步骤目标才接续推进。旧命令及等待记录按 `MIGRATION.md` 兼容。
- 已有任务图时，每个 AI 可执行步骤使用全新执行子代理，返工也不复用。交接传工作区、任务文件、声明输入、产出和验收要求等指针，不粘贴材料正文或上一步对话。执行子代理只写声明产物和执行证据；主会话读取实际产物后验收并同步任务状态及 `FLOW.md`。验收子代理与执行子代理使用不同上下文。
- 科研建议、研究者确认、证据支持是三个不同状态。交付完成与主张支持程度分开；否定结果也可以满足原定验收标准。样板或新证据影响后续安排时按[状态协议 §6.3](wfh-research/references/state_protocol.md#63-用证据调整后续安排)核对，改变研究解释或设计须走回环确认。
- 步骤文件是状态、依赖、执行方式、产出声明和验收标准的事实源。新 FLOW 核对步骤索引，旧完整表核对实际重复字段。冲突报告原值并停写。步骤状态为 `todo/doing/done/blocked/dropped`；`partial` 是验收结果。已停写的执行可在同步验收后关闭记录，步骤按实际结果保留状态。已验收证据变更时暂停受影响的依赖放行。
- 保留既有工作区路径、状态 token、任务编号和已确认验收标准；不要按 Dxx 编号猜研究决定含义，也不要强制 T01 为某种任务类型。兼容细节查 `MIGRATION.md` 和状态协议。
- ARS 的模式、输入要求、阈值与必要确认以实际版本原文为准。源码索引基线见 `skills_index.md`，实际调用以宿主加载记录和产物为证。维护操作仅修改本仓库。
- 面向科研用户时遵循 `user_output_protocol.md`：中文说明实际进度、缺件和下一步，文件路径附中文用途，内部状态与协议术语不直接倾倒给用户。
