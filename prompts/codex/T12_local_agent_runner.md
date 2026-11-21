现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T12 本地 Agent Runner（OpenAI 兼容）、提示词渲染、admin CLI

遵守 `AGENTS.md`。Runner 是 G1–G3 主实验的执行者，也是 AgentArts 对照的基准，所以它的行为必须与 01 §5.3 完全一致，并且可复现。

## 先读
- `docs/01_architecture.md` §5.3、§7（预算）
- `docs/02_contracts.md` §6.1、§6.3（`llm` 字段）
- `prompts/runtime/agent_user_template.md`、`prompts/runtime/rules_block.md`
- `configs/llm.example.yaml`
- DORA 源码（只读）：`dora/agent/prompts.py`（`_TYPE_DISPLAY`、`answer_fields_hint`、`to_model_tool_name`）、`dora/agent/runner.py`（`extract_answer`、`_parse_json_object`、`message_text`）
- 已安装 `openai==2.31.0` SDK 与 mcp SDK 客户端的源码（确认 `AsyncOpenAI`、`chat.completions.create` 的参数，以及 Streamable HTTP 客户端如何传请求头）

## 要做的事
1. `agent/dora_compat.py`：带出处地复制 `_TYPE_DISPLAY`、`answer_fields_hint`、`to_model_tool_name`、`extract_answer` 及其依赖的解析函数（如 T10 已复制了 `answer_fields_hint`，在此合并）。`tests/dora/test_agent_dora_compat.py` 与 DORA 原函数逐一比对。
2. `agent/prompts.py`：
   - `render_user_message(context, session) -> str`：读取两个模板文件，对占位符 `{{SESSION}}`、`{{RULES_BLOCK}}`、`{{QUESTION}}`、`{{CONTEXT}}`、`{{ANSWER_FIELDS}}` 做**字面替换**（不用 str.format，也不用 jinja，避免与 JSON 花括号冲突）。
   - `CONTEXT` = `"Sample Metadata:\n" + json.dumps(metadata, indent=2, ensure_ascii=False)`（与 DORA `sample_context` 的写法一致）；`ANSWER_FIELDS` = `answer_fields_hint(answer_fields, answer_format)`。
   - `prompt_templates_sha256()`：两个模板文件内容的哈希（用于预登记）；`rendered_sha256(text)`。
3. `agent/llm.py`：`LLMClient(cfg)`，基于 `AsyncOpenAI`（关闭 SDK 自带重试，由我们控制）：
   - `complete(messages, tools) -> LLMResponse(content, tool_calls[{id, name, arguments_json}], usage, latency_s, raw_finish_reason)`；
   - 重试：01 §7（最多 3 次，2/4/8 s 退避；429 遵守 Retry-After，最多 30 s），只重试 429、5xx、超时与连接错误；
   - 参数：model、temperature、max_tokens、`tool_choice="auto"`；`parallel_tool_calls` 只在配置 `send_parallel_tool_calls: true` 时发送；`extra_body` 原样透传。
4. `agent/mcp_client.py`：`GatewayMCP(url, token)`：Streamable HTTP 连接（带 Bearer），`list_tools()` 转成 OpenAI function 规格（`{"type":"function","function":{"name","description","parameters"}}`）；`call(name, args) -> (observation_dict, text)`。另有 `AdminClient(base_url, admin_token)` 封装 03 §1 的 admin API。
5. `agent/scripted.py`：`ScriptedLLM`，接口与 LLMClient 相同。脚本中每一步可以是固定的工具调用或最终文本，也可以是函数（根据前一个 Observation 生成调用，例如取出其中的句柄）。供测试与故障注入使用。
6. `agent/loop.py`：`run_one(task_id, group, run_id, split, llm, gw, admin, cfg) -> RunOutcome`，严格按 01 §5.3：
   - 只发**一条 user 消息**（与 DORA 协议一致，不加 system 消息）；
   - 每轮：检查剩余时间（距 deadline 不足 `request_timeout_s` 时停止）→ 调 LLM → 有 tool_calls 时按顺序逐个调用，把 Observation 文本作为 `role=tool` 消息追加（带 tool_call_id）→ 否则结束；
   - 轮数上限 25；会话 submitted 后，若模型继续调用工具，照常返回 E-11 的 Observation，并在下一轮结束；
   - 结束后：若没有被接受的 agent 提交，用 `extract_answer` 从最后一条含 `<Answer>` 的助手消息解析答案，调 `fallback_submit`（解析失败时 answer 为 `{}`，同时附上 raw_text）；
   - 回填 `llm_usage`（model、base_url 主机名、温度、max_tokens、提示词哈希、轮数、token 数、按配置单价估算的费用）；然后 close；
   - 写 `runner/transcript.jsonl`（每轮一行：时延、usage、工具调用名称、错误）、`runner/messages.json`（完整消息列表）与 `runner/usage.json`（汇总的 token 与费用）。
   - LLM 调用重试耗尽时：close(reason=`infra_aborted`)。
7. CLI：
   - `run local --group G1|G2|G3 --split dev|test --run-id <id> [--limit N] [--task-ids ...] [--gateway-url http://127.0.0.1:8080] [--concurrency 1]`；
   - `admin new-session --group --task-id --run-id --split`、`admin close --session --reason`；
   - `prompt render --session <s>`（打印完整 user 消息）。
   - `--split test` 时先调用 `prereg verify`，不通过则拒绝运行。

## 测试（新增）
- `tests/unit/test_prompts.py`：占位符全部被替换；用一个迷你公开清单渲染出的文本做快照；模板改动后哈希随之改变；`rules_block.md` 的 R1–R8 与 `agentarts_demo_agent_system.md` 中的副本逐字一致（见 `prompts/runtime/README.md`）。
- `tests/unit/test_llm_client.py`：起一个本地 Starlette 假 OpenAI 服务（`/v1/chat/completions`），覆盖正常返回、工具调用、429 带 Retry-After、500 后成功、重试耗尽。本地回环不算外网，不加 `network` marker。
- `tests/integration/test_runner_scripted.py`（ScriptedLLM + FakeBridge 网关）：
  - 正常提交（G2）；
  - 不提交时 fallback 解析 `<Answer>`；
  - G3 第一次提交缺 evidence 被拒，第二次改正后被接受；
  - 一轮中多个工具调用按顺序执行；
  - 轮数上限；
  - deadline（把预算调小）；
  - LLM 重试耗尽 → infra_aborted；
  - transcript 与 messages 文件结构正确。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m ddagent run local --group G2 --split dev --limit 2 --run-id dev-G2-try1   # 由人执行（需主 LLM 的 key 与真实数据）
```

## 不要做
- 不要修改 `prompts/runtime/` 的文本（属于实验协议）。模板若有问题，写进 OPEN_QUESTIONS。
- 不要为不同组改变提示词，G1–G3 必须是同一份文本。

## 完成后
写 `docs/codex_reports/T12.md`。
