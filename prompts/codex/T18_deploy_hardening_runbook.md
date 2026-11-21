现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T18 部署加固、运行手册、端到端演练（在 L 上执行）

遵守 `AGENTS.md`。目标是正式运行（D6）前，L 上的网关稳定、可观测、可恢复，演示路径可以走通。

## 先读
- `docs/06_environment_deploy.md`
- `docs/01_architecture.md` §4、§9、§10、§11
- `deploy/` 下的全部模板

## 要做的事
1. CLI `gateway check-public --url https://<域名>`：检查 TLS（用系统默认 CA 校验，失败时打印证书链信息）、`/healthz`、带 token 的 MCP `initialize` 与 `list_tools`（工具名与白名单一致）、admin 端点从公网访问应被拒（403）。结果写入 `artifacts/check_public.json`。
2. 日志：网关日志按天轮转（`logging.handlers.TimedRotatingFileHandler`，保留 14 天），并设置 uvicorn access log 格式（不记录 Authorization 头）。
3. `/healthz` 补充：bridge 各服务是否存活、缓存条目数、当前 open 会话数、磁盘剩余空间（`runs_root`、`cache_root` 所在盘，低于 20 GB 时 `ok=false`）。
4. 启动预热（可选，配置 `bridge.warmup: true`）：启动后用 `tests/fixtures` 的合成影像调用一次感知工具以加载模型（结果不入缓存、不写会话），把冷启动时间记录到日志。
5. 备份：CLI `runs pack --run-id <id> --out <tar.gz>`，打包会话记录与证据（不含大栅格，可选包含），用于上传 OBS 留档。
6. 编写 `docs/08_runbook.md`：D2–D7 每天在 W 与 L 上要执行的确切命令（按 05 与 07 的顺序），每步写明预期输出与出错时的处理；包含 AgentArts 演示的人工检查清单（打开 demo 应用 → 输入 dev 题号 → 得到结论与证据页链接 → 证据页展示叠加图、口径与署名）。
7. 在 L 上实际演练一次端到端（由人在旁确认）：
   `exp run --plan <只含 2 道 dev 题、每组 1 次的计划>` → `exp report` → 打开报告检查各章节。把演练记录写进报告。

## 测试（新增）
- `tests/unit/test_check_public.py`：用本地 HTTP 服务与模拟的 MCP 响应测试判定逻辑（TLS 部分做成可注入的函数，用桩替代）。
- `tests/unit/test_runs_pack.py`。

## 验收命令（L）
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m ddagent gateway check-public --url https://<域名>
```

## 完成后
写 `docs/codex_reports/T18.md`，附 `check_public.json` 的摘要与演练记录。
