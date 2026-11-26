# prompts/runtime：运行时提示词（实验协议）

这些文件是实验协议的一部分。预登记阶段 2（05 §6）会记录它们的 sha256，冻结后不得修改。

| 文件 | 用途 | 使用方 |
| :--- | :--- | :--- |
| `agent_user_template.md` | G1–G3 的单条 user 消息模板（本地 Runner 与 AgentArts batch 完全相同） | `agent/prompts.py` |
| `rules_block.md` | 插入模板 `{{RULES_BLOCK}}` 处的规则，G1–G3 相同 | 同上 |
| `g0_slot_extraction.md` | G0 的一次性槽位抽取 | `pipelines/g0_fixed.py` |
| `agentarts_batch_agent_system.md` | AgentArts batch 应用的系统提示词（成员 C 粘贴到控制台） | AgentArts |
| `agentarts_demo_agent_system.md` | AgentArts demo 应用的系统提示词（内含 rules_block 的原文副本） | AgentArts |

渲染规则（`agent/prompts.py`）：
- 占位符 `{{SESSION}}`、`{{RULES_BLOCK}}`、`{{QUESTION}}`、`{{CONTEXT}}`、`{{ANSWER_FIELDS}}` 做**字面替换**，不用 `str.format` 或 jinja，避免与 JSON 花括号冲突。
- 插入的块先去掉首尾空白行；整条消息末尾保留一个换行。
- `{{CONTEXT}}` = `"Sample Metadata:\n" + json.dumps(metadata, indent=2, ensure_ascii=False)`；`{{ANSWER_FIELDS}}` = DORA `answer_fields_hint` 的带出处复制。

与 DORA 官方提示词（`third_party/DORA/dora/agent/prompts.py`）的差异，只有以下四处：
1. GUIDELINES 第 2 条：文件路径改为句柄；
2. GUIDELINES 第 3 条：把"rejection"也列为需要处理的返回；
3. 新增 SESSION、RULES、SUBMISSION 三段；
4. ANSWER FORMAT 中"文件路径值"改为"输出文件的句柄"。

修改 `rules_block.md` 时，必须同步修改 `agentarts_demo_agent_system.md` 中的副本：R1–R8 必须逐字一致（demo 不含 R9，因为演示时允许向用户询问任务编号）。T12 的测试会检查这一点。

N05-A（2026-11-25，America/New_York）按用户授权补充 R7 的矢量要素计数口径和 R8 的 evidence 示例；G1/G2/G3 渲染后的 RULES 保持完全相同。用户明确选择兼容现有契约：普通数值字段对应一个字符串，`scalar_dict` 保留与答案同结构的逐叶字符串引用，禁止把标量引用包装为 `{value_ref: ...}` 或附加解释对象。此为提示词说明，不修改工具 Schema、Guard 或预算。

A1 的账本证据表明已记录的 E-05 来自嵌套 evidence 中的字符串命中 S0 路径检查，未证实 session 复制错误；另两次 E-12 为普通数值字段传入对象。原始错误 session 参数不可取得，因此不触发本轮“证实复制错误才增加规则”的条件，SESSION 段保持原文。这些修改均在既有新增 RULES 段内，沿用上述与 DORA 的四处差异，不改官方 GUIDELINES 或另增差异。每个运行时文件的前后 SHA-256 记录于工作区 `prep/N05/runtime_prompt_hashes.json`，汇总见 [N05 报告](../../docs/codex_reports/N05.md)；已有预登记不覆盖，新正式运行仍须独立满足登记校验。
