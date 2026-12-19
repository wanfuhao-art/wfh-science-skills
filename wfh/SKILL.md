---
name: wfh
description: "科研助手总入口：选题与研究设计、研究方案、实验推进与验收、写作与投稿、查看课题进度。Research assistant: design a study, plan it, run and check experiments, write and submit. 简短“继续”“看看进度”仅在已有科研课题时适用。"
---

# 科研助手

只用科研语言回复，遵循 [研究者界面](../wfh-research/references/user_output_protocol.md)。后台工具 `python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/wfhctl.py"`（下称“工具”，Codex 取上级目录）只由 AI 调用，不向研究者展示命令、参数或记录格式。

## 按研究阶段分派

| 研究者常说 | 阶段 | 读取 |
|---|---|---|
| “我想研究…”“帮我理清问题、比较思路” | 选题与设计 | [选题与设计](../wfh-design/SKILL.md) |
| “整理成方案”“安排步骤和排期” | 研究方案 | [研究方案](../wfh-plan/SKILL.md) |
| “先试一下”“记录这次分析”“结果算通过吗” | 实验推进与验收 | [实验推进与验收](../wfh-experiment/SKILL.md) |
| “写方法/结果”“查文献”“投稿前挑刺”“回审稿意见” | 写作与投稿 | [写作与投稿](../wfh-writing/SKILL.md) |

规模判断与课题定位见 [动作分派](../wfh-research/references/dispatch_protocol.md)；单次小请求直接交付，不先建课题。

## 总入口直接处理

- **看进度 / 继续**：工具 `status "<课题>" --json`（只读），中文报到哪一步、还缺什么、建议的一个下一步；“继续”只接续当前动作。
- **课题总览与工作台**：按 [总览协议](../wfh-research/references/overview_protocol.md) 刷新 `课题总览.xlsx`、`课题工作台.html`。
- **该用哪个功能 / 外部扩展**：读 [咨询协议](../wfh-research/references/routing_protocol.md) 与 [能力映射](../wfh-research/references/ars_intent_map.md)，只咨询不执行。
- **第一次使用**：一句话介绍四个阶段，再问研究主题；获同意后用工具 `init` 建课题文件夹，学科匹配时用 `pack apply` 套用学科检查清单（材料与电化学 / 实证统计）。
