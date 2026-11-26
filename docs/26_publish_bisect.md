# N03 固定入口与正式渠道单变量排查

## N04 诊断更正与传输修复（2026-11-25，先读）

按网关与隧道日志重排 N03 三次挂项目 MCP 的正式网页请求，规律与 Schema 无关：

|请求|运行时第 1 个 MCP 会话|该会话 GET 流的结局|第 2 个会话|页面|
|---|---|---|---|---|
|12:07:23 compat|initialize 200 → initialized 202 → GET 200 后没有 tools/list|12:07:46 被远端取消（隧道 `stream 105 canceled by remote`）|12:08:31 建立，未先开 GET，12:08:41 tools/list 200|N03_MCP_OK|
|12:11:31 strict|同上|一直开到 12:13:40 关隧道|12:12:29 建立，GET 后 12:12:34 tools/list 200|12:12:45 前报错|
|12:53:22 strict 重绑|同上|一直开到 12:55:28 才被远端取消|无|12:54:43 前报错|

- 每次运行时的第 1 个会话一旦打开独立 GET SSE 流，就不再发出 tools/list。两次失败都在该会话 initialize 后约 70–77 秒、GET 仍开着时报错。唯一的成功，是 GET 在 12 秒后被远端掐断。
- 控制台安装或刷新走另一条路径，tools/list 在 GET 后 1–3 秒到达并以 DELETE 结束，从未卡住。
- `meta_inspect_scene` 两种 Schema 完全相同，步骤 3 不再作为 strict Schema 不兼容的证据。
- 本地复现（mcp 1.27.0，与网关相同的 `json_response=True` 管理器）：连接池上限为 1 的客户端按平台顺序请求，GET 200 保持打开后 tools/list 卡到 PoolTimeout，与正式渠道日志特征一致。GET 返回 405 后，stateful 与 stateless 都立即拿到列表。证据见工作区 `prep/N04/repro_pool1/`。
- AgentArts 客户端内部机制（连接池上限还是同步等待 GET）看不到。MCP Streamable HTTP 规范允许服务端对 GET 返回 405 表示不提供独立流；网关从不主动推送消息，关闭后不损失功能。
- `AgentArts.11010304` 出现时网关 0 请求，是旧链接/额度层面的拒绝，属无效实验；12:32 的 401 是轮换 token 后平台未同步。

修复（N04）：
- 默认 `mcp.transport.get_stream: false`：GET /mcp 在鉴权后返回 405 和 `Allow` 头，所有交换都是短 JSON 请求/响应。
- 可选 `stateless: true`：不签发 Mcp-Session-Id；业务会话仍靠工具的 `session` 参数。
- 新增 /mcp 传输追踪日志 `mcp_http`：方法、JSON-RPC method、耗时、User-Agent、cf-ray、会话头哈希；不记凭据、参数和响应体。
- `gateway check-public` 新增 `mcp_get_stream` 检查；新增 `ddagent mcp probe-runtime --pool 1`，按平台顺序在公网或本机复测，不耗网页额度。
- 正式复测步骤与记录见 [N04 提示](../prompts/codex/N04_mcp_transport_fix.md) 与 [N04 报告](codex_reports/N04.md)。

### N04 执行顺序与当前状态

**最终状态（2026-11-26 03:40 UTC）：N04 已闭环。** A1/A2 后，有效 S4（12工具strict，版本1795661268643）及S5（20工具strict，版本1795662564982）均回复N03_MCP_OK；S4 GET405后4.774秒list200，S5 list先于GET405约0.438秒，均无401、无工具调用。两步都单独确认新URL变更完成、从控制台打开，预检年龄22.533/17.764秒。原无效S4继续保留，不作为Schema证据。B1/S4c无需执行，S6不测。

诊断先关窗归零后，按用户取消时限及具体任务批准另起Santa Rosa阶段。20工具同版本正式网页一次任务完成原生分割→面积/矢量化→连通区域数→accepted→证据页。结果18个、15,856.64m²；分割4.641秒，无缓存，所有工具低于80秒；99.167秒取得accepted，160.334秒内观察到最终网页。两次内嵌evidence提交被拒后，平铺字段引用通过，失败记录保留。证据页三图层及两份派生下载哈希均已验证。模型关于vector模式“拓扑合并”的解释不准确，固定DORA实际统计矢量要素数，详见[N04报告](codex_reports/N04.md)。

最终隧道/网关关闭、8080无监听、外部health530、每日额度0/当前租户，03:40:05.841Z凭据清理且owner退出。该结果为本机历史影像dev演示，云端独立部署、精确LLM修订身份和冻结评测另行推进。新证据在工作区`prep/N04/formal_window_03/`，验收索引`acceptance_n04.json`；以下各段保留本轮历史时点，当前结果以本段和报告末节为准。

Windows 默认回归已完成：1908 passed，Ruff 通过。真实本机配置中，旧 GET 长流在单连接池下复现 tools/list PoolTimeout（15,125 ms）；GET 关闭后的 stateful / stateless 分别 78 / 110 ms 通过，均发现精确 12 工具。全部本轮服务已关闭，真实配置未变；见 [N04 报告](codex_reports/N04.md) 和工作区 `prep/N04/local_transport_validation.json`。

N04 实现已单独提交。开窗前确认开始时间、时长上限、当日 token 策略和鉴权同步方式；不得把本机或公网 CLI 探针成功写成 AgentArts 正式成功。以下是固定步骤，实测进度见接续记录。

2026-11-25 接续：实现为 `b352e66`，用户确认本日固定 token、受保护同步，并补充批准既有隧道凭据用途和 Authorization 目标；早先网络审批阻塞已解除。用户将截止延至 17:51:27 UTC。恢复段公网 check-public 通过，单连接池探针 4,765 ms、精确 1 工具；平台刷新在 17:21:20.865 tools/list 200，无 401。17:22:01.407 唯一 A1 使用新链接和旧发布版本 `1795611007134`，运行时 17:22:22.952 initialize 401，User-Agent 为 `python-httpx/0.28.1`，未建立会话、没有 GET/list/call。页面最终“系统出现故障或错误，请重新输入。”，不能用于传输或 Schema 对比。17:23 已停隧道和网关、8080 无监听、公网 health 530、额度归零。A2–S5 未执行。

关窗后重新保存相同单工具绑定，提交候选 `n04_meta_auth_refresh_20261125` / `1795627822650`，同步零额度测试网页并重新生成链接。候选尚未经过运行时验证；旧发布版本鉴权快照只是待验证假设，追踪不能区分缺少鉴权头和 token 不匹配。下一获批窗口先测候选的鉴权，不能把控制台发现成功当成正式版本凭据已生效。专用无公开服务的 owner 仅在内存保留当日凭据，确认当日最后窗口后清理。详情及截图索引见 [N04 报告](codex_reports/N04.md) 和工作区 `prep/N04/publish_n04.json`。

纽约当日晚间续接：用户批准一次性当日轮换后，同步现有资产与既有运行时 `n03-mcp-bisect`，版本 `1795653864546` 的 A1/A2 均正式通过。GET 405 后 1.266 / 0.555 秒 list 200，页面 N03_MCP_OK、无 tools/call；预检距发送 48.263 / 46.056 秒，User-Agent 为 `python-httpx/0.28.1`。此前提前 finalize / 浏览器闲置重置的操作错误及旧凭据丢失保留在报告，轮换阻塞已解除。

S4 的 12 工具 strict 公网发现及单连接池 3,891 ms 均通过，平台已选 12/12 并部署，渠道目标 `1795654921196`。正式发送却返回 AgentArts.11010304、网关 0 请求，且发送预检已过 75.498 秒、新 URL 变更完成没有单独核对，实际页面版本不可确认；记无效，不能归因 Schema，不进入 S4c。01:07:32/35 UTC 隧道与网关退出，早于 01:07:55 截止，8080 无监听、公网 health 530、当前租户额度 0。下一窗口须重试有效 S4，再 S5；发送时效检查须与 Enter 处于同一次调用。

20 工具离线配置已准备于 `prep/N04/S5_prepared/`：原 S4 的 8 个 DORA 定义保持，再复制既有 v2 的 8 个额外定义，加 4 个网关工具；不直接套用会改变 calc_div Schema 的旧 v2 原 8 定义。本地 SDK tools/list 精确 20，原 12 MCP 定义完全相同，尚未公开或正式发送。正式验证上限仍为 1 工具 strict/stateful。替代日凭据保留在无公开服务的 owner 中，待下一窗口或当日结束决定；确认结束后清理。详见 [N04 报告](codex_reports/N04.md)。

|步骤|工具面与传输|要求|
|---|---|---|
|A1、A2|仅 `meta_inspect_scene`，strict，stateful，GET=405|各发一次，均须回复 N03_MCP_OK；运行时 GET 405 后约 5 秒内出现 tools/list 200|
|B1（条件分支）|仅 A1 的 GET 405 后仍无 tools/list 时，改 stateless|重新做预检，无 Mcp-Session-Id|
|S4|原 8 个 DORA 加 4 个网关工具，共 12，strict|tools/list 数量 12，页面成功|
|S4c（条件分支）|S4 失败时，同 12 工具，compat|此时才比较实际不同的 Schema|
|S5|已启用工具中选 20 个，沿用通过的 profile|tools/list 数量 20，页面成功|
|正式闭环|S5 通过后另开获批窗口|Santa Rosa accepted，打开对应证据页；任一热工具超过 80 秒即停并询问|

S4 的精确别名为 `seg_building_damage`、`seg_building_damage_opt_sar`、`ras_area`、`ras_vectorize`、`vec_connected_components`、`vec_intersect`、`vec_buffer`、`calc_div`、`meta_inspect_scene`、`ledger_list_artifacts`、`task_submit_answer`、`task_open`。S5 只从已实现并已启用的工具中选择，具体清单随正式记录保存；不新增工具。S6（24 工具）按已核对的官方 20 工具限制不测，除非用户另行要求。

每次正式请求前必须通过当前配置的 `check-public`（GET=405 且非空 Allow）、公网 `probe-runtime --pool 1`，以及控制台刷新工具后的鉴权预检：最近一分钟有 tools/list 200、无 401。工具面变更须重启网关、刷新发现、更新平台勾选、提交版本、同步网页并重新生成链接；额度、版本或分享范围变化也必须重生成链接。

每次请求后在工作区 `prep/N04/publish_n04.json` 保存 UTC、实际版本、链接状态、页面原文、有效性、截图路径和运行时各会话的 `mcp_http` 序列，含 User-Agent、cf-ray、状态及耗时，不保存凭据或参数。按 N04 续接要求，第一次有效失败即停窗并报告。B1 仅适用于 A1 的 GET 405 后仍无 tools/list，S4c 仅适用于 S4 失败；这两个分支在停窗汇报、获得后续窗口确认后执行。4xx 或 tools/list 成功后页面仍报错时，不继续消耗请求。

2026-11-25；执行机 W / Windows，推理在本机 RTX 4060。N03 暂停 49/62 工具扩展和云端迁移，固定入口为 `https://mcp.zk55051.xyz`。正式渠道结果及本轮状态以 [N03 报告](codex_reports/N03.md) 和工作区 `prep/N03/` 的实际证据为准。

固定入口公网验收通过。正式网页恢复后，步骤 1 公共 Echo、步骤 2 项目单工具 compat 成功，步骤 3 单工具 strict 报错。三次限额 100 的获准对照均已执行，最后一次握手通过，至页面报错仍未收到工具发现请求。测试网页已恢复当前租户每日 0 次，关窗复核通过。[逐次证据](../../prep/N03/publish_bisect.json) · [关窗证据](../../prep/N03/quota_window_03/rebind/public_shutdown_check.json)

## 前置与当前准备

用户已确认完成新域名接入、登录、创建 `dda-mcp` 和 DNS 绑定。只核对本地状态，不代操作 Cloudflare 账号或 DNS。`D:\Programs\cloudflared\cloudflared.exe` 实测版本为 2026.11.2；登录证书与唯一隧道凭据在 `%USERPROFILE%\.cloudflared\`，凭据正文未读取或复制。真实 `config.yml` 已写入该用户目录，仓库仅保留 [模板](../deploy/cloudflared/config.example.yml)。`ingress validate` 通过；`/admin/sessions` 命中最后的 `http_status:404`。

如需重新完成用户前置：在 Cloudflare 为新域名选择 Free 计划，在注册商替换该域的 NS 并等待 Active；安装 cloudflared 后执行 `tunnel login`，选择该新域，再执行 `tunnel create dda-mcp`、`tunnel route dns dda-mcp mcp.zk55051.xyz`。不更改团队旧域、MX/TXT 或邮箱配置。

网关真实配置为忽略提交的 `configs/gateway.yaml`：只监听 `127.0.0.1:8080`，public origin 为固定域名，`bridge.warmup: true`，`demo.enabled: true`，白名单只有已批准的 `santa_rosa_demo_task0`。公开任务仅复用旧工作区的这一份 dev 演示清单；没有创建 test 清单或读取真实金标准。演示的 GSD 为既有输入声明的 0.8 m，并非独立测量。诊断期间关闭感知缓存，避免把命中缓存误作热推理。

### 路径与 TLS

命名隧道直接回源网关，不启动 Caddy。Cloudflare 在边缘签发并终止 HTTPS，本机回源 HTTP；客户端仍必须验证系统 CA 和主机名。允许的路径是 `^/(mcp|healthz|evidence|artifacts)(/.*)?$`，其余一律 404。该规则比旧 Caddy 多允许这些路径的根和子路径；网关不存在的路由继续 404。旧 Caddy 对 admin 返回 403，N03 的隧道返回 404；不把原应用的 localhost admin 鉴权响应当作外层隔离证据。旧 Caddy 的请求体/头限制和转发头删除也不会由这一 ingress 正则自动继承，网关原有鉴权、参数大小、Guard、签名和隔离仍按原实现执行。

## Schema 与工具子集

`mcp.expose_tools: null` 表示全部已启用工具，空列表表示不暴露工具；非空列表使用 MCP 下划线别名。未知、重复或未启用的名字使配置失败。隐藏工具调用返回 E-01，已有活动会话中的拒绝也进入账本。`mcp.schema_profile` 默认为 `strict`，原 Schema 保持；`compat` 仅改变对外列表和对应 JSON 文本解码，P1、S0、P2–P8、Q/A 与 Observation 格式保持。

compat 删除可选参数的 null 分支及 default:null，保留其非 required 属性；Any、异构 object/array 联合以 string 暴露并注明“传 JSON 文本”，入口先尝试 JSON 解码，再执行原参数校验。只有被转换的参数解码，session 和普通 string 不解码。开放 object 补 `properties: {}` 与 `additionalProperties: true`，顶层未知参数仍由 `additionalProperties: false` 和 P1 拒绝。pattern 移到描述，服务端仍验证。原始请求的大小限制也保留。

在仓库目录逐行执行：

```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent mcp lint-schemas --local --out ../prep/N03/schema_lint.json
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent mcp lint-schemas --local --config ../prep/N03/gateway.compat.yaml --out ../prep/N03/schema_lint_compat.json
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent mcp lint-schemas --url https://mcp.zk55051.xyz/mcp --out ../prep/N03/schema_lint_remote.json
```

`--local` 使用与网关同一 listing handler，经真实 SDK initialize/tools/list，不启动模型。`--url` 从真实 HTTPS MCP 列表读取，鉴权只来自配置指定的 agent token 环境变量；不要把项目 token 发给 Echo 或其他服务。默认输出是当前目录下的 `prep/N03/schema_lint.json`，上面的显式路径将证据集中到工作区的 `prep/N03/`。

## 启停窗口

隧道须在用户批准的具体时间窗口运行。本文件不构成已经开放的窗口。N04 替代 N03 的每窗轮换策略：开窗前先向用户确认，默认同一测试日 agent token 固定，只在当天第一次开窗前生成一次；当天的网关重启使用同一个专用 PowerShell 进程环境，平台 MCP 鉴权头同步一次。若用户不同意，则每窗轮换；每次轮换后必须重新完成上述控制台鉴权预检。当天最后一次关窗后清理变量，次日重新生成。凭据只留进程环境及获准的平台鉴权配置，不写命令行、文件、截图或日志。admin/signing 凭据也只从环境变量读取。仅在当天首次开窗、该终端尚无凭据时执行以下赋值，不在每次重启时重复生成：

```powershell
$env:DDA_AGENT_TOKEN = & 'D:\anaconda3\envs\ict\python.exe' -c 'import secrets; print(secrets.token_urlsafe(48))'
$env:DDA_ADMIN_TOKEN = & 'D:\anaconda3\envs\ict\python.exe' -c 'import secrets; print(secrets.token_urlsafe(48))'
$env:DDA_SIGNING_SECRET = & 'D:\anaconda3\envs\ict\python.exe' -c 'import secrets; print(secrets.token_urlsafe(48))'
& 'D:\Programs\cloudflared\cloudflared.exe' tunnel --config "$env:USERPROFILE\.cloudflared\config.yml" ingress validate
& 'D:\Programs\cloudflared\cloudflared.exe' tunnel --config "$env:USERPROFILE\.cloudflared\config.yml" ingress rule https://mcp.zk55051.xyz/admin/sessions
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent gateway serve --config configs/gateway.yaml
```

网关在前台运行，先确认 healthz 的 warmup=succeeded。另一个受控窗口启动隧道，保存这个窗口及进程所有权：

```powershell
& 'D:\Programs\cloudflared\cloudflared.exe' tunnel --config "$env:USERPROFILE\.cloudflared\config.yml" run dda-mcp
```

本轮配置变化通过停网关、换 `--config`、重新启动、刷新平台 MCP 发现并核对列表完成。不能仅在本地改 YAML 后沿用平台缓存。平台鉴权传递由用户操作或已授权的受保护流程完成，不在聊天中粘贴 token。开窗后，在持有同一 agent token 的终端执行：

```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent gateway check-public --url https://mcp.zk55051.xyz --out ../prep/N03/check_public.json
```

退出码 0 且 TLS、health、精确工具清单、无 token MCP=401、admin=404 全部通过，才进入正式网页测试。旧 Caddy 方案单独使用 `--admin-status 403`；N03 默认要求 404。每次换工具子集后按相应 `--config` 重新检查，保留每步 JSON，不覆盖失败证据。

到批准的截止时间或首个有效失败后，先在隧道窗口 Ctrl+C，再关闭网关窗口 Ctrl+C。只终止本轮持有的进程，不按名字批量杀其他服务；核对已退出及 `Get-NetTCPConnection -LocalPort 8080 -State Listen` 无结果。再用以下命令确认外侧 health 不再成功；Cloudflare 可能返回隧道错误页，不能把错误页的 HTTP 响应误作网关仍在线：

```powershell
curl.exe --connect-timeout 10 --max-time 15 -i https://mcp.zk55051.xyz/healthz
# 按天固定策略下，仅当天最后一次关窗执行；每窗轮换策略下每次执行。
Remove-Item Env:DDA_AGENT_TOKEN,Env:DDA_ADMIN_TOKEN,Env:DDA_SIGNING_SECRET
```

在 AgentArts 将本次测试网页每日额度恢复 0，保持当前租户分享范围。保存脱敏关停结果，不取消用户原应用或删除历史资产。

## 正式发布顺序与记录

本节以下是 N03 的历史步骤与实测记录；新一轮按文首 N04 顺序执行。历史的逐窗 token 轮换与默认 24 工具试验均已被 N04 替代。

使用独立的 N03 测试应用。模型与运行时取用户已有获准配置，观测付费开关保持原状态；每步只发 1 次正式网页请求，日额度不足时等待后续批准窗口，不消耗额外调试调用。保留新应用，原正式应用在用户确认诊断结论后才修改。

统一测试消息：`不要调用任何工具，只回复 N03_MCP_OK。` 这是验证正式发布时加载 MCP 配置的最小请求，成功本身不证明实际 tools/call。发布后核对网页实际绑定的版本与链接有效期；有版本变化时同步网页并核实，必要时重新生成链接。仅当前租户、每个测试步骤一次调用。每步开始前保存配置和列表，记录实际版本与网页原文。对于需要本地 MCP 的步骤，先确认入口仍在线和鉴权有效。

|步骤|挂载 MCP 与精确工具面|Schema|目的|本轮证据状态|
|---|---|---|---|---|
|1|公共 Echo，平台仅绑定 `echo`|服务原样|验证正式发布基线|限额 7，新链接返回 N03_MCP_OK。公共端实际列 4 工具|
|2|项目，仅 `meta_inspect_scene`|compat|最小项目工具面|限额 8，N03_MCP_OK。网关 list 1 次，call 0 次|
|3|项目，仅 `meta_inspect_scene`|strict|核实切换后的表现|限额 9，页面显示“系统出现故障或错误，请重新输入。”。网关 list 1 次，call 0 次|
|4|原 8 个 DORA + 4 网关，共 12|compat|常用工具面|步骤 3 失败后停止|
|5|既有工具中的 16 个 DORA + 4 网关，共 20|compat|核实 20 工具边界|未执行|
|6|已有 20 个 DORA + 4 网关，共 24|compat|核实数量上限|未执行|

### 2026-11-25 正式复现记录

步骤 1 网页版本号为 `1795607077875`，步骤 2 与步骤 3 为同一版本 `1795608249426`。三个步骤各发一次统一请求。步骤 2 到 3 还调整了每日额度并各自更新了链接。工具输入 Schema 一致。截图依次为工作区 `prep/N03/step1_echo_regenerated.jpg`、`step2_meta_compat.jpg` 和 `step3_meta_strict.jpg`。[正式记录与截图索引](../../prep/N03/publish_bisect.json)

用户要求单独检验每日限额，在 strict 首次失败关窗后批准最多 40 分钟，范围限现有体验额度。下表三次复核的每日限额均为 100，每种条件一次，分享范围为当前租户。网关访问与发出请求的时段对齐，安装资产、绑定工具及本地 CLI 的访问单独计算。

|发送时间 UTC|链接及版本|页面原文|该时段网关记录|截图（prep/N03）|
|---|---|---|---|---|
|12:30:10.598|保留原链接，1795608249426|AgentArts.11010304|0 个 MCP 请求|step3_strict_quota100.jpg|
|12:32:07.381|新链接，同一版本|系统出现故障或错误，请重新输入。|POST /mcp 401，list 0，call 0|project_quota100_second.jpg|
|12:53:22.286|同步当次鉴权，重新绑定、部署到既有实例，更新网页版本至 1795611007134 后再生成新链接|系统出现故障或错误，请重新输入。|POST 200、POST 202、GET 200，list 0，call 0|web_quota100.jpg|

控制台重新安装时能取得 1 项工具。最新正式网页请求的 401 已消失，仍缺平台侧握手后至工具发现或生成回复之间的详细错误。华为云文档给出的网页单用户每日上限为 100，还受应用设置的限额约束。测试网页已归零，2026-11-25T12:58:00Z 外部复核关窗完成。[官方网页版本与限额说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0032.html) · [复现报告](codex_reports/N03.md)

步骤4的 DORA 别名为：`calc_div`、`ras_area`、`ras_vectorize`、`seg_building_damage`、`seg_building_damage_opt_sar`、`vec_buffer`、`vec_connected_components`、`vec_intersect`；网关为 `meta_inspect_scene`、`ledger_list_artifacts`、`task_submit_answer`、`task_open`。步骤5/6必须复用已有经核对的 v2 契约、按此顺序保留前步全部工具再增加；在步骤4前不启动这两个后续诊断面。

### 步骤1首轮历史记录（2026-11-25 UTC）

用户完成登录后，全程通过 ChatGPT 的 Edge 扩展操作独立应用 `N03-MCP-正式排查`。使用控制台显示的 `DeepSeek-V4.1-Flash-1017`，新 MCP 资产 `N03-Echo-Public` 已部署成功，工具选择器确认只选 `echo`。公共端点实际列出 `echo`、`add`、`whoami`、`headers` 四项；“平台仅绑定一项”与“端点只有一项”须分别记录。初次发现文件 `echo_discovery.json` 的 `ok:false` 来自旧探针对数量必须为1的断言，initialize/tools/list 实际成功，不是离线证据。

正式网页实际版本为 `n03_s1_echo_20261125` / `1795596309566`。为恢复控制台禁用页签后的分享入口，另提交了相同配置 `n03_s1_echo_r1_20261125`，但没有同步该版本到网页；它不是本次被测版本。两次提交都取消了同步部署至实例。原正式应用未修改。

网页首次发布直接采用平台默认“所有租户可用、每日100次”，未先展示设置。发请求前已改为“当前租户可用、每日1次”；资源图标因窄表格被压成0宽度，使用临时宽屏布局后通过正常设置控件修改，未改DOM或绕过禁用控件。已恢复浏览器布局。该默认暴露经过应保留记录，不能写成从未对所有租户发布。

`2026-11-25T09:12:26.809Z` 仅发送统一请求一次，页面原文为 `AgentArts.11010304`，没有 `N03_MCP_OK`，未点击重试。失败截图为工作区 `prep/N03/step1_formal_error.jpg`，结果/资源限制摘录与状态在 `formal_web_result.json`、`publish_bisect.json`。结束后已保存“当前租户可用、每日0次”。公开报告不记录测试网页的能力链接。

本机网关/隧道未启动，项目侧没有本次请求；公共 Echo 的服务端访问日志无法取得，所以其 tools/list、tools/call 次数均为未知，不能写成0。失败后仅做了无凭据 SDK initialize/tools/list 复核，`2026-11-25T09:29:49.437120+00:00` 成功，仍为相同四项；这不消耗正式网页调用，也不证明平台运行时在失败瞬间成功访问了上游。受限网络中的失败尝试与随后正常网络成功结果分别保留。

此次失败令首轮排查停在步骤 1。正式网页当时只显示数字码，未显示详细报错或请求标识。已有公开错误表没有说明该数字码与历史 `Plugin parameter validation failed` 的关系。用户确认继续后，重新生成链接的 Echo 对照成功，后续步骤和最新失败见上表。

第一步有效失败即停止，不继续消耗调用。只有在线、鉴权、实际发现列表和版本同步均有效，失败才可用于比较；地址离线、发现失败或过期链接属于无效实验。步骤1失败指向发布/公共 MCP 基线，不能归责项目 Schema；步骤2失败定位到最小项目 MCP 接入，仍需数字码/详细响应，不能单凭英文页面认定某字段；步骤2成功而3失败才支持严格 Schema 兼容性；后续数量增加后的失败支持该集合/数量边界，仍需排除新增工具特有 Schema。各步不是逻辑上充分的唯一根因证明，应明确还缺哪一项证据。

步骤 2、3 的 `meta_inspect_scene` 输入 Schema 完全相同。该工具只有一个必填字符串 session，未涉及可空类型、Any 或 pattern。因此这对结果不足以定位 Schema 关键字。后续若需比较 Schema，须用工具数量相等、输入 Schema 确实不同的同一工具，待用户确认后开展。[Schema 比较](../../prep/N03/minimal_schema_comparison.json)

每步在 `prep/N03/publish_bisect.json` 记录：开始/结束 UTC、实际版本、精确工具清单与列表哈希、Schema 模式、相同请求、页面完整原文及实际数字码（若有）、脱敏请求标识、tools/list 和 tools/call 次数、业务会话数、截图实际路径、是否有效。网关日志用 `mcp_request method=tools/list` / `mcp_request method=tools/call` 汇总，SDK 内部缓存刷新不计入前者。不记录凭据、请求正文、签名 query；截图前关闭鉴权编辑控件。尚未执行的字段写 null/status=pending。

## 正式闭环与超时

正式 MCP 配置通过后，再另开获准窗口/额度，用批准的 Santa Rosa 演示执行 `task_open → seg_building_damage → ras_area / ras_vectorize → vec_connected_components → task_submit_answer(accepted) → evidence_url`。核对正式网页响应、真实账本、模型身份、输入回执、证据页及派生下载互相对应；不能以本地 accepted 代替正式闭环。

Cloudflare [524 官方说明](https://developers.cloudflare.com/support/troubleshooting/http-status-codes/cloudflare-5xx-errors/error-524/)本轮读取时写默认 Proxy Read Timeout 为125秒、Proxy Write Timeout 为30秒；N03 中约100秒是估计。本轮仍采用更保守的**任一热工具超过80秒即停并询问用户**，不修改 DORA、推理参数、会话预算或改成异步轮询。热运行实测值及未测工具见 [N03 报告](codex_reports/N03.md)。官方 [AgentArts 错误表](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0228.html)列单智能体最多20工具；这是文档约束，租户正式渠道结论仍由上述有效对照证据支持。
