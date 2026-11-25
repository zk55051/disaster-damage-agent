现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- 项目命令用 `D:\anaconda3\envs\ict\python.exe`；辅助工具（ruff 等）用 `D:\anaconda3\envs\codex\python.exe`。不建 `.venv`，不用 PATH 上的 `python`。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。
- 工作区当前有 N03 未提交的改动。先按仓库惯例把 N03 的改动单独提交（不含凭据），再开始 N04，不要把两轮改动混在一个提交里。

---

# N04 MCP 传输修复：关闭独立 GET 流 + 传输追踪 + 正式渠道复测

## 一、N03 证据的重新解读（先读，不要重复排查）

N03 三次"挂项目 MCP 的正式网页请求"在网关日志里的时序如下（来源：`../prep/N03/formal_window_02/window_gateway.log`、`../prep/N03/quota_window_03/rebind/window_gateway.log`、对应的 `window_tunnel.log`）。

| 请求 | 运行时第 1 个 MCP 会话 | 第 1 个 GET 流的结局 | 第 2 个会话 | 页面 |
|---|---|---|---|---|
| 12:07:23 compat | initialize 200 → initialized 202 → GET 200，之后**没有 tools/list** | 12:07:46 被远端取消（隧道日志 `stream 105 canceled by remote`） | 12:08:31 建立，**没有 GET**，12:08:41 tools/list 200 | N03_MCP_OK |
| 12:11:31 strict | 同上，GET 200 后**没有 tools/list** | 一直开着，到 12:13:40 关隧道才断 | 12:12:29 建立，GET 后 12:12:34 tools/list 200 | 12:12:45 前报"系统出现故障" |
| 12:53:22 strict 重绑 | 同上，GET 200 后**没有 tools/list** | 一直开着，12:55:28 才被远端取消 | 无 | 12:54:43 前报"系统出现故障" |

规律：
1. 三次请求里，运行时第 1 个会话一旦打开独立 GET 流（SSE），就不再发出 tools/list。
2. 两次失败中，页面报错都出现在第 1 个会话 initialize 后约 70–77 秒，那时它的 GET 流仍然开着。
3. 唯一的成功，是那条 GET 流在 12 秒后被远端掐断，第 2 个会话又恰好没先开 GET。
4. 控制台安装或刷新时，平台用的是另一套流程：tools/list 在 GET 后 1–3 秒到达，最后发 DELETE。这条路径从未卡住。

结论：
- **step 3 的失败与 strict/compat 无关。** `meta_inspect_scene` 两种 Schema 完全相同（`../prep/N03/minimal_schema_comparison.json`），把它当成"strict Schema 不兼容"的证据应撤回。
- **失败与网关提供的独立 GET SSE 流有关。** 我们看不到 AgentArts 客户端的内部实现。不论原因是连接池只有 1 条连接，还是客户端同步等待 GET，开着的长连接都会让后续请求发不出去。
- 本地复现已完成，见 `../prep/N04/repro_pool1/`（mcp 1.27.0，与网关相同的 `json_response=True` 会话管理器）：
  - 用连接池上限为 1 的客户端，按"init → initialized → GET 保持打开 → tools/list"的顺序请求，tools/list 卡到 PoolTimeout，日志特征与正式渠道一模一样。
  - 服务端对 GET 返回 405 后，无论 stateful 还是 stateless，同样的客户端都能立刻拿到工具列表。
  - 官方 SDK 客户端在两种模式下都正常。
- MCP 规范允许服务端对 GET 返回 405，表示不提供独立 SSE 流。网关从不主动给客户端推消息（`json_response=True`，无 sampling、elicitation 或 list_changed），去掉 GET 流不损失功能。

另外两类失败与 MCP 无关：
- `AgentArts.11010304`：出现时网关收到 0 个请求，例如 12:30 用的是改额度前的旧链接。这类请求按**无效实验**处理。规则是：额度、版本或分享范围一变，就重新生成链接。
- 12:32 的 `POST /mcp 401`：12:26 开窗时轮换了 token，但平台还带着旧 token，属于流程问题，见第四节。

## 二、约束（沿用 N03，不变）
- 不改 DORA；不新增工具；不改任何工具 Schema；`schema_profile` 默认仍为 strict。
- 不读 test 清单或金标准。
- 不把 token、签名或凭据写进命令行、文件、截图或日志。
- 隧道只在我批准的窗口运行。不提交工单；不改原正式应用；新付费资源须我决定。

## 三、代码改动

### 1. 配置（`src/ddagent/config.py` 的 `MCPConfig`，以及 `configs/gateway.example.yaml`）
```yaml
mcp:
  expose_tools: null
  schema_profile: strict
  transport:
    get_stream: false             # false：GET /mcp 返回 405，不提供独立 SSE 流（MCP 规范允许）
    stateless: false              # true：不签发 Mcp-Session-Id，每个 POST 独立；业务会话仍靠 session 参数
    session_idle_timeout_s: 1800  # 仅 stateful 生效；stateless 时必须为 null
```
- 新增 `MCPTransportConfig(ConfigModel)`，未知键报错。
- `stateless: true` 且 `session_idle_timeout_s` 非 null 时，配置失败。
- 默认值就是上面这组：本地实验与公网使用同一传输，不分两套。

### 2. `gateway/mcp_server.py`
`StreamableHTTPSessionManager(server, json_response=True, stateless=cfg.stateless, session_idle_timeout=None if cfg.stateless else cfg.session_idle_timeout_s)`。

### 3. `gateway/app.py` 的 `MCPTransport`
- 当 `scope["method"] == "GET"` 且 `get_stream` 为 false 时，直接返回 405，不进入 SDK：
  - 响应体为 `{"jsonrpc":"2.0","id":null,"error":{"code":-32000,"message":"Method Not Allowed: standalone SSE stream not offered"}}`。
  - 响应头带 `Allow: POST, DELETE`；stateless 时为 `Allow: POST`。
- 认证顺序不变：AuthMiddleware 在前，未带 token 的 GET 仍是 401。

### 4. 新增 `gateway/mcp_trace.py`：/mcp 传输追踪
- 这是一个纯 ASGI 中间件，放在**最外层**（AuthMiddleware 之外），这样 401 也会被记录。只处理 /mcp。
- 每个 HTTP 交换写一行日志：logger 为 `ddagent.gateway.mcp_trace`，消息为 `mcp_http {json}`。

| 类别 | 字段 |
|---|---|
| 时间 | `t_start`（UTC 毫秒）、`ttfb_ms`（到 `http.response.start`）、`duration_ms`（到最后一个 body 或断开） |
| HTTP | `http_method`、`status` |
| JSON-RPC | `rpc_method`（仅 POST）、`rpc_has_id` |
| MCP 头 | `has_session_id`、`session_id_h8`（Mcp-Session-Id 的 sha256 前 8 位）、`protocol_version`（MCP-Protocol-Version 头） |
| 其他请求头 | `accept`、`content_type`、`user_agent`（截断到 160 字符）、`cf_ray` |
| 状态 | `client_disconnected`（是否收到 `http.disconnect`）、`auth_ok`（`status != 401`） |

- `rpc_method` 的取法：缓存请求体，上限 64 KiB，只解析 JSON 的 `method` 字段。批量请求记成列表；解析失败记 `"unparsed"`；超过上限记 `"oversize"`。缓存的消息必须原样回放给下游，之后的 receive 直接转发给原始 receive。
- **严禁记录**：Authorization、Cookie、请求参数（`params`/`arguments`）、响应体、签名 query、session 参数值。
- 测试中要搜索日志全文，确认没有 token 子串，也没有测试 session 值。
- `user_agent` 是这次最想拿到的信息，它能告诉我们平台用的是哪种客户端库。

### 5. `ops/check_public.py`
新增检查项 `mcp_get_stream`：
- 带 agent token 发 `GET /mcp`，`Accept: text/event-stream`，用 stream 模式只读状态码，10 秒上限。
- `get_stream` 为 false 时，结果必须是 405 且带 Allow 头；为 true 时记 `skipped`。
- 该项纳入总的 `ok`。

### 6. 新增 CLI：`ddagent mcp probe-runtime`
用法：
```
ddagent mcp probe-runtime --url <URL> [--pool 1] [--get-wait-s 10] [--config ...] --out <path>
```
- URL 规则与 `lint-schemas --url` 相同：只允许 loopback 或配置的公网 origin，路径为 `/mcp`。
- token 只从配置指定的环境变量读取，绝不打印。
- 用裸 httpx 实现，`Limits(max_connections=pool)`，按平台运行时的顺序：
  1. 发 initialize（protocolVersion 用 2025-06-18）；
  2. 发 notifications/initialized；
  3. 发 GET。若返回 200 则**保持打开**，否则立即关闭；
  4. 发 tools/list，带 15 秒超时；
  5. 若有 session id，再发 DELETE。
- 每步记录 status、耗时、是否有 session id 和工具名列表。
- 通过条件：GET 为 405；tools/list 为 200 且工具集与 `expose_tools` 完全相等；全程小于 10 秒。
- 写法参考 `../prep/N04/repro_pool1/probe.py`。

### 7. 测试（unit + integration，全部用 ict 环境跑）
- 配置：`transport` 的默认值；未知键报错；stateless 与 idle timeout 冲突时报错。
- GET：不带 token 为 401；带 token 时，stateful 和 stateless 都返回 405，并核对 Allow 头。
- stateful：initialize 返回 Mcp-Session-Id；tools/list 正常；DELETE 返回 200。
- stateless：initialize 不返回 Mcp-Session-Id；不带该头的 tools/list 正常；DELETE 返回 405。
- `probe-runtime --pool 1`（对本地 uvicorn）：
  - `get_stream: false` 时，两种模式都通过；
  - `get_stream: true` 时，报告 tools/list 阻塞。这是回归证据，单测上限 15 秒。
- `GatewayMCP`（官方 SDK 客户端）对两种模式端到端：先 list，再调用一个隐藏工具，应得到 E-01 Observation。
- 追踪：initialize、notifications/initialized、tools/list、GET 405 和 401 都有记录；日志中无 token、无参数、无 session 值。
- 原有测试全部保持通过（N03 时为 1842 passed）。

### 8. 文档
- `docs/26_publish_bisect.md` 新增"N04 诊断更正"一节，写入第一节的表和结论。
- `docs/codex_reports/N03.md` 末尾加"结论更正"：step 3 不再作为 Schema 证据。
- `docs/06_environment_deploy.md` 写明传输配置。
- 更新 `docs/OPEN_QUESTIONS.md`。

## 四、鉴权流程修正（替代 N03"每个窗口轮换 token"）
- **同一测试日内 agent token 固定。**
  - 当天第一次开窗前，在一个专用的"网关 PowerShell"里生成一次 token，只存在于该进程环境中。
  - 当天所有网关重启都在这个窗口里进行。
  - 平台 MCP 资产的鉴权头每天只同步一次。
  - 当天最后一次关窗后，执行 `Remove-Item Env:DDA_AGENT_TOKEN,...` 作废 token。次日重新生成。
- **每次正式请求前做一次不耗额度的鉴权预检。**
  1. 在 AgentArts 控制台对 MCP 资产执行一次"刷新/重新获取工具"。
  2. 在网关追踪日志里确认：这一分钟内有 `rpc_method=tools/list status=200`，且没有 401。
  3. 有 401 就先修鉴权，不发正式请求。
- 若我不同意按天固定 token，就退回每窗轮换。但每次轮换后必须完成上面的预检，才能发正式请求。

## 五、本地验证（不开窗、不耗额度）
1. 运行 `pytest` 和 `ruff`，全部通过。
2. 本地网关以 `get_stream: true` 启动，运行 `probe-runtime --pool 1`，应看到 tools/list 阻塞。结果存为 `../prep/N04/probe_local.before.json`。
3. 改为 `get_stream: false`（stateful）后重启，`probe-runtime` 应通过。结果存为 `../prep/N04/probe_local.stateful.json`。
4. 改为 stateless 后重启，`probe-runtime` 应通过。结果存为 `../prep/N04/probe_local.stateless.json`。
5. 网关此时以 `127.0.0.1` 监听，不启动隧道。

## 六、正式窗口（须我批准；每步只发 1 次正式请求；遇到第一次有效失败即停）

### 准备
- 网关配置：`expose_tools: [meta_inspect_scene]`、strict、`get_stream: false`、`stateless: false`。
- 启动网关和隧道后，依次满足以下条件：
  1. `check-public` 全部通过，包括新增的 `mcp_get_stream=405`；
  2. `probe-runtime --url https://mcp.zk55051.xyz/mcp --pool 1` 通过；
  3. 第四节的鉴权预检通过。
- 平台侧：本次只改了服务端，测试应用的版本和工具选择都不动。
  - 把测试网页的每日额度从 0 调到够用的小值（如 20），分享范围保持"当前租户"。
  - **重新生成链接**，打开确认版本号后再发请求。

### 步骤
统一消息仍为 `不要调用任何工具，只回复 N03_MCP_OK。`

| 步骤 | 配置 | 通过条件 |
|---|---|---|
| A1 | 1 工具，strict，stateful，GET=405 | 页面为 N03_MCP_OK；追踪中运行时会话依次为 initialize 200 → initialized 202 → GET 405 → tools/list 200（GET 之后约 5 秒内） |
| A2 | 与 A1 完全相同，再发 1 次 | 同 A1。A1、A2 都通过才算复现稳定 |
| B1（仅 A1 失败且追踪显示 GET 405 后仍无 tools/list 时） | 网关改为 stateless 后重启，平台不动，先做鉴权预检 | 同 A1，但没有 session id |
| S4 | 12 工具（N03 文档中的别名清单），strict | 页面为 N03_MCP_OK，tools/list 计数为 12 |
| S4c（仅 S4 失败时） | 同样 12 工具，compat | 只有在这里两种 Schema 才真正不同 |
| S5 | 20 工具，采用 S4/S4c 中通过的那种 profile | 页面为 N03_MCP_OK，计数为 20 |

A1 失败时按追踪结果分流：
- GET 405 之后仍没有 tools/list：进入 B1。
- 出现某个 4xx：修复后停窗，向我报告。
- tools/list 为 200 但页面仍报错：说明问题在工具发现之后（模型或运行时）。记录后停窗，问我。

工具面变化时的流程：
- 每次改工具面，都要停网关、换配置、重启，在控制台刷新工具，并核对追踪里的工具数量。
- 平台侧要改工具勾选、提交新版本、同步网页、重新生成链接。

S6（24 工具）默认不执行：官方文档写明单智能体最多 20 个工具，记为"按官方文档不测"。除非我另行要求。

### 每次正式请求的记录
写入 `../prep/N04/publish_n04.json`，字段如下：
- 发送 UTC、实际版本号、链接状态、页面原文；
- 运行时各会话的追踪序列：每条的 `rpc_method`、`status`、`ttfb_ms`、`duration_ms`、`user_agent`、`cf_ray`；
- 是否为有效实验、截图路径。

不记录 token 或请求参数。

### 关窗
按 N03 的顺序执行：先停隧道，再停网关，核对 8080 已不在监听，外部 health 不再成功，清理环境变量，额度恢复 0。

## 七、正式闭环（另开窗口，须我批准）
S5 通过后，再按 `docs/26_publish_bisect.md` 的"正式闭环与超时"执行 Santa Rosa 正式链路：
- 链路为 `task_open → seg_building_damage → ras_area / ras_vectorize → vec_connected_components → task_submit_answer(accepted) → evidence_url`。
- 任一热工具超过 80 秒，立即停下问我。

## 八、交付
- 代码、测试和文档按两个提交分开：先 N03 收尾，后 N04。
- 报告写在 `docs/codex_reports/N04.md`，包括：
  - 本地复现前后对比；
  - 每次正式请求的追踪摘要；
  - 平台客户端的 User-Agent；
  - 最终能挂载的工具数量与 profile；
  - 尚缺的证据。
- 证据统一放在 `../prep/N04/`，验收摘要为 `acceptance_n04.json`。
