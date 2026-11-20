# wfh-science-skills

把研究想法变成可讨论的设计，再按证据推进到实际交付。适用于自然科学、社会科学及交叉研究。

**推荐配套安装：wfh 管研究设计与进度，[ARS（Academic Research Skills）](https://github.com/Imbad0202/academic-research-skills) 做文献检索、写作、审稿与核验。要使用完整科研流程，请安装并启用两个插件。**

| 组件 | 负责什么 | 安装来源 |
|---|---|---|
| **wfh-science-skills（本仓库）** | 问清研究问题、整理方案、安排步骤、记录研究决定、查看进度和验收结果 | [wanfuhao-art/wfh-science-skills](https://github.com/wanfuhao-art/wfh-science-skills) |
| **academic-research-skills（ARS，独立项目）** | 文献检索、专业规划、论文写作、审稿和引用核验 | [Imbad0202/academic-research-skills](https://github.com/Imbad0202/academic-research-skills) |

ARS 需要单独安装，本仓库不包含其代码。只做设计讨论、方案整理和进度管理时，wfh 可以独立使用；涉及上述科研生产能力时需要 ARS。设计借鉴 Matt skills，无需安装 Matt。

## 安装

### Claude Code

推荐使用最新版 **Claude Code**，或 **Claude Desktop 的 Code 标签页**。以下是会话输入框中的插件命令，请**逐条发送**，不要放进系统终端。

先添加并安装 wfh：

```text
/plugin marketplace add https://github.com/wanfuhao-art/wfh-science-skills.git
```

```text
/plugin install wfh-science-skills@wfh-science-skills
```

需要文献检索、写作、审稿或核验时，再添加并安装 ARS：

```text
/plugin marketplace add https://github.com/Imbad0202/academic-research-skills.git
```

```text
/plugin install academic-research-skills@academic-research-skills
```

**安装完成后重新打开会话**，输入 `/` 检查 `wfh-science-skills:wfh` 和已安装的 ARS 入口。第一次可以发送：

```text
/wfh-science-skills:wfh 请说明这个技能适合帮我做什么，先不创建文件或开展研究。
```

之后从 `/wfh` 描述你的目标即可，无需手动切换每个 ARS 模式。本文的 `/wfh` 是简写；找不到命令或遇到重名时，使用完整入口 `/wfh-science-skills:wfh`。

### Codex

装好 Node.js 和 Git 后，在研究项目根目录打开终端并执行：

```bash
npx skills add wanfuhao-art/wfh-science-skills --agent codex --skill '*' --copy --yes
```

这个命令把 **6 个目录**一起复制到项目的 `.agents/skills/`。打开新会话，输入 `$wfh` 开始。入口会读取同级的共享协议和高级技能文件。完整的 ARS 配套流程请使用 Claude Code。

两个 GitHub 仓库目前均可公开读取。终端安装、网络排错和更新见 [完整安装指南](docs/INSTALL.md)。ARS 的可选工具与其他平台安装方式见 [ARS 官方指南](https://github.com/Imbad0202/academic-research-skills/blob/main/docs/SETUP.md)。

## 快速开始

- 讨论研究方向：`/wfh 我想研究固态电池界面，请比较几个有依据的研究方向`。确认后保存讨论记录，研究方案仍是单独一步。
- 讨论后生成方案：`/wfh 帮我问清研究设计，确认后生成研究方案`。系统在研究决定确认后直接衔接整理，你不用再输入高级命令。
- 推进整个研究过程：`/wfh 带我把这个研究想法推进到论文初稿`。系统会衔接讨论、整理文档、安排步骤与实际研究；需要你作研究决定、确认专业配置或补实验材料时停下来说明。
- 直接办一件事：`/wfh 核对这份参考文献` 或 `/wfh 修改这段讨论，保持原结论边界`，不用先填完整研究方案。
- 比较证据：`/wfh 现有计算和实验都提示性能改善，帮我判断能区分哪些解释，先用手头材料`。wfh 先核对两路证据在什么条件下可比，再指出最有区分力的验证或目前能支持的结论范围。
- 先验证再扩大：多个步骤要复用同一方法时，用一小批现有材料检验关键前提。验收时说明结果会改变哪些安排；涉及研究设计的改动交作者确认。
- 长期课题的每个研究步骤在新的执行上下文中完成，主会话只保留研究决定、进度和验收结论；上下文不随步骤累积。
- 查看已在讨论的课题：说“看看进度”；说“继续”时沿用当前课题并恢复当前步骤。新会话可直接指明课题名或进度文件。
- 阅读课题文件：说“打开课题总览”，从现有记录生成 `课题总览.xlsx`。采用总览的课题在后续保存时更新同一个文件。
- 限定本轮范围：例如“先只分析 A，不读取或处理 B”。这个限制会随步骤交接，完成 A 也不会把原定 A、B 两组的整步记为完成。

AI 可以提供有依据的候选与推荐；AI 建议、作者已确认和证据已支持分别记录。原始实验、作者自评及必要确认由研究者提供。

独立请求直接交付结果。新课题获授权保存时，默认用一份 `BRIEF.md` 记录研究问题、决定、证据和下一步。明确要求正式方案时按已有确认整理。进入独立排程和验收后，`FLOW.md` 登记步骤路径、阶段与下一步，`tasks/` 保存每步的状态、证据和验收。

也可以直接说“看看进度”“只准备接手说明，先别执行”“先演示，不写文件”“等我确认后只做 T02”“恢复上次等待的工作”或“只验收，不补做”。

<details>
<summary>高级入口与已有课题</summary>

| 高级入口 | 用途 |
|---|---|
| `/wfh-grill` | 问清设计、比较方案，记录术语与研究决定；不生成研究方案 |
| `/wfh-spec` | 整理已确认研究方案 |
| `/wfh-tickets` | 安排长期课题的可验证步骤 |
| `/wfh-close` | 只验收，不补做研究 |

FLOW.md（进度文件）、BRIEF.md（研究方案）、TERMS.md（术语说明）、decisions/（研究决定记录）、tasks/（步骤记录）保持原路径，旧编号无需重排。旧查询、接手和分步执行命令的用法见 [兼容与回退](MIGRATION.md)。
</details>

<details>
<summary>维护者资料与许可</summary>

- [融合设计与验证边界](docs/ARS-INTEGRATION.md)、[领域词汇](GLOSSARY.md)。
- [早期技能审查](docs/SKILLS-AUDIT.md) 记录收敛命令前的技能盘点与离线验证范围。
- [设计历史](wfh-research/SPEC.md) 和旧 [可用性审计](docs/UX-AUDIT.md) 保留历史结论，现行行为以技能与共享协议为准。
- [索引工具](wfh-research/scripts/refresh_index.py)、[融合检查](wfh-research/evals/check_contracts.py) 与 [评估工具回归](wfh-research/evals/test_eval_tools.py) 供维护者使用；ARS 根由可靠来源显式传入。[协议场景](wfh-research/evals/evals.json) 是待演练的行为案例；文档或词汇检查通过不代表真实会话行为已验收。
- [ARS 能力索引](wfh-research/references/skills_index.md)注明生成时使用的版本。专业检查由 ARS 执行，wfh 核对实际交付和报告。
- 默认入口、四个高级入口和一个内部共享包共六个技能目录。ARS 由独立项目提供。
- CC-BY-NC-4.0，© wanfuhao-art，见 [LICENSE](LICENSE)。盘问及步骤组织参考 mattpocock-skills，未包含其代码。
</details>
