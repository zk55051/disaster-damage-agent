现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T07 最小网关 + 部署模板（D2 联调用）

遵守 `AGENTS.md` 与 `src/ddagent/gateway/AGENTS.md`。D2 当天成员 C 要用它让 AgentArts 经公网 HTTPS 跑通 3 道开发题。所以本任务要按**最终架构的骨架**来写：T08–T10 只往里补检查，不重写。

## 先读
- `docs/01_architecture.md` §4、§5.1–§5.3、§8、§9
- `docs/03_gateway_spec.md` §1、§2、§3、§8、§10
- `docs/02_contracts.md` §4、§5.3、§5.5
- 已安装 mcp SDK 中 FastMCP 的 Streamable HTTP 实现与工具注册 API（读源码确认），以及 starlette 1.0.0 的路由与中间件 API

## 要做的事
1. `gateway/app.py`：`create_app(gateway_cfg, paths_cfg, contracts, bridge) -> Starlette`，路由见 03 §1。MCP 端点挂在 `/mcp`，使用 Streamable HTTP。`lifespan` 中依次：启动自检（`selfcheck.py`，01 §8）→ 启动 bridge → 加载缓存索引（T08 之前为空实现）。
2. `gateway/auth.py`：`/mcp` 校验 `Bearer $DDA_AGENT_TOKEN`；`/admin/*` 校验 `Bearer $DDA_ADMIN_TOKEN`，并且在 `admin_allow_remote=false` 时只接受 127.0.0.1/::1；比较用 `hmac.compare_digest`。认证失败返回 401，来源不允许返回 403。日志中不出现 token。
3. `gateway/sessions.py`：`SessionStore`：create / get / transition / persist；deadline 判定；每会话一把 `asyncio.Lock`；会话目录与 `session.json`（02 §4.1）；`index.jsonl` 追加（02 §6.5）。创建会话时读取公开清单（`public_tasks/<split>/<task_id>.json`），对每个输入句柄做 `raster.inspect`，写 `inputs.json`（InputRecord，`frame` 规则见 03 §5.8）。
4. `gateway/admin.py`：实现 `POST /admin/sessions`（含 03 §1.1 的 409 规则；预登记校验调用 T03 的 `prereg.verify`）、`GET /admin/sessions/{s}`、`POST /admin/sessions/{s}/close`（暂时只写 session.json 与 index.jsonl；ReplayRecord 留给 T10）。`fallback_submit` 与 `llm_usage` 先返回 501。
5. `gateway/mcp_server.py`：根据 contracts 与白名单注册工具：别名名称；参数 Schema = DORA 原参数 + 必填 `session`；描述 = DORA 原描述 + 03 §3.1 的附加行。网关工具先实现 `meta_inspect_scene` 与 `ledger_list_artifacts`。所有工具处理函数只做一件事：调用 `executor.handle_call(...)`，返回 Observation 的 JSON 文本。
6. `gateway/executor.py`：按 01 §5.2 搭建完整流水线的骨架，本任务实现第 1–6 步、第 10 步、第 11 步中的 Q1（只判 stub/error）、第 12 步的简化版、第 13 步：
   - 未知 session → E-05（message: `unknown session`）；过期 → E-11。
   - 第 7–9 步和完整的 Post-Guard 留出钩子（函数签名先定好，内部 no-op），T08/T09 填充。
   - 简化版提交：持锁期间把输出文件移出 `bridge_tmp` 到 `artifacts/<call_id>/`，登记句柄 `@s<step>.<key>`，然后释放锁。
   - 每次调用都写完整的 ToolCallRecord（02 §5.3；暂时不适用的字段填空列表或 null）。
7. `gateway/selfcheck.py`：01 §8 的三项检查，失败时抛出带明确原因的异常。
8. CLI `gateway serve --config configs/gateway.yaml`：uvicorn 单进程，host/port 取配置；`--bridge fake` 选项用 FakeBridge（仅用于联调演示与测试）。
9. 部署：核对 `deploy/ddagent-gateway.service`、`deploy/Caddyfile.example`、`deploy/env.example` 与 CLI 是否一致，必要时修正，并在报告中写明改了什么。

## 测试（新增）
- `tests/integration/conftest.py`：fixture 在随机端口起网关（FakeBridge + 迷你数据根 + 临时目录），测试结束时彻底关闭。
- `tests/integration/test_gateway_roundtrip.py`：用 mcp SDK 的 Streamable HTTP 客户端（带 Bearer）：
  - `list_tools` 得到别名列表加网关工具，每个工具都有必填 `session`；
  - admin 建会话 → `seg_building_damage(@in.pre_image.image_path, @in.post_image.image_path)` 返回 ok 与 `@s0.mask_path` → `ras_area(@s0.mask_path, 0.3, [3])` 返回数值；
  - 原始路径参数 → E-05；未知 session → E-05；过期会话 → E-11；
  - `calls.jsonl` 每行能被 ToolCallRecord 解析；`inputs.json` 正确。
- `tests/integration/test_auth.py`：缺 token → 401；token 错误 → 401；admin 非本机来源 → 403（通过构造 ASGI scope 中的 client 地址测试）。
- `tests/unit/test_selfcheck.py`：data_public 下有 tasks → 失败；配置路径落在 gold_root 内 → 失败。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m ddagent gateway serve --config configs/gateway.yaml --bridge fake   # W 上手工试
```
L 上由人按 06 §4 部署（systemd + Caddy），再在 AgentArts 中注册 MCP 并跑通 3 道开发题（H5）。

## 不要做
- 不实现 Pre-Guard、缓存、幂等、Answer-Guard 的逻辑（只留钩子）。
- 不改 Observation 格式（02 §5.5）。

## 完成后
写 `docs/codex_reports/T07.md`，附上 W 上手工联调的 curl 或 MCP 客户端输出示例。
