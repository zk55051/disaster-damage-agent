# 22 Windows 回环与临时 HTTPS 接入验证

最新平台状态见[正式部署与网页验证](codex_reports/N02_agentarts_published_validation.md)：已正式部署，云内合成统计隔离版的已发布网页响应成功；当前应用暂未绑定项目MCP。网页额度0，本机入口已关闭。下文保留临时入口及草稿项目链的历史证据。

2026-11-23，W；基线 4e7d3256f0351ec9ed74386614a6817d5e7f9878。用户已授权本机项目公网映射。本轮实际验证现有网关和 deploy/Caddyfile.windows-tunnel.example，未另建业务 API。范围为合成 fixtures + FakeBridge，默认 8 个 DORA 工具加 3 个已启用网关工具；不是 DORA 真实感知或 AgentArts 影像链。

## 1. 程序与回环验证

便携 Caddy 2.11.9、cloudflared 2026.11.2 来自各自官方 GitHub 发布，仅存私有 prep。Caddy ZIP 的官方 GitHub SHA256 与官方校验表 SHA512 均核对；Windows EXE 无 Authenticode 签名，不能写成签名验证通过。初次误把校验表按 SHA256 比较时已在解压前拒绝，改按其实际 SHA512 后通过。cloudflared 核官方 GitHub SHA256。没有安装系统服务、改 PATH/conda、修改防火墙或安装证书。

Caddy adapt/validate 均通过；只监听 127.0.0.1:56678，回源仅 127.0.0.1:56677，admin API 关闭、配置不持久化。实测：

|检查|结果|
|---|---|
|healthz、精确 MCP initialize/list_tools|通过；11 工具，无多余或缺失|
|无 token、错误 token、admin token 调 MCP|均 401|
|外侧 admin 路径（含编码及伪造转发头）|均 403，持有 admin token 也不放行|
|未知路径、尾斜线、配置/metrics 路径|404|
|2 MB wire body / 1 MiB args / 32 KB header|分别 413 / E-01 拒绝 / 431|
|慢请求头 / 慢请求体|实际约 10 s / 30 s 终止；后者为 Caddy 499|
|MCP JSON、独立 SSE GET、传输结束|通过；SSE 头立即透传，DELETE 后原传输 ID 为 404|
|合成分割—面积—G3 提交|通过；GSD 0.8→来源 0.3，幂等观测一致，答案 accepted|
|有效签名产物/证据、错误/过期/无签名/改路径|200 与 403 分别符合预期|
|关停与凭据日志检查|两个端口关闭；本轮三项随机秘密未出现在应用/代理日志|

上游 300 s read/write timeout 与 30 s idle 在适配后的真实配置中核对；没有等待完整 300 s，不能称该时长已实测。首轮 SSE 409 是探针在 SDK 已占用的会话上又开 SSE，改为独立会话复测通过；保留首轮证据。资源检查不是整机防护验收。

## 2. 临时公网 HTTPS

使用单服务 Quick Tunnel，URL 仅保存在私有证据，测试结束失效。cloudflared 回源到 Caddy，并按已安装 CLI 帮助设置 `--http-host-header 127.0.0.1:56678`，使其命中模板的 Host 匹配；不能直接暴露原网关。使用显式空私有配置、禁自动更新、metrics 仅回环；不读取/修改个人隧道账号配置。

现有项目 check-public 在实际临时地址上完成系统默认 CA/主机名校验，TLSv1.3、health、精确 11 工具和无凭据 admin 403 均通过。随后实际通过 HTTPS 执行合成工具链，面积 92.16 m²，G3 accepted；HTTPS 产物和证据均 200，错误及过期签名均 403。该面积来自合成感知，不能用于真实数据指标。

首轮 URL 已生成但 edge 尚未注册时，TLS 为 SSLEOFError；未关闭证书验证。等待实际 Registered tunnel connection 后复测通过。停止本轮 cloudflared 后外侧 health 为 502，随后停止 Caddy/网关，两个回环端口关闭。Windows 以本轮持有的子进程句柄终止进程，退出码为 1；这是有限测试的主动终止，不宣称服务优雅退出。所有测试会话先按项目 admin close 完成。

Quick Tunnel 的临时域名、无可用性保证及不支持 SSE 是[官方明确限制](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)。本轮证明当前 JSON Streamable HTTP 请求成功；持续 SSE、恢复订阅、长耗时真实推理和平台兼容性仍须稳定方案验证。

## 3. 关停、平台与下一步

私有 `prep/N02_public_entry_20261123/probe_proxy.py` 和 `probe_https.py` 使用项目 ict 解释器、工作区 TEMP，启动器持有全部子进程句柄，并在 finally 依序终止本轮隧道、Caddy、网关，核端口关闭；不按进程名称批量杀进程。当前没有遗留入口。复测时使用新合成运行目录/随机环境凭据，不复用已失效 URL/token。模板 admin off，不能依赖 `caddy stop` 的 admin API 作为关停方式。

上述首批平台观察曾显示“会话过期，需要重新登录”。后续用户已登录并明确允许短期凭据传输与安装，实际结果见第四节；不再将登录或本次授权列为当前阻断。阿里云域名控制台的浏览器连接两次超时，未取得整区记录；这不是账号不可用的结论。域名、NS/MX/TXT/CNAME 和邮箱转发均未改动。

下一步：补T16正式API样例/Trace；稳定域名/隧道需核账号和现有 DNS 整区记录。真实 dev、事件/缺件、真实 GPU/Linux、T16 真实适配、正式实验与 Q008 继续独立验收。

## 4. AgentArts 原草稿24工具合成接入

2026-11-24 UTC，在新建的最多1800秒临时窗口重新核验TLSv1.3/系统CA、health、精确24工具（20 DORA＋4网关）、无凭据admin403。原草稿安装 `DORA-Guarded-合成接入验证`，HTTP MCP使用获用户明确批准的短期Bearer鉴权；平台部署成功、发现并添加全部24工具。凭据无admin权限，明文仅在本轮进程环境/内存及获准的平台鉴权配置，不写仓库或日志。

原「灾损核查-接入验证」草稿实际调用 `task_open → seg_building_damage → ras_area → task_submit_answer`，平台显示运行成功19.16秒；网关四条调用均SUCCEEDED，答案92.16 m²（1024×0.3²）和证据引用 `@s2.area_m2` 被accepted。感知使用FakeBridge合成数据；旧Echo及原二值掩膜工作流没有替代项目调用。草稿提示词备份后更新，未改仓库runtime prompts，未提交版本/发布渠道。本次24工具发现、附加、调用成功不等于平台最大配额或49/62工具目标验收。

Trace面板打开后读取超时，浏览器扩展连接丢失；恢复时电脑工具无法核验当前网址而停止，未取得完整Trace或正式API样例。已有UI截图/文字和网关账本可复核合成链，不能代作T16已发布API request/response/notes。

05:04:13Z本轮关停完成：1个合成会话closed，隧道撤销后外侧health为502，两个本地端口关闭，三个持有句柄的子进程退出（主动终止码1），日志无本轮三项随机明文秘密。草稿仍保留离线服务配置，重新测试须更新新地址和凭据。私有证据在 `prep/N02_agentarts_install_20261123/`，详见[平台报告](codex_reports/N02_agentarts_synthetic_integration.md)。

按用户要求新建的GPT-6 Astra/xhigh对话完成有限只读安全观察：35次网关请求与已知验证/合成/关闭流程相符，未发现实质可疑信号或匹配Defender检测事件。Caddy日志为空，代理层被拒请求不可见；实时防护状态查询权限不足，不能据此宣称整机安全。下次公网开放前先补足脱敏代理访问日志，并在开放前开始观察；不记录Bearer、签名query或请求正文。本轮观察已随关停结束，简报仅保存在私有 `prep/N02_agentarts_security_observe_20261124/`。
