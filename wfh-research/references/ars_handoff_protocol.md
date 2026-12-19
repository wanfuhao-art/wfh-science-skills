# ARS 交接协议

> ARS 原文是 Schema、枚举、评分尺度与阈值的**唯一来源**；本插件不另设第二套门槛。

## 1. 来源三分
- `external-wfh`：作者原稿、数据或 wfh 整理的 `BRIEF.md`，按目标模式普通入口传入。
- `ars-internal`：实际由 ARS 生成的阶段产物；保留原 Passport、回执与 companion，按当前 ARS 内部契约核验，不篡改或伪造身份。
- `unknown`：先核实来源，不靠换入口绕过校验。

## 2. 准备与调用
缺当前模式必需输入或必要确认时记 `HANDOFF_INCOMPLETE` 并停下；可选配置交原生 intake。宿主未注册入口记 `SKILL_NOT_LOADED`。
```text
当前目标：<动作> | 模式：<已核对 mode> | 输入：<文件绝对路径>
来源：<external-wfh / ars-internal / fixture> | 范围：<允许处理部分>
已有确认与依据：<仅当前必需> | 待原生 intake：<无则省略>
```
- 作者已有文献库（`passport.yaml` / `*_literature_corpus.yaml`）只传原路径走 corpus-first，不改写内容。
- 明确要求 Socratic 非生成探索时，若用户改为请求生成候选，须按原生退出标记 `[SOCRATIC-NON-GENERATION-EXIT: explicit_user_request]`。
- 引用审计需区分 DOI 拼写、文内文后匹配、文献身份与全文蕴含核验范围。
- 仍在提问或仅返回提纲时不记正文完成；合成/模拟演练永远标注测试，不冒充真实执行。
