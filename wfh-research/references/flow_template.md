# 进度视图（FLOW.md）

新工作区的 `FLOW.md` 由 `wfhctl sync` 根据 `tasks/*.md`、`BRIEF.md` 和 `decisions/*.md` **单向派生**（首行含生成标记），请勿手工编辑。

- 查看进度：`wfhctl status <ws> --json`
- 重建视图：`wfhctl sync <ws>`（加 `--with-overview` 同时更新 Excel）
- 检查冲突：`wfhctl doctor <ws> --json`
- 旧课题升级：`wfhctl migrate <ws> --dry-run`，核对无误后去掉 `--dry-run`（自动备份原 `FLOW.md` 至 `.wfh/backups/FLOW.md.pre-migrate`）。
