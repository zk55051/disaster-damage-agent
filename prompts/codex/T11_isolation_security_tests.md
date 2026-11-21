现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T11 隔离、异常矩阵、安全测试（并修复发现的问题）

遵守 `AGENTS.md`。本任务以测试为主：系统地证明网关满足 00 §7.5 与 02 §7，并修复测试暴露出的缺陷。测试必须在 W 与 L 上都跑过。

## 先读
- `docs/02_contracts.md` §7
- `docs/03_gateway_spec.md` 全文
- `docs/01_architecture.md` §8、§9、§11
- `docs/00_final_integrated.md` §7.5

## 要做的事
1. `tests/integration/test_exceptions_matrix.py`：E-01 至 E-17 每个错误码至少一个**端到端**用例（经 MCP 端点、FakeBridge），断言 Observation 的 status/code/retryable/source，以及 calls.jsonl 中的对应记录。信息类与告警类编码（E-03、E-07、E-08、E-09）不改变 status，改为断言事件与记录。对 G1 与 G2 分别运行，确认 enforce 与 shadow 的差异符合 01 §6。
2. `tests/integration/test_isolation.py`：
   - 两个会话（同题、不同题）用 `anyio` 并发交错调用 20 次，产物、句柄、记录互不串扰；
   - 同一题 a1 失败后以 a2 重跑：a1 的旧掩膜不会被 a2 当作产物（stale 文件场景）；
   - 调用过程中客户端断开：锁被释放，没有半提交的产物，会话可以继续；
   - 缓存全部命中时 4 个会话并发，记录确定（与串行运行的 Observation 逐字相同，时间字段除外）。
3. `tests/integration/test_security.py`：缺 token、错 token、admin 远程来源、参数中带 `..`/绝对路径/URL、参数超过 1 MB、跨会话句柄、篡改的签名 URL、过期的签名 URL、`/artifacts` 请求未登记的文件。
4. `tests/unit/test_isolation_imports.py`：按根目录 `AGENTS.md` 规则 2 列出的范围（`gateway`、`guards`、`ledger`、`dora_bridge`、`agent`、`agentarts`、`faults`、`pipelines/g0_*.py`、`experiments/{plan,orchestrator}.py`）用 AST 静态扫描，断言不出现对 `ddagent.eval`、`ddagent.data.gold` 的导入（包括 `from ... import`、相对导入与字符串形式的 `importlib.import_module`）。再加一个运行时测试：启动网关后检查 `sys.modules` 中没有这两个模块。
5. 修复测试发现的所有问题。若修复需要改规格（02/03），先写进 OPEN_QUESTIONS 并停下来，等人确认。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest            # 在 W 与 L 上各跑一次，报告中分别记录
D:\anaconda3\envs\codex\python.exe -m ruff check src tests
```

## 完成后
写 `docs/codex_reports/T11.md`：列出全部错误码的覆盖情况、发现并修复的缺陷，以及在 W 与 L 上的运行结果。
