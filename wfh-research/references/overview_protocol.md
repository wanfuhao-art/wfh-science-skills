# 课题总览（Excel）与工作台（HTML）

首次生成须用户明确要求；此后保存记录或 `wfhctl close` / `PostToolUse` 钩子自动同步同名 `课题总览.xlsx` / `课题工作台.html`（不新建）。

```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/update_overview.py" "<课题目录>"
python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/update_overview.py" "<课题目录>" --refresh-existing
python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/wfhctl.py" workbench "<课题目录>"
```

只读查询不改文件；文件占用或同名冲突时保留既有文件并提示用户关闭后再运行 `wfhctl sync --with-overview` 或 `--with-workbench`。
