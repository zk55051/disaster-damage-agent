现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T16 AgentArts 批量客户端与平台对照

遵守 `AGENTS.md` 规则 8：**AgentArts 的 API 细节不得凭记忆或猜测编写。** 只能依据 `docs/agentarts_api_sample/` 中成员 C 提供的真实样例。

## 前置检查（先做）
- 如果 `docs/agentarts_api_sample/` 中没有 `request.json`、`response.*`、`notes.md`（格式见该目录 README）：只实现下面第 1、2、4 项（可配置客户端 + 模拟服务测试），在 OPEN_QUESTIONS 中写"等待 AgentArts API 样例"，然后结束本任务。
- 如果有样例：按样例填写 `configs/agentarts.example.yaml` 的对应字段（真实端点与密钥不写进仓库，只用环境变量），再完成全部事项。

## 先读
- `docs/05_experiments.md` §5.3
- `docs/01_architecture.md` §5.4
- `docs/06_environment_deploy.md` §6
- `configs/agentarts.example.yaml`

## 要做的事
1. `agentarts/jsonpath.py`：最小的路径解析器，支持 `$.a.b`、`$.a[0].b`、`$.a[-1]`；路径不存在时返回 None。
2. `agentarts/client.py`：`AgentArtsClient(cfg)`：
   - 请求：按配置的 method、endpoint、headers（支持 `${ENV}` 展开）和 jinja2 body 模板（变量为 `message`、`conversation_id`；用 `tojson` 过滤器）；
   - 响应 `mode: json`：按 `text_path`、`conversation_id_path`、`trace_id_path` 提取；`mode: sse`：用 httpx-sse 累积 `data:` 行，按 `sse.text_field` 拼接文本，遇 `done_marker` 结束；
   - 超时取 `timeout_s`；**不自动重试**已经发出的请求（对话不是幂等的），只重试连接建立阶段的错误（最多 2 次）；
   - 返回 `AgentArtsResponse(text, conversation_id, trace_id, http_status, latency_s, raw)`，raw 中去掉敏感头。
3. `agentarts/batch.py`，CLI：
   - `agentarts probe-message --task-id <dev 题>`：建 G3 会话，打印完整 user 消息与 session（供成员 C 采集样例，06 §6 第 3 步）；
   - `run agentarts --plan <yaml>`：按 05 §5.3 执行（题目顺序与本地 G3 rep1 相同，来自 T15 的 `expand_plan`）；每题建会话 → 渲染与本地完全相同的 user 消息（复用 T12 的 `render_user_message`）→ 调 API → 若网关没有被接受的提交，则从返回文本解析 `<Answer>` 走 fallback → 写 `runner/agentarts_response.json` → close；支持 `--resume`。
4. 平台对照数据：在 `src/ddagent/eval/parity.py`（评测端，不放在 agentarts 包里）计算 `eval/report.py` 第 9 节所需的字段（逐题官方分差、fallback 提交率、超时率、工具调用数差异），输出 `eval_root/<exp>-AA-G3-rep1/parity.json`，并接入 T15 的报表。
5. 可选：`eval/agentarts_trace.py`（04 §10），仅当样例中包含 Trace 导出格式时实现。

## 测试（新增）
- `tests/unit/test_jsonpath.py`。
- `tests/integration/test_agentarts_client.py`：本地 Starlette 模拟服务，分别以 JSON 与 SSE 模式响应；断言请求头与 body 按模板生成，提取字段正确，超时时的错误处理正确。
- `tests/integration/test_agentarts_batch.py`：模拟服务扮演"AgentArts 中的 Agent"——收到消息后用 ScriptedLLM 通过 MCP 调用网关（FakeBridge），然后返回带 `<Answer>` 的文本。覆盖三种情况：Agent 自己提交；未提交、由客户端 fallback；API 超时（会话被正确关闭并记录）。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
python -m ddagent agentarts probe-message --task-id <dev 题>                  # 由成员 C 在 L 上执行
D:\anaconda3\envs\ict\python.exe -m ddagent run agentarts --plan configs/exp_plan_1126.yaml --limit 2  # 先在 dev 上试，由人执行
```

## 完成后
写 `docs/codex_reports/T16.md`，写明客户端实现所依据的样例文件，以及仍不确定的字段。
