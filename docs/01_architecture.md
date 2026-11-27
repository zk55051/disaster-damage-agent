# 01 详细框架（实现级）

> 本文在 `00_final_integrated.md`（下称"00"）的基础上给出可直接编码的实现框架。
> **优先级**：红线、定位、实验设计以 00 为准；实现细节以 01–05 为准。两者冲突时，01–05 优先，并在 §12 列明。
> 字段级定义见 `02_contracts.md`，网关行为见 `03_gateway_spec.md`，评测见 `04_eval_spec.md`，实验见 `05_experiments.md`，环境见 `06_environment_deploy.md`，任务拆分见 `07_structure_and_tasks.md`。

2026-11-24 用户要求云端独立成品，实施接续见 [25](25_cloud_product_delivery.md)。新增产品验收要求推理、网关、账本和产物读取在云端完成，研发电脑服务退出后仍可执行新任务。AgentArts 托管与 CPU 推理的可行性须按实际资源验证，研究实验环境和同工具面/同预算要求继续按本规格执行。

---

## 1. 目标与边界

做一套**确定性的执行与审计层**：把 DORA 的建筑损毁工具包成一个带"类型化证据账本 + 三道检查"的 MCP 网关，供两类调用方使用——

- **本地 Runner**：OpenAI 兼容的工具调用循环，跑 G0–G3 主实验；
- **华为云 AgentArts**：演示，以及 G3 全量平台对照。

两类调用方走**同一个网关、同一套工具面、同一份提示词文本**，差异只在编排者。评测端与网关物理隔离，只有评测端能读到金标准。

不做：修改 DORA 代码；改进分割模型；通用规划器或反思脚手架；实时卫星接入。

---

## 2. 运行环境与职责

| 环境 | 硬件/系统 | 用途 | Codex 在此做什么 |
| :--- | :--- | :--- | :--- |
| **W：本地 Windows** | RTX 4060 Laptop 8 GB、16 GB RAM、Windows、PowerShell；Codex CLI + 桌面端 | 开发与单测；DORA 安装自检；R-3 规定的 2 小时本地感知试跑；本地起网关（127.0.0.1）联调；开发集小规模试跑；若 8 GB 通过则预计算感知缓存 | 写代码、跑单测、跑 `dora` 标记测试、按提示执行本地冒烟命令 |
| **L：华为云 Linux GPU** | Pi2（T4 16 GB）、Ubuntu、bash；Codex CLI | 网关正式部署（HTTPS，对接 AgentArts）；实时推理；R-gold 回放与缓存预热；G0–G3 主实验；R-ref；AgentArts 批量客户端；评测与报表 | 部署、跑 GPU/真实数据测试、跑实验编排命令、修环境问题 |
| **A：AgentArts 租户** | 华为云控制台 | 演示（demo 应用）；G3 全量平台对照（batch 应用） | 不涉及（由成员 C 在控制台配置，见 06 §6） |

规则：
1. 所有单元/集成测试必须在 W 与 L 上都能通过（默认跳过 `dora`/`gpu`/`realdata`/`network` 标记）。
2. 需要 GPU 或真实数据的步骤写成 `python -m ddagent ...` 命令，在对应机器上执行，结果写入 `artifacts/` 或 `runs_root`。
3. 正式实验（留出集）只在 L 上跑，避免两台机器的环境差异进入结果。W 只跑开发集。

---

## 3. 组件总览

```text
                 ┌──────────────────────── 调用方 ────────────────────────┐
                 │ 本地 Runner（G0 固定工作流 / G1–G3 Agent 循环）         │
                 │ AgentArts batch 应用（G3 平台对照） / demo 应用（演示）  │
                 └──────────────┬─────────────────────────────────────────┘
                                │ MCP Streamable HTTP（Bearer AGENT_TOKEN）
         Admin API（Bearer ADMIN_TOKEN，默认仅本机）│
┌───────────────────────────────▼────────────────────────────────────────┐
│ ddagent 网关进程（Starlette + MCP SDK，uvicorn 单进程）                  │
│  auth ─ sessions ─ mcp_server（工具面）─ executor（调用流水线）          │
│        ├ guards.pre（P1–P8）  ├ guards.post（Q1–Q5）  ├ guards.answer（A1–A3）│
│        ├ ledger（句柄、产物、原子提交） ├ cache（感知缓存） ├ idempotency  │
│        ├ evidence（证据包、查看页、签名 URL） └ monitor（NVML、进程树内存）│
│  dora_bridge（持久 stdio 会话；全局锁；.session 切换）                    │
└───────────────┬───────────────────────────────────────────────────────┘
                │ stdio（python -m dora.tools.<server> --temp_dir <bridge_tmp>）
┌───────────────▼───────────────┐      ┌─────────────────────────────────┐
│ DORA 原生工具服务（不改代码）  │      │ 评测端进程（与网关隔离）          │
│ perception(GPU) analysis       │      │ R-gold 回放（进程内 executor）    │
│ calculate  [poi]               │      │ 官方 evaluate.py 包装、严格指标、 │
│ DORA_DATA = data_public        │      │ 统计与报表；只有这里读 gold       │
└────────────────────────────────┘      └─────────────────────────────────┘
```

| 模块（`src/ddagent/`） | 职责 | 依赖 |
| :--- | :--- | :--- |
| `config.py` | 读取 YAML 配置，展开 `${ENV}`，校验为 pydantic 模型 | — |
| `ids.py` | run/task/attempt/session/handle 的生成、解析与校验 | — |
| `schemas/` | 全部数据契约（02） | pydantic |
| `data/` | 盘点、事件推导、事件级切分、公开清单、数据根构建；`gold.py` 只供评测端使用 | rasterio |
| `contracts/` | 从 DORA 源码静态提取工具签名；与人工 overrides 合并为 `tool_contracts.json` | ast |
| `raster/` | 影像头读取、掩膜校验、叠加图 | rasterio、numpy、PIL |
| `dora_bridge/` | DORA stdio 服务管理（持久/逐调用两种模式）、全局锁、`.session` 切换；`fake_bridge.py` 复刻 DORA 输出格式供测试；`normalize.py` 为带出处的参数规范化复制 | mcp |
| `ledger/` | 会话目录、句柄注册、原子提交、sha256 | — |
| `guards/` | Pre（P1–P8）、Post（Q1–Q5）、Answer（A1–A3）、profiles、guard_event | contracts、ledger |
| `gateway/` | ASGI 应用、认证、会话、MCP 工具面、executor、缓存、幂等、证据包、监控 | starlette、mcp |
| `agent/` | OpenAI 兼容 LLM 客户端、网关 MCP 客户端、提示词渲染、工具调用循环 | openai、mcp |
| `pipelines/` | G0 固定工作流；R-gold 金标准回放（评测端）；感知冒烟 `smoke.py`（人工诊断，只用 dev） | agent、gateway（进程内） |
| `agentarts/` | 模板化 HTTP/SSE 客户端；G3 批量运行 | httpx、jinja2 |
| `eval/` | 金标准过滤、轨迹转换、官方评测包装、路径角色、严格指标、误差归因、统计、平台对照、报表 | guards（纯函数） |
| `faults/` | 故障注入（脚本化、预填、文件系统、bridge 模拟） | agent、gateway |
| `prereg/` | 预登记两阶段冻结与校验（05 §6） | hashing |
| `envsnap.py` | 环境快照 EnvSnapshot（02 §6.4） | — |
| `experiments/` | 实验计划展开与编排、R-ref 包装（编排器不导入 eval） | agent、pipelines |
| `cli.py` | `python -m ddagent <group> <cmd>` 统一入口（argparse） | — |

---

## 4. 进程与部署拓扑

**L（云端）**
```text
Internet ──443──> Caddy（域名 + 自动证书；反代读超时 300 s）──> 127.0.0.1:8080 uvicorn（ddagent 网关）
                                                                  └─ 子进程：DORA perception / analysis / calculate [/ poi]
本机进程：ddagent exp run（Runner）、ddagent run agentarts（批量客户端）、ddagent run rgold / eval（评测端）
```
- 安全组只开放 443（Caddy 申请证书时临时开放 80）；网关只监听 127.0.0.1。
- Admin API 默认只接受来自 127.0.0.1 的请求，所以 Runner 与批量客户端都在 L 本机运行。

**W（本地）**：网关监听 127.0.0.1:8080，无 Caddy。Runner、R-gold 在同机运行，只跑开发集。

---

## 5. 关键流程

### 5.1 会话生命周期
```text
created ──(admin 或 demo task_open)──> open ──task_submit_answer 被接受──> submitted ──close──> closed
   open ──超过 deadline_at──> expired（其后调用一律 E-11）
   open/submitted ──基础设施故障──> infra_aborted（按 §11 处理）
   open ──admin close(reason)──> aborted
```
- 一次会话 = 一个 `(run_id, task_id, attempt_id)`。`attempt_id` 从 `a1` 起，只有基础设施故障重跑时才递增。
- `deadline_at = created_at + 720 s`（`budgets.session_deadline_s`）。
- 会话 token（`s-` + 16 位十六进制随机数）是工具调用的 `session` 参数，也是证据页的标识。

### 5.2 一次工具调用的执行流水线（`gateway/executor.py`）
| 步 | 动作 | 失败码 |
| :-: | :--- | :--- |
| 1 | 用 `session` 查会话：不存在 → E-05；状态不是 open（已提交、已关闭）或已过 deadline → E-11 | E-05/E-11 |
| 2 | 分配 `step_idx`（会话内自增，被拒调用也计数），`call_id = c-<step_idx:04d>` | — |
| 3 | 别名 → DORA 点号名（按 contracts）；不在白名单则拒绝 | E-01 |
| 4 | 参数规范化（复制自 DORA 的 `normalize_tool_arguments`），去掉 `session` | — |
| 5 | **P1** Schema：必填项齐全、类型正确、无多余参数 | E-01 |
| 6 | **S0** 句柄解析：路径类参数必须是本会话存在的句柄；形如路径的原始字符串一律拒绝 | E-05 |
| 7 | **Pre-Guard P2–P8**：按 profile 执行（enforce 时拒绝或改写，shadow 时只记录） | E-02/03/04/05/13/15 |
| 8 | **幂等**：`idempotency_key` 命中则返回原调用的观测，本次记为 replayed | （E-09 信息） |
| 9 | **缓存**：仅 cacheable 工具；`cache_key` 命中则把缓存产物物化到本会话，跳过第 10 步 | — |
| 10 | **执行**：拿全局锁 → 写 `bridge_tmp/.session` → 调用 DORA → 采样资源；单步 240 s 超时 | E-10/E-11 |
| 11 | **Post-Guard Q1–Q4**（各 profile 都 enforce）：结果信封、产物文件、有效空、非致命告警 | E-06/14/16 |
| 12 | **Q5 提交**：输出文件原子移动到 `artifacts/<call_id>/`，计算 sha256，登记句柄 `@s<step_idx>.<key>`；可缓存则写入缓存；然后释放全局锁 | E-16 |
| 13 | 构造 Observation（路径替换为句柄；enforce profile 附 notes），追加 ToolCallRecord，返回 JSON 文本 | — |

网关自有工具（`meta_inspect_scene`、`ledger_list_artifacts`、`task_submit_answer`、`task_open`）不经过第 7–12 步，但同样分配 `step_idx` 并记录。

### 5.3 本地 Runner 跑一题（G1–G3）
1. Runner 调 `POST /admin/sessions {run_id, task_id, group}`，拿到 `session` 与公开上下文。
2. 用 `prompts/runtime/agent_user_template.md` 渲染单条 user 消息（DORA 风格 + 句柄 + 规则块 + session）。
3. 循环：调 LLM（带工具定义）→ 若有 tool_calls，按顺序逐个经 MCP 调网关 → 把观测作为 tool 消息追加 → 继续。最多 25 轮 LLM 调用；超过会话 deadline 即停止。
4. Agent 调 `task_submit_answer` 提交。G3 可能被拒（反馈缺失证据或链路问题），最多补算 2 次。
5. 如果 Agent 结束时没有被接受的提交：N06已批准的新版优先使用本会话最后持久Agent提交的完整answer/evidence，经私有服务端验证来源，标fallback_from_last_submit与accepted_unverified；无此来源时从助手content的`<Answer>…</Answer>`按既有规则解析JSON。两种均记submitted_by=fallback；不从reasoning或多个回执拼答案，不自动续写，固定工作流不因此新增兜底。细节见03 §1.1。
6. Runner 回填 LLM 用量（admin `llm_usage`）后调 `close`。网关写 `replay_record.json`；Runner 写 `runner/transcript.jsonl`、`runner/messages.json`、`runner/usage.json`。

G0 固定工作流：第 2–4 步替换为"一次 LLM 槽位抽取 + 确定性模板调用"（05 §4），其余相同。

### 5.4 AgentArts 批量跑一题（G3 平台对照）
1. 批量客户端（运行在 L）调 admin 创建会话（`group=G3`，`run_id=<exp>-AA-G3-rep<n>`）。
2. 渲染**与本地完全相同**的 user 消息文本，按 `configs/agentarts.yaml` 模板调用 AgentArts 已发布的 API（每题新开会话）。
3. AgentArts 中的 Agent 经公网 HTTPS 调用同一网关（带 `session` 参数），并调 `task_submit_answer`。
4. API 返回后：若网关尚无提交，客户端从返回文本解析 `<Answer>` 走 fallback；记录 AgentArts 返回文本与 trace id；close。
5. 评测只读网关记录（AgentArts Trace 仅作一致性对照）。

### 5.5 演示（AgentArts demo 应用）
用户在网页对话中给出演示任务编号 → Agent 调 `task_open(task_id)`（仅 `demo.task_ids` 白名单，组为 DEMO，等同 G3 的检查）→ 正常调用工具 → `task_submit_answer` 返回 `evidence_url` → Agent 用中文回复结论、计数口径说明和证据页链接。证据页展示叠加图、调用链、回执、guard 事件与许可署名。

### 5.6 R-gold 回放与缓存预热（评测端，进程内）
`ddagent run rgold --split dev|test [--warm-cache]`：读取金标准轨迹（展开 `tool.loop` 包装），把原始路径映射为句柄，把轨迹内引用映射为本次回放的产物，经**进程内 executor**（profile=replay：P2–P8 shadow，允许内部原始路径）调用同一 bridge。答案由"值溯源映射"生成（04 §6）。感知结果写入共享缓存；缓存只含感知产物，不含答案。

### 5.7 R-ref（官方 runner 参考）
`ddagent run rref --split test`：由 `configs/llm.yaml` 生成 DORA 格式的模型配置（`question_timeout_s=720`，`recursion_limit=50`，同温度、同 max_tokens），设置 `DORA_DATA=data_full` 以及把 `DORA_SUMMARIZE_MODEL` 指向同一主 LLM，调用 `third_party/DORA/scripts/run_benchmark.py --mode ap --question-ids … --workers 1`。注意：官方 runner 每次工具调用都会重新启动服务进程，耗时不可与 G 组比较。

### 5.8 评测流水线（评测端）
```text
网关记录（runs/<run_id>/…） ──to_dora──> eval/<run_id>/dora_raw|dora_resolved/<task>/benchmark.jsonl
                              └─────────> 内部 Step 表示 ──strict──> 严格指标
金标准（冻结清单整样本过滤） ──official──> 逐题官方分（只取清单内题）
R-gold / R-ref 结果 ──归因、对照──> stats（pass^3、McNemar、事件聚类 Bootstrap）──> report（benchmark_1126.md/json）
```

---

## 6. Profile 矩阵

E = enforce（拒绝或改写），S = shadow（只记录、不影响观测），— = 不执行。

| 检查 | G0 | G1 | G2 | G3 | DEMO | RGOLD（replay） |
| :--- | :-: | :-: | :-: | :-: | :-: | :-: |
| P1 Schema、S0 句柄与作用域 | E | E | E | E | E | E（允许内部原始路径） |
| P2 模态与尺寸 | S | S | E | E | E | S |
| P3 时相角色 | S | S | E | E | E | S |
| P4 上游接线与产物类型 | S | S | E | E | E | S |
| P5 类别 | S | S | E | E | E | S |
| P6 GSD 绑定 | S | S | E | E | E | S |
| P7 坐标框架 | S | S | E | E | E | S |
| P8 数值前提 | S | S | E | E | E | S |
| Q1–Q5 产物真实性与提交 | E | E | E | E | E | E |
| A1–A3 答案证据闸门 | S | S | S | E | E | — |

profile 名称与组的对应写在 `configs/gateway.yaml` 的 `group_profiles` 中：G0/G1 → `base`，G2 → `bind`，G3/DEMO → `full`，RGOLD → `replay`。

**上线门槛**：任何 enforce 规则在开发集 R-gold 回放（shadow 模式）上必须 **0 违规**，否则视为误拦，必须先修规则。只用开发集验证，不用测试集（R-8）。

---

## 7. 预算与超时（默认协议及明确版本例外）

| 项 | 值 | 说明 |
| :--- | :--- | :--- |
| LLM 轮数上限 | 25 | 约等于 DORA `recursion_limit=50`（LangGraph 每轮 = agent 节点 + tools 节点） |
| temperature / max_tokens | 0.1 / 4096 | 原默认协议，与原DORA对照配置一致；N06独立v2例外见下，组间仍一致 |
| LLM 单次请求超时 | 120 s | `request_timeout_s` |
| LLM API 重试 | 最多 3 次（2/4/8 s 退避；429 遵守 Retry-After，最多 30 s） | 不计入 Agent 轮数，耗时计入 deadline |
| 会话截止 | 720 s | 从创建会话起算，含 LLM 时间 |
| 单步工具超时 | 240 s | bridge 调用；超时则重启对应服务 |
| 答案补算上限（G3/DEMO） | 2 次 | Answer-Guard 拒绝次数 |
| Caddy 读超时 | 300 s | > 单步 240 s |
| AgentArts MCP 节点超时 / HTTP 客户端超时 | 900 s / 900 s | 引用值，Day 2 实测 |
| R-ref | `question_timeout_s=720`，`recursion_limit=50` | 写入生成的模型配置 |
| 验收：单次感知推理 | 目标 ≤90 s，熔断 240 s | 00 §10 |
| 验收：演示题热运行端到端 | ≤3 min | 00 §10 |

N06用户已批准独立dev v2将G1/G3共同max_tokens设为65536，思考保持high，配置单独保存并绑定SHA；原4096配置及N05结果保留。该项属于显式版本化的输出预算修订，不再把v2称为与旧DORA的4096预算相同。25轮、720秒、120秒请求超时、API重试及工具预算不变，暂不自动续写；详情见[已批准方案](30_n06_output_fallback_proposal.md)和[N06报告](codex_reports/N06.md)。

---

## 8. 数据根与物理隔离

| 根（`configs/paths.yaml`） | 内容 | 谁可读 |
| :--- | :--- | :--- |
| `data_full` | 完整 DORA 数据（`tasks/`、`images/`、`checkpoints/`、`manifest.json`） | 数据盘点、R-ref、评测端 |
| `data_public` | `images/` 与 `checkpoints/` 的**硬链接**副本，**没有 `tasks/`** | 网关与 DORA 工具服务（`DORA_DATA`） |
| `gold_root` | 按冻结清单整样本过滤后的金标准任务文件 | 仅评测端 |
| `public_tasks/dev`、`public_tasks/test` | 公开题目清单（无答案、无金标准轨迹）；`test/` 只在预登记冻结时生成 | 网关、Runner |
| `runs_root` | 会话记录与产物 | 网关写；评测端读 |
| `cache_root` | 感知缓存（只含感知产物与回执） | 网关与 R-gold 读写 |
| `bridge_tmp` | DORA 工具服务的 `--temp_dir` | 仅 bridge |
| `eval_root` | 评测中间结果 | 评测端 |

**网关启动自检**（失败即退出）：
1. `data_public` 下不存在 `tasks/`。
2. 网关配置中的任何路径，解析后都不等于、也不在 `data_full` 或 `gold_root` 之内。
3. 当前进程中未导入 `ddagent.eval`、`ddagent.data.gold`。

另有单测静态检查：网关相关包的 import 图中不得出现这两个模块。

---

## 9. 安全
- Token：`DDA_AGENT_TOKEN`（工具面）、`DDA_ADMIN_TOKEN`（admin）、`DDA_SIGNING_SECRET`（签名 URL），各 ≥32 字节随机，用 `hmac.compare_digest` 比较。
- Admin 默认只允许 127.0.0.1 访问（`admin_allow_remote: false`）。
- Agent 永远拿不到真实路径：参数只收句柄，观测里的路径一律替换为句柄。
- `/artifacts` 只提供本会话已登记的产物，URL 使用 HMAC 签名并带过期时间（默认 24 h）。
- 单次调用参数大小上限 1 MB；拒绝 `..`、绝对路径与 URL 形式的参数值。
- 日志不写 token 与 API key；记录 LLM 配置时只记 base_url 的主机名。

---

## 10. 可观测性与记录

每个会话一个目录：`runs_root/<run_id>/<task_id>/<attempt_id>/`
```text
session.json          会话元数据与状态迁移
inputs.json           InputRecord 列表（scene receipt）
calls.jsonl           ToolCallRecord（每次调用一行，含 guard_events、shadow_events、observation）
submits.jsonl         SubmitRecord（每次提交一行）
artifacts/<call_id>/  已提交产物
evidence/             bundle.json、index.html、overlay_*.png
replay_record.json    关闭时写入
runner/               transcript.jsonl、messages.json、usage.json（Runner 写）；agentarts_response.json（批量客户端写）
```
另有：`runs_root/<run_id>/index.jsonl`（每个会话关闭时追加一行摘要）；网关进程日志 `logs/gateway-<date>.log`；资源采样摘要写在 ToolCallRecord.metrics 中（峰值显存、峰值内存、锁等待时间）。

---

## 11. 失败处理与重跑策略（须写入预登记）
- **Agent、工具、LLM 内容导致的失败**：照实记录，不重跑。
- **基础设施故障**：网关或主机崩溃；LLM API 在重试后仍 5xx 或连接失败；磁盘满。会话标为 `infra_aborted`，允许以 `a2` 重跑**一次**。两次都保留记录，报告按组列出 infra_aborted 次数；`a2` 再失败即按失败计。
- 运行顺序：每次重复按种子打乱题目顺序，每题内各组随机交错，以抵消 API 随时间的漂移（05 §3）。
- `--resume` 只跳过已 `closed` 的会话；中途中断的会话标为 `infra_aborted`。

---

## 12. 相对 00 的增补与细化

| # | 内容 | 理由 |
| :-: | :--- | :--- |
| 1 | 网关用 **Starlette**（DORA 已锁 `starlette==1.0.0`）而非 FastAPI | 避免与 DORA 锁定依赖冲突 |
| 2 | 句柄语法固定为 `@in.<keypath>` 与 `@s<step>.<key>`；Agent 不得传原始路径 | 接线可验证；安全 |
| 3 | 所有面向 Agent 的工具都必须带 `session` 参数（本地与 AgentArts 一致） | 两个平台协议完全相同 |
| 4 | 答案通道统一为 `task_submit_answer(answer, evidence)`；没提交时走 fallback 并计数 | 让 Answer-Guard 不依赖平台能力 |
| 5 | 未启用的检查以 shadow 模式运行并记录 | 做归因："G1 中有多少违规 G2 本可拦下" |
| 6 | 新增 P8 数值前提（分母为 0、距离 ≤0），以及 E-15（P8）、E-16（产物无效）、E-17（必要步骤链缺失） | 00 的故障注入集包含这些场景，但原表缺编号 |
| 7 | `idempotency_key = sha256(session, tool, 规范化 resolved_args)`，不含 step_idx | 平台自动重试时 step_idx 会变，含它就永远命中不了 |
| 8 | bridge 默认**持久** stdio 会话（官方 runner 每次调用都重启进程），输出文件提交时**移出** `bridge_tmp` | 速度更快；残留的旧文件无法冒充新结果 |
| 9 | G0–G3 全部经网关 MCP 端点；R-gold 用进程内 executor（评测端） | 记录同构；金标准隔离 |
| 10 | LLM 轮数上限 25（≈ recursion_limit 50） | 与 R-ref 预算等价 |
| 11 | 官方评测：整样本过滤，只读取清单内题的逐题分，不使用维度宏平均 | 避免序号漂移与分母稀释 |
| 12 | 严格指标按工具名 LCS 对齐，而非按相同序号 | 被拒调用不会让后续步骤全部错位 |
| 13 | 网关自有工具不进入 DORA 格式轨迹 | 不污染 T-Any/T-Ord/Eff |
| 14 | AgentArts 拆成 batch 与 demo 两个应用；批量客户端由配置模板驱动 | API 细节未核实，必须以真实样例为准 |
| 15 | 本地 Runner + AgentArts 两边都全量跑：本地为主数据（G0–G3 × 3），AgentArts 跑 G3 全量 1 遍 | 用户决定 |
| 16 | N02 用户批准：新项目 task_id 为 `tN__<原DORA question_id>`；官方导出/评分使用来源作用域与原 ID，旧无前缀 ID 仅在唯一时兼容读取 | 真实固定 v1.1 跨维度有同名题，不能使用原 ID 作全局键；不改 DORA 原始数据、旧登记或结果 |
| 17 | N02 用户选择保留全部 239 候选题和 95% 工具覆盖目标，规划扩展工具面；一种最小 49 工具方案覆盖 228/239，全部需求为 62 个，按 [15](15_tool_expansion_plan.md) 的 E0–E6 逐项实施 | 原 11 个 DORA 名额无法覆盖真实候选总体；当前生产仍为原 8 工具，新版数量、语义契约、各组公平性和平台配额尚待实施/核验，不能只删除数量门槛 |
| 18 | N02 E0/E1a：opt-in v2 的数量必须显式且参与哈希，独立导出并绑定实际冻结文件；首批 7 个 CPU 标量工具通过同一调用/审计链。positive_number 用于容量 P8，非有限结果在 Q1 失败 | 默认 v1 字节和 8 工具面保留，详见 [16](16_cpu_v2_contracts.md)；新标量 A2 来源链、余下工具和平台配额仍待完成，不将调用层验收称为业务链完成 |
| 19 | N02 E1b：独立 scalar_v2 启用显式参数来源、公开常量角色和递归 A2；派生字段、面积/体积声明、幂等来源与离线指标一致 | 默认 v1 和原 cpu_v2 字节保留，详见 [17](17_scalar_provenance.md)；真实公开常量和 dev、余下工具及平台链继续按依赖推进 |
| 20 | N02 E1c：独立 chart_v2 为 16 工具，增加有界字典字段/模板、精确回显和原版 chart_data 调用；图表数字不能单独满足 A2 | 旧契约、13 个 Schema 与 DORA 保持；详见 [18](18_chart_and_public_preparation.md)。本机公网仅完成方案准备，平台草稿只读核对，安全审计未通过，不将其标成上线 |
| 21 | N02 E1d：独立 spatial_stats_v2 为 18 工具，加入像元计数和派生矢量最大面积；显式绑定像素 GSD、派生回执类型，保持 G3 损毁来源检查 | 旧契约/Schema 保持，详见 [19](19_spatial_statistics.md)；名称齐备覆盖 57/239，原始矢量直连及其余九个 analysis 工具待继续；邮箱 DNS 和公网入口未变更 |
| 22 | N02 接续：独立 coordinate_v2 为 20 工具，加入栅格点采样和像素转世界坐标；绑定真实栅格索引与 CRS，Q1 复核实际文件及值，坐标辅助值不作为损毁统计终端证据 | 五份旧契约和 13 Schema 保持；名称齐备覆盖仍为 57/239，余七个 analysis 工具待续，见 [21](21_coordinate_tools.md)。Windows 回环及有限临时 HTTPS 合成链已实测并关闭，见 [22](22_windows_public_entry.md)；AgentArts草稿项目合成链及正式网页云内统计已通过，当前为用户批准的无MCP隔离版，真实影像/正式IAM API未验收，见[最新平台报告](codex_reports/N02_agentarts_published_validation.md) |
