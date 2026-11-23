# 22 Windows 回环与临时 HTTPS 接入验证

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

AgentArts 原草稿已重新观察，页面明确“会话过期，需要重新登录”；未安装项目 MCP、未修改提示词或提交版本。已提示用户在原标签重新登录，登录完成后继续使用已验证的地址/鉴权进行租户工具配额与调用采样。阿里云域名控制台的浏览器连接两次超时，未取得整区记录；这不是账号不可用的结论。域名、NS/MX/TXT/CNAME 和邮箱转发均未改动。

下一步：重新登录后先做原草稿的合成 MCP 调用/脱敏 request-response-notes 与可取得的 Trace；稳定域名/隧道需核账号和现有 DNS 整区记录。20 工具开发契约的租户配额尚未实测，不能因本轮 11 工具精确列表通过就宣称扩展平台面通过。真实 dev、事件/缺件、真实 GPU/Linux、T16 真实适配、正式实验与 Q008 继续独立验收。
