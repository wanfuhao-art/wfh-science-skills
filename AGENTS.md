# 项目维护说明

本仓库维护面向科研的 wfh 技能套件。默认入口 `wfh/` 连接研究设计、证据路线、任务推进和验收。流程借鉴 Matt skills，检索、写作与审稿由独立安装的 Academic Research Skills（ARS）提供。

- 先读 [README](README.md) 了解使用场景，再按改动范围查阅 [维护与验证说明](CLAUDE.md)。根目录技能与 `wfh-research/references/` 中的协议定义当前行为，两份 Claude 插件清单位于 `.claude-plugin/`。
- 独立小请求直接处理。已有研究工作区继续使用 `BRIEF.md`、`FLOW.md`、`decisions/`、`tasks/` 和现有任务编号。研究建议、研究者确认与证据支持分别记录，向用户用中文说明结果、缺件和文件用途。
- 发布或安装改动在隔离目录用 GitHub 安装命令验证。仓库维护文档与运行时技能分开，清单中的技能目录须一同分发，以保留跨目录引用。
- 从根目录运行 `python3 -I evals/check_contracts.py`、`python3 -I evals/test_eval_tools.py`、`python3 -I evals/test_overview.py`、`python3 -I evals/test_wfhctl.py`、`python3 -I evals/test_hooks.py`、`python3 -I evals/test_wfh_tools.py`、`python3 -I evals/test_p3.py` 和 `python3 -I evals/test_eval_harness.py`。行为改动联查相关入口、共享协议、确定性内核、工具层、图谱/工作台和钩子规则。安装、离线检查与真实宿主调用分别验收。
