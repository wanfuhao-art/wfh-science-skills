# FLOW.md 模板（状态板：阶段 + 任务图 + 决策台账 + 未决问题）

> wfh-research 共享包 · 2026-11-13
> 位置：`research/<slug>/FLOW.md`
> `wfh-tickets` 创建任务区与初始状态；发起方按执行协议在实际启动时同步 doing、按 `wfh-close` 在验收后同步结果。执行方只写声明产物。查询和演示只读；接手准备获保存授权时可更新「下一步」。
> 状态计算、冲突与同步的行为以 [state_protocol.md](state_protocol.md) 为准；ARS 来源和字段预检以 [ars_handoff_protocol.md](ars_handoff_protocol.md) 为准。本文件维护布局与阶段定义。
> 原则：**一个文件看全貌；状态只从产物和任务文件推导，不凭记忆。**

---

## 0. 保存后的阅读视图

记录保存后按[课题总览](overview_protocol.md)更新已采用的工作簿。正式排程的下一步记录在本文件的 `## 下一步`。

## 1. 这份文件是什么

`FLOW.md` 保存课题阶段、步骤索引、影响排程的未决项和下一步。新排程的步骤状态和依赖在步骤文件里；研究决定链接 BRIEF 或既有台账。

| 写 | 不写 |
|---|---|
| 阶段状态、当前任务、frontier | 论文正文 |
| 步骤编号与文件路径 | 步骤状态、依赖、执行方式和产出明细 |
| 研究决定来源链接 | 研究决定全文 |
| 未决问题（带消费任务） | 新的研究决策 |
| 下一步启动提示词 | 历史对话 |

发起方核对步骤图后，执行方读取 FLOW、目标步骤及声明输入。

---

## 2. 状态字段

```markdown
Status: stage-<N>-<state>
Current stage: <N> — <阶段名>
Current task: <Tnn> — <标题>（<状态>）
Frontier: <Tnn, Tnn, ...>
Updated: YYYY-MM-DD
```

- `N`：1–8，见 §3。
- `state`：`active` / `waiting-user` / `blocked` / `done` / `todo`。
  - `active`：阶段内正在执行任务。
  - `waiting-user`：等待用户确认、补录或裁决。
  - `blocked`：等待人工测量、ARS 或外部资源。
  - `done`：阶段产出与校验都完成。
  - `todo`：阶段尚未开始。
- `Current task`：当前建议处理的任务；按 `state_protocol.md` §3 在合法且可继续的 doing、frontier 和已解除阻塞的恢复候选中选择。不可启动时注明等待及解除动作，全部完成或尚在规划时可为 `—`。
- `Frontier`：所有 `status: todo` 且 blockers 全部有效 `done` 的任务；完成证明与实际可启动性的区别见 `state_protocol.md` §3。进度查询只在回复重算；`wfh-tickets` 写初始值，发起方实际启动和验收同步后写缓存。
- `Updated`：最后一次改 `FLOW.md` 的日期。

---

## 3. 阶段目录（保留既有 8 个编号）

| # | 阶段 | 产出 | 校验 |
|---|---|---|---|
| 1 | 盘问与决策 | `BRIEF.md` 的研究决定或既有台账 | 有实际确认日期及风险记录 |
| 2 | Brief 合成 | `BRIEF.md` | 已确认问题、主张、证据与验证方式；交接字段按当前 ARS 模式 |
| 3 | 任务图 | `tasks/T*.md`、`FLOW.md` 任务区 | 无环；每条任务五要素齐全；用户确认粒度 |
| 4 | 任务执行 | `tasks/T*.md`（六层记录）、`tasks/assets/` | 每条任务的验收标准 |
| 5 | 成稿整合 | `artifacts/05-draft.md` | 终端 integrate 通过；所需上游任务完成；引用键齐全；交付核对通过且适用原生检查记录齐全 |
| 6 | 审稿 | `artifacts/06-review-report.md` | ARS `academic-paper-reviewer` |
| 7 | 改稿 | `artifacts/07-revision-roadmap.md`、`artifacts/09-response.md` | `revision` 任务逐条通过；终端交付复检；原生检查状态明确 |
| 8 | 定稿 | 本次请求的格式化稿与适用声明 | 按实际模式核对交付及检查记录；不自动执行未请求的格式或声明 |

- 阶段状态只用 `done` / `active` / `waiting-user` / `blocked` / `todo`。阶段表是长期课题导航，不是所有请求的必经清单；未纳入范围的阶段保留 todo 并注记不适用及理由，不伪称 done。独立请求不创建此表。
- 阶段名是内部记录；面向用户时把「任务执行」说成「执行步骤」，把「任务图」说成「步骤安排」。
- 阶段 2 有未决项时状态仍写 `done`，在「校验」列写「含 N 项未决」；未决项不阻塞阶段 3，但必须进「未决问题」区。
- 阶段 4 是任务图执行期；不按「先做完所有分析再写所有正文」推进，按任务逐条推进。
- 阶段 5 与 7 由任务图中的 `integrate` / `revision` 任务驱动；阶段 6 与 8 由 ARS 主导，wfh 只记录状态与产物路径。

---

## 4. 任务图

```markdown
## 任务图

| Task | 步骤记录 |
|---|---|
| T01 | `tasks/T01-<slug>.md` |
| T02 | `tasks/T02-<slug>.md` |
| T03 | `tasks/T03-<slug>.md` |
| T04 | `tasks/T04-<slug>.md` |
```

「会话预算」按单个执行子代理或独立会话计，不是主会话的累计上下文；同一主会话推进多个步骤时，每步另开新子代理。

任务类型：`claim` / `prep` / `ec` / `integrate` / `revision`；`human` 是执行方式，不是类型。`integrate` 是终端整合任务（阶段 5 与阶段 7 各一次）；`revision` 是阶段 7 的单条审稿意见簇任务，编号用 `R01` 起。

### 4.1 状态 token

与任务文件一致：`todo` / `doing` / `done` / `blocked` / `dropped`。

- `human` 任务的 `S` / `M` 指 AI 会话预算，人工机时另计；可在表下用 `*` 标注。

### 4.2 Frontier

- `frontier = { T | T.status = todo 且 T 的所有 blockers 均为有效 done }`。有效完成证明按 `state_protocol.md` §3 核对。
- `blocked` 任务不进 frontier；单列原解除条件、仍缺项与恢复资格。全部条件已满足时可列恢复候选，查询 / next 保持原 token，实际启动才由发起方同步 doing。
- `doing` 任务不进 frontier；只有可继续且无未解停点时才建议恢复。
- `done` / `dropped` 不进 frontier。dropped 的完成范围与依赖处置按状态协议 §3 核对，不自动解锁依赖。
- 初始 frontier 由 `wfh-tickets` 写；之后在查询时只读重算、由发起方在实际启动与验收同步后更新。

### 4.3 无环

- 任务图必须是有向无环图。
- `wfh-tickets` 落盘前做拓扑排序；进度查询时重新核对。
- 发现环 → `TASK_GRAPH_CYCLE`；在响应中报告图无效并停止放行，先修图。status 不向 `FLOW.md` 写无效标记。

### 4.4 任务行与任务文件的关系

- `FLOW.md` 的任务行是**视图**；任务文件是**事实源**。
- 新索引逐行核对编号与课题内相对路径；状态和依赖从任务文件读取。旧版完整表继续按原列校验与同步；冲突按 `state_protocol.md` §2 处理。
- 验收标准、状态与完成记录留在任务文件。

---

## 5. 旧版决策台账视图

```markdown
## 决策台账

> 从 `decisions/LEDGER.md` 同步；不在这里新增决策。只列已确认行；未决行放「未决问题」。

| ID | 决策 | 选择 | 理由 | 可逆性 | 影响章节 |
|---|---|---|---|---|---|
| D01 | <决策> | <选择> | <用户理由> | 高 / 中 / 低 | <Method / Results / ...> |
```

- 只列 `状态: 已确认` 的行；`未决` / `待确认` 行进「未决问题」。
- 已确认行里仍有 `[UNRESOLVED]` 子值时（如 D10 的倍率），台账保留该行，同时在「未决问题」区单列。
- `LEDGER.md` 缺失时，只列 `BRIEF.md` 的「方法决策」表，并在标题下标「来源：BRIEF，未同步 LEDGER」；不造决策。
- 不复制 MDR 的选项与证据；MDR 编号可写在「决策」列或另加 `MDR` 列。
- 台账与 `LEDGER.md` 冲突 → 以 `LEDGER.md` 为准，列出冲突，请用户裁决。

---

## 6. 未决问题

```markdown
## 未决问题

- [UNRESOLVED] <问题>；影响步骤：<既有编号或待安排及关联主张>；依据：<来源>；解决者：<负责人>；解除条件：<可核对的材料或记录>
- [待核验] <事实>：<已查来源；为什么没查到>；消费任务：<Tnn>；核验方式：<...>
```

- 从 `BRIEF.md` 带入未决与待核验事实，补上实际影响和解除条件。按[步骤规范 §6.7](tickets_template.md#67-未决项映射)区分已有消费任务和待安排的范围。
- 继续核对、回环和解除证据按 [状态协议 §3、§6](state_protocol.md)处理。解除后将原行行首标记改为 `[已解决]`，保留原问题并追加日期、解除证据和适用步骤。只解决部分时保留未决标记，说明剩余条件。旧记录已明确写明解除及依据的，按其实际内容读取。

---

## 7. 下一步

这是课题的**唯一持久下一步位置**。新会话从此节定位动作、输入、产出和失败回退，再按本轮授权选择实际动作。进度查询检查它是否与任务图一致。

```markdown
## 下一步

- 命令：`/wfh 只准备 T03 的接手说明`
- 输入：`tasks/T03-literature-evidence.md`、`tasks/assets/T01/TB-C1-01.md`
- 产出：`tasks/T03-literature-evidence.md`、`tasks/assets/T03/TB-LIT-01.md`
- 失败时：缺文献 → 补 `prep` 任务；claim 被证伪 → `/wfh-grill` 重开实际受影响的研究决定
- 更新于：YYYY-MM-DD
- 备注：（用户手写，技能不覆盖）
```

- 命令写一句明确的 `/wfh` 自然语言动作、仍在发布的高级命令、`ARS:<skill>:<mode>` 或人工补件 / 裁决动作；本次范围已完成时写明已完成的范围。旧命令按[动作分派](dispatch_protocol.md) §2 解读。
- 输入 / 产出写精确路径；不写「见任务文件」这类模糊指向。
- `失败时` 至少写一个回退路径；claim 失败必须指向回环，不写「重试」了事。
- 更新时机：保存讨论决定、正式方案或步骤安排，用户明确要求保存接手说明，或实际启动与验收完成状态同步。
- 保留「备注」里的用户手写内容；不覆盖旧备注。
- 按状态协议 §4 核对「下一步」对应执行、等待、规划或范围完成的实际条件。
- 启动提示词按 `state_protocol.md` §5 携带本轮授权范围、限制及来源，只引用 `FLOW.md` + 目标任务文件 + 授权允许的声明输入 + 必要共享协议；不引用历史对话。
- ARS 按 `ars_handoff_protocol.md` 判来源及模式；适用的字段值预检不通过 → `HANDOFF_INCOMPLETE` / `rejected_by: wfh-precheck` / `ars_invoked: false`。其他模式在执行会话读其真实要求，不全套 Schema 1。next 只生成提示词，不实际调用 ARS。

---

## 8. 模板与细节

正式展开、旧课题阶段同步与后续更新见[进度细节](flow_details.md)。
