---
name: wfh-experiment
description: "实验推进与验收：快速试错、按步骤推进、记录每次计算或分析、按原标准验收结果，结果不符时重议设计。Run trials, execute planned steps, log analyses, and check results against criteria."
disable-model-invocation: true
---

# 实验推进与验收

先读 [研究者界面](../wfh-research/references/user_output_protocol.md)、[执行协议](../wfh-research/references/execution_protocol.md) 与 [状态协议](../wfh-research/references/state_protocol.md)。后台工具 `python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/wfhctl.py"` 仅由 AI 调用。

## 推进

1. **先试一下**：工具 `explore "<课题>" "<标题>"` 建探索记录（不进入正式结论）；值得确证时经作者同意用 `promote` 转为正式主张与步骤。
2. **按步骤推进**：工具 `start "<课题>" --task <编号>` 检查前置是否完成、有无进行中的执行；每步交给独立执行助手 **`wfh-executor`**，只传步骤位置、材料清单与本轮限制。
3. **记录计算或分析**：工具 `run "<课题>" [--task <编号> --bind] -- <分析程序>` 自动留存输入、参数、输出与图表说明；参数扫描用 `loop ... --max-iter N` 并设停止条件。
4. **数据或图改了**：工具 `impact "<课题>" --changed --json`，中文说明受影响的结果、图表、主张与草稿段落。

## 验收

5. 独立核对实际产物（长稿或大步骤派只读核查助手 **`wfh-verifier`**）；ARS 产物按 [交接协议](../wfh-research/references/ars_handoff_protocol.md) 核对。逐条给出 通过 / 未通过 / 待定 与证据位置，把“做完了”与“结论站得住”分开。
6. 工具 `close "<课题>" --task <编号> --result <complete|partial|blocked|dropped>` 记录结果、锁定证据版本并刷新进度与总览。
7. 证据推翻原主张或设计时读 [回环模板](../wfh-research/references/reopen_template.md)，经作者确认后运行 `reopen`。本阶段不擅自改研究决定。
