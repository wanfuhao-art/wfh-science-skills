# 科研入口咨询与定位

咨询“该用哪个/怎么用”时保持只读。只有明确要求执行整套流程时才推荐 `academic-pipeline`。

## 定位顺序（避免死锁）
1. 先运行 `wfhctl.py resolve "<ws>" <capability> --json` 解析显式登记的提供者、本地工具与内置回退（可用 `wfhctl.py providers "<ws>" --detect --json` 总览）。
2. 其次使用宿主注入的插件根或用户明确提供的路径。
3. 若当前宿主 Skill 列表已可见 `academic-research-skills:*`，直接委派目标技能，无需提前读其源码。
4. 以上均无且无回退可用时，提示 `wfhctl link-provider` 或报 `PROVIDER_UNAVAILABLE` / `ARS_NOT_AVAILABLE`；**不**猜缓存路径、不读凭证或 settings。

有显式 `$ARS_ROOT` 时可用下列命令只读检查索引（明确要求刷新时才去掉 `--check`）：
```bash
python3 -I "${CLAUDE_PLUGIN_ROOT}/wfh-research/scripts/refresh_index.py" --ars-root "$ARS_ROOT" --check
```

## 收束
给出**一条**推荐路径与**一项**下一步；无 slash 的 ARS 模式用「技能名 + mode」自然语言请求。明确标注“本次仅咨询，未执行”。
