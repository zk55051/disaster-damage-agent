现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- 项目命令用 `D:\anaconda3\envs\ict\python.exe`；辅助工具（ruff 等）用 `D:\anaconda3\envs\codex\python.exe`。不建 `.venv`，不用 PATH 上的 `python`。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# N03 固定公网入口（Cloudflare 命名隧道）+ 定位正式渠道 MCP 报错

## 背景与目标
- 网关、DORA 推理和证据都在本机（W，RTX 4060）运行。云主机暂不使用。
- 过去用 Cloudflare 临时隧道（Quick Tunnel）：地址每次都变，最近两次申请返回 429。改用**命名隧道**，固定地址为 `https://mcp.zk55051.xyz`（域名 `zk55051.xyz` 为新购，专用于本项目；不得改动团队旧域名及其邮箱记录）。
- 有了固定地址后，定位 AgentArts **正式渠道**的 `Plugin parameter validation failed`。已知事实（见 `docs/codex_reports/N02_agentarts_published_validation.md`）：草稿预览挂 24 个工具可以跑通；正式版挂上项目 MCP 后，连"不调用工具"的请求也失败；解绑 MCP 后正式版正常；4 工具与单工具复测时 MCP 地址已离线，结论无效。
- 本任务**暂停**工具扩展（49/62 工具、239 题覆盖）。在确认正式渠道工具上限之前，不再新增 DORA 工具。

## 人工前置（由我完成；你只列出步骤并核对结果，不要代我操作 Cloudflare 账号）
1. 在 Cloudflare 添加站点 `zk55051.xyz`（Free 计划），到域名注册商把 NS 改为 Cloudflare 给出的两个，等待状态变为 Active。
2. 安装 cloudflared：`winget install --id Cloudflare.cloudflared`。
3. 登录授权：`cloudflared tunnel login`，在浏览器中选择 `zk55051.xyz`。证书写到 `%USERPROFILE%\.cloudflared\cert.pem`。
4. 创建隧道并绑定 DNS：
   ```text
   cloudflared tunnel create dda-mcp
   cloudflared tunnel route dns dda-mcp mcp.zk55051.xyz
   ```
   隧道凭据 JSON 位于 `%USERPROFILE%\.cloudflared\<UUID>.json`，**不得复制进仓库**。

## 要做的事
1. **隧道配置模板**：新增 `deploy/cloudflared/config.example.yml`（真实 `config.yml` 放在 `%USERPROFILE%\.cloudflared\`，不提交）。
   - ingress 只放行网关的公开路径，其余一律 404：
     ```yaml
     tunnel: <UUID>
     credentials-file: C:\Users\<user>\.cloudflared\<UUID>.json
     ingress:
       - hostname: mcp.zk55051.xyz
         path: ^/(mcp|healthz|evidence|artifacts)(/.*)?$
         service: http://127.0.0.1:8080
       - service: http_status:404
     ```
   - 先用 `cloudflared tunnel ingress validate` 与 `cloudflared tunnel ingress rule https://mcp.zk55051.xyz/admin/sessions` 核对：admin 必须命中 404 规则。
   - 若与现有 Caddy 方案有路径过滤上的差异，在报告中说明，以本配置为准（Cloudflare 在边缘终止 TLS，证书由其签发，本机不需要证书）。
2. **网关配置**：`configs/gateway.yaml` 中 `public_base_url: https://mcp.zk55051.xyz`，监听 `127.0.0.1:8080`；`demo.enabled: true`，`demo.task_ids` 只放已获批的 Santa Rosa 开发演示题；`bridge.warmup: true`（启动时预热感知模型，避免首个公网请求冷启动）。
3. **Cloudflare 超时约束**：Cloudflare 代理对源站响应约有 100 秒上限，超时返回 524。用 Santa Rosa 实测每个工具在热启动下的耗时，写进报告；任一工具超过 80 秒时停下来问我。不要为此改 DORA。
4. **Schema 检查**：新增 CLI `ddagent mcp lint-schemas [--url <mcp地址> | --local]`，读取实际 `tools/list`，逐工具报告：工具总数；以及是否使用 `anyOf`/`oneOf`、`type: null`、空 Schema `{}`、没有 `properties` 的 object、`pattern`、`additionalProperties: false`、`default: null`、`format`、超长描述（>1024 字）。输出 `prep/N03/schema_lint.json`。
5. **兼容模式（不改契约，只改对外暴露）**：在 gateway 配置中增加两个开关，默认值保持现有行为不变：
   - `mcp.expose_tools`：只对外列出指定的工具子集，用于按数量逐级排查；未列出的工具调用照常返回 E-01。
   - `mcp.schema_profile: strict | compat`。`compat` 只改变 `tools/list` 中给平台看的 Schema：
     - 可选且默认 null 的参数，改为不带 null 分支的普通类型、不列入 required；
     - `Any` 改为 `string`，描述写明"传 JSON 文本"，服务端先尝试 JSON 解析；
     - `answer`/`evidence` 等 object 补上 `properties: {}` 与 `additionalProperties: true`；
     - 去掉 `pattern`，改为在描述中说明格式。
   - 服务端的 P1 校验仍按严格契约执行，两种模式下的 Observation 完全相同。
   - 新增测试：两种模式下同一调用的结果逐字节一致；compat 的 Schema 不含 anyOf/null/pattern/空 Schema。
6. **公网检查**：`ddagent gateway check-public --url https://mcp.zk55051.xyz` 通过（TLS、healthz、带 token 的 initialize 与 tools/list、无 token 被拒、`/admin` 返回 404）。结果写入 `prep/N03/check_public.json`（去掉 token）。
7. **正式渠道排查手册**：写 `docs/26_publish_bisect.md`，按下表顺序，每一步只改一个变量。每步记录：版本号、挂载的工具清单、Schema 模式、请求内容、页面原文报错或成功结果、网关访问日志摘要（tools/list 次数、tools/call 次数）、截图路径（`prep/N03/`）。正式网页每日额度有限，每一步只用 1 次调用。
   | 步骤 | 挂载的 MCP | 目的 |
   | :-: | :--- | :--- |
   | 1 | 公共 Echo MCP（`https://mcptest.io/fixtures/echo/mcp`，1 个工具），新建测试应用后发布 | 确认正式发布路径本身能用 MCP |
   | 2 | 本项目，`expose_tools` 只放 `meta_inspect_scene`，compat | 最小工具面 |
   | 3 | 同上，strict | 判断是否为 Schema 问题 |
   | 4 | 12 个（8 个 DORA 工具 + 4 个网关工具），compat | 常用工具面 |
   | 5 | 20 个，compat | 贴近官方 20 工具上限 |
   | 6 | 24 个，compat | 判断是否为数量上限 |
   - 第一个出现失败的步骤即为根因所在，此后停止测试，在报告中给出结论与证据，等我确认后再改正式版本。
   - 在正式渠道跑通后：用 Santa Rosa 演示题在正式网页完成一次 task_open → 分割 → 面积/矢量化 → 提交 accepted → 打开证据页的完整链路，作为正式闭环证据。
8. **启停**：在 `docs/26_publish_bisect.md` 写清楚开窗与关窗命令（启动网关、`cloudflared tunnel run dda-mcp`、关闭两者、确认 `https://mcp.zk55051.xyz/healthz` 不可达）。隧道只在我同意的时间窗口内运行，用完即关；每次开窗前更换 `DDA_AGENT_TOKEN`，并同步更新 AgentArts 上 MCP 的鉴权头。

## 验收
- `D:\anaconda3\envs\ict\python.exe -m pytest` 全绿，`D:\anaconda3\envs\codex\python.exe -m ruff check src tests` 通过。
- `prep/N03/check_public.json` 显示公网检查全部通过；`/admin` 从公网返回 404。
- `docs/26_publish_bisect.md` 中至少完成步骤 1–3，并给出根因判断（或说明下一步需要的证据）。
- 报告 `docs/codex_reports/N03.md`：改动文件、各工具热启动耗时、Schema 检查结果、排查结论、尚需我操作的步骤。

## 不要做
- 不提交任何凭据：隧道 JSON、cert.pem、token、AgentArts 鉴权值。
- 不改动 `zk55051.xyz` 以外的域名与 DNS；不修改 DORA；不改 Guard 行为与实验协议文件。
- 不为让平台通过而删除服务端校验；兼容模式只影响对外列出的 Schema。
- 不继续工具扩展；不使用 Quick Tunnel。
