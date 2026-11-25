现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- 项目命令用 `D:\anaconda3\envs\ict\python.exe`；辅助工具（ruff 等）用 `D:\anaconda3\envs\codex\python.exe`。不建 `.venv`，不用 PATH 上的 `python`。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# N04 接续：代码已由 Claude 完成，你负责 Windows 验证、提交、正式复测和闭环

完整计划见 `prompts/codex/N04_mcp_transport_fix.md`，先通读。本文件说明哪些已经做完，以及你从哪里接手。

## 已完成（不要重做）
- N03 的全部改动已单独提交：`ee18a8c`，分支 `task/N02-agentarts-real-chain-preparation`。
- N04 第三节（代码）和第八节中的文档更正已写入工作区，**尚未提交**：
  - `src/ddagent/config.py`：新增 `MCPTransportConfig`（`get_stream` 默认 false，`stateless` 默认 false，`session_idle_timeout_s` 默认 1800）。
  - `src/ddagent/gateway/mcp_server.py`：把 `stateless` 和 idle timeout 传给 SDK 会话管理器。
  - `src/ddagent/gateway/app.py`：`get_stream` 为 false 时，GET /mcp 返回 405 并带 `Allow` 头；在鉴权外层加 `MCPTrace`。
  - 新增 `src/ddagent/gateway/mcp_trace.py`：每个 /mcp 交换写一行 `mcp_http`。
  - `src/ddagent/ops/check_public.py`：新增 `mcp_get_stream` 检查。
  - 新增 `src/ddagent/ops/probe_runtime.py`，以及 CLI 命令 `ddagent mcp probe-runtime`。
  - 测试：`tests/unit/test_mcp_transport_config.py`、`tests/unit/test_mcp_trace.py`、`tests/unit/test_probe_runtime_url.py`、`tests/integration/test_mcp_transport.py`；`test_check_public.py` 与 `tests/integration/conftest.py` 有小改。
  - 文档：`configs/gateway.example.yaml`、`docs/06_environment_deploy.md`、`docs/26_publish_bisect.md`、`docs/OPEN_QUESTIONS.md`、`docs/codex_reports/N03.md`。
- Claude 的验证环境是 Linux、Python 3.12，依赖版本与 pyproject 固定版本一致：
  - pytest 共 1900 项，1 项失败：`tests/unit/test_schemas.py::test_fixture_generator_reproduces_committed_data`（PNG 字节在 Linux 上不一致，改动前在 Linux 上也失败）；
  - ruff 全部通过；
  - 新的集成测试在真实网关进程上复现了 N03 的卡住特征：`get_stream: true` 且连接池为 1 时，tools/list 报 PoolTimeout；改为 405 后通过。
- 本地复现脚本与结果在 `../prep/N04/repro_pool1/`。

## 你要做的事

### 1. 审阅
用 `git diff` 加新文件审阅以上改动。没有发现 bug 就不要重写。确实需要修改的，在 N04 报告里逐条说明原因。

### 2. Windows 回归
```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m pytest
& 'D:\anaconda3\envs\codex\python.exe' -m ruff check src tests
```
- 预期 1900 项全部通过：PNG 那一项在 Windows 上应该通过，N03 时为 1842 passed。
- 有失败就先定位。是本轮改动造成的就修复；不是的，记录后问我。

### 3. 本地前后对比（不开隧道、不耗网页额度）
按 N04 第五节执行，使用真实的 `configs/gateway.yaml`：
1. 复制一份到 `../prep/N04/gateway.get_stream_true.yaml`，只改 `mcp.transport.get_stream: true`。用它启动网关，运行 `probe-runtime --url http://127.0.0.1:8080/mcp --pool 1`，结果存为 `../prep/N04/probe_local.before.json`。预期 tools/list 报 PoolTimeout，退出码 1。
2. 改回默认配置（get_stream false、stateful）后重启，再运行一次，结果存为 `probe_local.stateful.json`。预期退出码 0。
3. 再用 stateless 配置（`stateless: true`、`session_idle_timeout_s: null`）跑一次，结果存为 `probe_local.stateless.json`。预期退出码 0。

注意事项：
- token 只放在进程环境变量里。
- 每次只终止你自己启动的进程，最后核对 8080 端口已不在监听。

### 4. 提交 N04
在当前分支上提交，内容包括第 1–3 步的修改，以及 `prompts/codex/N04_mcp_transport_fix.md` 和本文件。不提交凭据或真实配置。

### 5. 正式窗口
按 N04 第四节（鉴权）和第六节（A1 → A2 →〔B1〕→ S4 →〔S4c〕→ S5）执行。

**开始前必须先问我并等我确认：**
- 开窗的时间和时长上限；
- 本日 agent token 是否按天固定（默认按天固定；我不同意就退回每窗轮换）；
- 平台鉴权头由我自己粘贴，还是走你已获授权的受保护流程。token 不得出现在命令行、文件、截图、日志或聊天里。

执行要求：
- 每次正式请求前，先通过 `check-public`（含 `mcp_get_stream=405`）、公网 `probe-runtime --pool 1`，以及控制台刷新后无 401 的鉴权预检。
- 每次请求后，用 `mcp_http` 日志整理运行时各会话的序列，写入 `../prep/N04/publish_n04.json`。务必记录平台客户端的 User-Agent。
- 遇到第一次有效失败就停窗，按 N03 顺序关窗，额度恢复为 0。

### 6. 正式闭环
S5 通过后，按 N04 第七节另开一个窗口（同样先问我），跑 Santa Rosa 正式链路，直到 accepted 并打开证据页。任一热工具超过 80 秒，立即停下问我。

### 7. 报告
写 `docs/codex_reports/N04.md` 与 `../prep/N04/acceptance_n04.json`，内容按 N04 第八节的要求。同时更新 `docs/26_publish_bisect.md` 的 N04 一节和 `docs/OPEN_QUESTIONS.md`，写入正式复测结果，然后提交。
