# 07 项目结构、命令清单与 Codex 任务计划

> 当前状态（2026-11-22）：下表保留原任务与排期，不代表真实里程碑已完成。T00–T18授权离线范围已独立验收，见 [验收汇总](codex_reports/T00_T18_acceptance.md)；后续依赖与N01执行计划见 [09](09_next_steps.md)。T16平台剩余实现和T18真实L演练仍待完成。

---

## 1. 项目结构（权威版本）

```text
disaster-damage-agent/
├── AGENTS.md                         # Codex 总规则（已提供）
├── README.md
├── pyproject.toml                    # 已提供；与 DORA 重叠的依赖版本完全一致
├── .gitignore  .gitattributes
├── .gitmodules                       # T00 创建：third_party/DORA 固定在 0463254facde…
├── third_party/DORA/                 # 子模块，只读（R-2）
├── patches/dora_batch1.patch         # T06 生成；是否应用由人决定（R-2/R-3）
├── configs/
│   ├── paths.example.yaml  gateway.example.yaml  llm.example.yaml  agentarts.example.yaml
│   ├── exp_plan_1126.example.yaml
│   ├── tool_contracts.overrides.yaml # 人工维护（已给初稿）
│   ├── dora_tools_schema.json        # T02 生成：108 个工具的静态签名
│   ├── tool_contracts.json           # T02 生成：白名单工具的完整契约
│   ├── tool_whitelist.json           # T03 生成，人工确认
│   ├── event_map.overrides.json      # 可选：不规则 sample_id 的事件映射
│   ├── event_split.json              # T03 生成
│   ├── preregistration.json          # D3（阶段 1）与 D5（阶段 2）生成
│   └── dora_models/ours.example.json # R-ref 模型配置示例（实际由 T15 生成）
├── docs/
│   ├── 00_final_integrated.md … 07_structure_and_tasks.md、08_runbook.md（T18 编写）
│   ├── schemas/                      # T01 导出的 JSON Schema
│   ├── agentarts_api_sample/         # 成员 C 放脱敏的真实请求/响应
│   ├── codex_reports/                # 每个 Codex 任务的完成报告
│   └── OPEN_QUESTIONS.md
├── prompts/
│   ├── codex/                        # 给 Codex 的任务提示词：00_how_to_use.md、T00…T18
│   └── runtime/                      # 运行时提示词（实验协议，阶段 2 冻结）
├── src/ddagent/
│   ├── __init__.py  __main__.py  cli.py  config.py  ids.py  hashing.py  timeutil.py  logging_setup.py  envsnap.py
│   ├── schemas/      common.py public_task.py session.py ledger.py calls.py submit.py replay.py errors.py
│   ├── contracts/    extract.py merge.py loader.py
│   ├── data/         dora_compat.py inventory.py events.py split.py public_manifest.py roots.py gold.py(仅评测端)
│   ├── prereg/       freeze.py verify.py
│   ├── raster/       inspect.py validate.py overlay.py
│   ├── dora_bridge/  base.py stdio_bridge.py fake_bridge.py normalize.py patch_status.py
│   ├── ledger/       handles.py store.py ledger.py
│   ├── guards/       events.py profiles.py scope.py pre.py post.py answer.py frames.py
│   ├── gateway/      app.py auth.py admin.py sessions.py mcp_server.py executor.py cache.py idempotency.py
│   │                 evidence.py monitor.py selfcheck.py templates/evidence.html.j2  AGENTS.md
│   ├── agent/        llm.py mcp_client.py dora_compat.py prompts.py loop.py scripted.py
│   ├── pipelines/    g0_fixed.py g0_templates.py rgold.py smoke.py
│   ├── agentarts/    client.py jsonpath.py batch.py
│   ├── eval/         dora_compat.py steps.py to_dora.py gold_filter.py official.py roles.py strict.py taxonomy.py stats.py
│   │                 parity.py report.py agentarts_trace.py
│   ├── faults/       scenarios.py run_faults.py
│   └── experiments/  plan.py orchestrator.py rref.py
├── deploy/           Caddyfile.example  ddagent-gateway.service  env.example
├── tests/
│   ├── AGENTS.md  conftest.py
│   ├── fixtures/     make_fixtures.py + 生成的小文件（任务 JSON、64×64 GeoTIFF/PNG、OSM GeoJSON）
│   ├── helpers/      fake_dora_server.py（用 mcp SDK 写的最小 stdio 服务，复刻 DORA 输出格式）
│   ├── unit/  integration/  dora/（需 DORA 安装）  realdata/（需真实数据或 GPU）  snapshots/（协议输出快照）
├── artifacts/        报告类小文件（md/json）提交；图片与大文件不提交
└── logs/             不提交
```

## 2. 命令清单（`python -m ddagent <group> <cmd>`）

| 命令 | 作用 | 实现任务 |
| :--- | :--- | :-: |
| `doctor [--json]` | 环境自检：Python、平台、关键包版本、DORA commit 与补丁状态、torch/CUDA/arch、NVML、各数据根、data_public 中无 tasks | T00 |
| `schemas export <dir>` | 导出 JSON Schema | T01 |
| `contracts export` | 静态提取 108 个工具签名；合并 overrides；生成契约 | T02 |
| `data inventory` / `data split` / `data public --split dev\|test` / `data build-public-root` | 盘点、切分、公开清单、构建无 tasks 的数据根 | T03 |
| `prereg freeze --stage 1\|2` / `prereg verify` | 预登记 | T03 |
| `eval np001` / `eval selftest` | N-P0-01 留档；官方评测自检 | T04 |
| `smoke perception --task-id <dev> --runs 5` | 感知 5 次压测与 day1 报告 | T06 |
| `dora patch-status` | 显示 batch 补丁是否已应用 | T06 |
| `gateway serve --config <yaml>` | 启动网关 | T07 |
| `gateway check-public --url <https>` | 公网检查（TLS、healthz、MCP list_tools） | T18 |
| `admin new-session …` / `admin close …` | 手工建会话与关会话（调试） | T12 |
| `prompt render --session <s>` | 打印该会话的完整 user 消息 | T12 |
| `run local --group G1\|G2\|G3 --split … --run-id … [--limit N] [--task-ids …]` | 本地 Runner | T12 |
| `run g0 …` | G0 固定工作流 | T13 |
| `run rgold --split … [--warm-cache] [--diagnose-placeholders]` | 金标准回放、缓存预热、占位符计数诊断 | T13 |
| `eval convert\|official\|strict --run-id …` | 转换与评测 | T14 |
| `run rref --split test` | 官方 runner 参考组；当前正式test受Q008 gate限制 | T15 |
| `exp run --plan <yaml> [--dry-run] [--resume]` / `exp report --exp exp1126` | 实验编排与报表 | T15 |
| `agentarts probe-message --task-id …` / `run agentarts --plan …` | 已注册占位入口；缺真实API样例，当前未实现，不用于采样 | T16 |
| `faults run --scenario F04 --groups G1,G2,G3 --mode scripted\|prefilled` | 故障注入 | T17 |
| `runs pack --run-id <id> --out <tar.gz>` | 打包会话记录与证据，用于留档 | T18 |

## 3. Codex 任务总表

| 任务 | 内容 | 依赖 | Codex 机器 | 日期 | 对应旧任务卡 | 负责人 |
| :-: | :--- | :--- | :-: | :-: | :-: | :-: |
| T00 | 仓库初始化、配置加载、CLI 骨架、doctor | — | W | D1 上午 | — | B |
| T01 | 数据契约、ID、句柄语法、Schema 导出 | T00 | W | D1 | — | B |
| T02 | DORA 工具契约（AST 静态提取 + overrides 合并） | T01 | W | D1 | 卡 1 | A |
| T03 | 数据盘点、事件切分、公开清单、数据根、预登记 | T01、T02 | W（真实数据：W/L） | D1 | 卡 1 | A |
| T04 | 官方评测包装、金标准过滤、N-P0-01 留档 | T01 | W | D1 | 卡 3 | B |
| T05 | 栅格工具、假 Bridge、测试数据 | T01 | W | D1–D2 | — | A |
| T06 | DORA stdio Bridge、资源监控、感知冒烟、batch 补丁 | T02、T05 | W → L | D2 | 卡 2 | A |
| T07 | 最小网关 + 部署模板（D2 联调用） | T05、T06 | W → L | D2 | 卡 4 | C |
| T08 | 账本、Post-Guard、原子提交、幂等、缓存 | T07 | W | D3 | 卡 4 | C |
| T09 | Pre-Guard P1–P8、profiles、shadow | T08 | W | D3–D4 | 卡 4 | C |
| T10 | Answer-Guard、提交通道、证据包、demo task_open | T09 | W | D4 | 卡 4 | C |
| T11 | 隔离、异常矩阵、安全测试 | T10 | W + L | D4 | 卡 4 | C |
| T12 | 本地 Agent Runner、提示词渲染、admin CLI | T07（接口）、T10 | W | D4 | 卡 5 | B |
| T13 | G0 固定工作流、R-gold 回放、缓存预热 | T12、T04 | W → L | D5 | 卡 2/5 | A |
| T14 | 轨迹转换、严格指标、R-ref 适配 | T04、T08 | W | D4–D5 | 卡 3 | B |
| T15 | 实验编排、R-ref 运行、统计、报表 | T12–T14 | W → L | D5 | 卡 5 | B |
| T16 | AgentArts 批量客户端与平台对照 | T12、API 样例 | W → L | D5–D6 | 卡 5 | C |
| T17 | 故障注入 | T11、T12 | W → L | D5 | 卡 5 | A |
| T18 | 部署加固与端到端演练 | T11、T16 | L | D5–D6 | 卡 4 | C |

关键路径：T00 → T01 → T05 → T06 → T07（D2 必须打通 AgentArts）→ T08 → T09 → T10 → T12 → T15 → D6 正式运行。
可并行（不同文件、不同 git 分支）：D1 的 T02/T04/T05；D4–D5 的 T13/T14/T17。

## 4. 人工步骤（不交给 Codex）

| 编号 | 时间 | 事项 | 负责人 |
| :-: | :-: | :--- | :-: |
| H1 | D1 | HF 授权与下载（06 §3）；Pi2 开机；域名/区域/证书方案；AgentArts 租户登录 | A、C |
| H2 | D1 | 赛题 2 规则取证；HF `LICENSE.md` 核对；确定主 LLM（须为 OpenAI 兼容端点并支持 function calling，且 AgentArts 能用同一模型） | 队长、B |
| H3 | D2 | W 上 2 小时原版感知试跑（R-3），必要时决定是否应用 batch 补丁 | A |
| H4 | D2 | L 上感知 5 次压测；阶段 1 门槛决策会 | 全员 |
| H5 | D2 | AgentArts 注册 MCP、跑通 3 道开发题；记录超时与 Trace | C |
| H6 | D3 | 确认白名单；预登记阶段 1 并提交 | 队长、B |
| H7 | D4 | AgentArts batch 应用配置；采集 API 样例 | C |
| H8 | D5 | 预登记阶段 2 并提交；`exp run --dry-run` 核对 | B |
| H9 | D6 | 在 L 上执行正式运行；看守 infra 故障 | B |
| H10 | D7 | AA-G3 全量运行；故障集；报表；决策会签字 | 全员 |

## 5. 每个任务的人工审查清单
1. `python -m pytest` 全绿；`python -m ruff check src tests` 无错误；报告里写明在 W 还是 L 上跑过。
2. 没有改动 `third_party/DORA/`（`git status third_party` 干净）。
3. 网关相关包没有导入 `ddagent.eval` / `ddagent.data.gold`（T11 的测试会检查）。
4. 没有出现具体题号、事件名、答案或金标准轨迹（`tests/fixtures` 中的合成数据除外）。
5. 没有放宽断言或跳过测试；`docs/codex_reports/Txx.md` 已写，偏差与未决问题已同步到 `docs/OPEN_QUESTIONS.md`。
6. 涉及实验协议的文件（`prompts/runtime/`、`configs/tool_contracts*`、gateway 的 profiles/budgets）若有改动，确认是任务要求，且在预登记阶段 2 之前。
