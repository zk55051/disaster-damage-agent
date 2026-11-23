# 18 图表工具与本机公网接入准备

最新N02完成核对和接续入口见 [20](20_n02_status_and_continuation.md)。本文件保留E1c历史：后续安全对话已按常规运维范围正常完成，公网搭建已获授权，但代理、隧道、平台链尚未验证；不沿用“对话仍被中止”作为当前状态。18工具及1856项回归见19。

2026-11-23，W。用户要求继续实现，项目完整后由本机提供公网服务，再接入比赛平台，并另开 GPT-6 Astra/xhigh 做防御检查。本批完成 tool.chart_data 的独立开发契约和合成验证，同时核对平台、域名候选和主机前置；未将本机映射到公网，未修改 DNS、系统防火墙或平台正式版本。执行记录见 [报告](codex_reports/N02_chart_v2.md)。

后续已推进至 18 工具的空间统计开发契约，最新见 [19](19_spatial_statistics.md)。用户确认可登录现有域名控制台且已有邮箱转发；只读 MX/TXT 快照已保存，后续仅准备独立项目子域并保留邮件与现有 NS 配置。腾讯云账号暂无法登录，尚未核实可用服务器。以下仍保留 E1c 当时的检查与未验证边界。

## 1. 图表调用实现

新增 configs/tool_contracts.chart_v2.overrides.example.yaml：version=2，显式 limit=16，保留 scalar_v2 的 15 个工具及来源语义，增加 tool.chart_data。默认 v1 和之前两个 v2 样例均不覆盖。签名来自固定 calculate.py，FakeBridge 复用原函数和 _nested_get/_normalize_label/_render_label_template 三个 helper，去装饰器后完整 AST 一致。为保留原版类型注解，仅在复制行保留明确的 Ruff 类型现代化例外；原有 30 个兼容函数 AST 不变。

|参数|处理|
|---|---|
|values|支持 ListOrDictStrAny 的对象或对象列表，包含原有 JSON 字符串规范化；不把任意嵌套字符串豁免 S0|
|value_field|必填点分字典字段，非空，每段只接受字母、数字、下划线或连字符，总长≤256|
|label_field / fallback_label_field / sort_by|同样的字段语法；可为 null 或空串，按原版表示未指定|
|label_template|可为空；只接受符合相同字段语法的 {token}，总长≤2048；残留括号、原始路径等拒绝，不执行 Python 表达式|
|fallback_label_prefix|普通字符串，继续接受原 S0 原始路径检查|
|descending|严格 bool，不接受 0/1 冒充 bool|
|top_k / round_digits|Optional[int]，可为 null；保留原版负 top_k 生成空结果等行为|

新 kind=field_path/label_template 仅在 v2 中启用，且必须绑定静态 str/Optional[str] 参数。P1 先验证这些明确位置，S0 才从通用路径启发式扫描中移除它们；values 内所有字符串/键及其余参数继续扫描。该机制不赋予文件访问能力，不允许 /、反斜线、..、URL 或函数调用表达式作为字段路径。

Q1 要求 data、records、source_count、kept_count、value_field、descending 存在且非 null；合法空数据保留空字典/列表和 0 计数，不扩大已有 Q005 的三项例外。sort_by 是可空回显，不声明为必须非 null 的结果。非数字记录保留原 stub/E-06；NaN 等非有限结果继续按上一批 Q1/E-16 记录失败，原输入字符串仍原样留审计。

Observation 先按原规则脱敏，然后只恢复与已验证参数完全相同的 field_path 回显，仍应用 secret 脱敏。工具额外返回的路径、错回显和其他字符串不获豁免。图表整理结果不自动获得 A2 业务来源链；合成测试确认仅引用图表数字仍不能通过 G3。

## 2. 已执行与覆盖边界

真实未修改 calculate stdio、FakeBridge、类型/路径拒绝、空结果、排序、重复标签、模板、取整、审计持久化和幂等均有合成测试。当前 16 工具的名称齐备覆盖为 47/239（19.67%），上一批 15 工具为 45/239，原默认 8 工具为 18/239；重用已有私有规划账本，未重读原题正文或执行真实题。239 分母和 95% 目标保留，仍须继续 11 个 analysis 工具、POI、感知、可视化和模型工具等阶段。

独立导出：

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent contracts export --overrides configs/tool_contracts.chart_v2.overrides.example.yaml --out-dir '../prep/N02_chart_v2_20261123/contracts'
```

本批已实际导出，仍为 initial、没有正式批准的 whitelist；不切换已有服务配置，不建立真实切分或登记。运行时 13 个 Record Schema、Observation、runtime prompts、profiles/budgets 和固定 DORA 保持。

## 3. 本机公网方案与当前阻断

拟采用：受信 HTTPS 入口 → 仅回环监听的受限代理 → 仅回环的项目网关。只放行 MCP、健康检查、签名证据/产物路径；admin 返回 403，其余 404。不得把文件共享、数据库、RDP 或整个本机端口范围转发出去。

[Windows 隧道前置模板](../deploy/Caddyfile.windows-tunnel.example)已准备：显式回环绑定、关闭 Caddy admin、2 MB 线级请求体上限、头部大小和读取超时、保留 MCP 流式刷新，并保留项目自身鉴权与 1 MB 参数限制。依据 [request_body](https://caddyserver.com/docs/caddyfile/directives/request_body) 与 [服务器选项](https://caddyserver.com/docs/caddyfile/options)。本机未找到 Caddy/隧道命令；该模板**尚未经过 caddy adapt/validate 或真实代理测试**，不能据此宣称入站限流、连接上限或公网防护已经完成。

用户已提供域名候选，公开 NS 查询指向 hichina.com，精确域名与查询证据仅保存在私有准备目录。当前不改 NS/A/CNAME、不迁移整区 DNS；须确认管理入口和已有记录后，为单独项目子域选择兼容的隧道方案。[Cloudflare 临时隧道](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)没有稳定性保证且不支持 SSE；当前 JSON 响应模式也仍须实测初始化、会话、调用和断连，不能直接认定兼容。

独立安全对话已按用户指定模型/推理级别创建，随后被平台安全机制中止，仅保留部分只读证据，**不等于安全审计通过**。主对话没有重试绕过该拦截。部分证据显示 MySQL 3306/33060 存在任意来源入站放行；这不等于已核实互联网可达，但须先收敛与项目无关的监听/规则并复查。Defender 状态受权限限制仍未知，不能由服务状态或 360 进程存在推断有效保护。

注册表 DisplayVersion=23H2、build=22631.4602，对应 [微软 2024-12 更新](https://support.microsoft.com/en-us/servicing/os/windows-11/2024/12/december-10-2024-kb5048685-os-builds-22621-4602-and-22631-4602)；详细补丁查询未获权限。微软[生命周期表](https://learn.microsoft.com/en-us/lifecycle/products/windows-11-home-and-pro)显示 23H2 Home/Pro 已结束支持。先由用户在系统设置复核并安排升级/重启；本轮不修改系统安全配置、不替用户重启或中断其他项目数据库。

公网开放前仍须：项目目标工具及真实任务准备完成、主机安全状态复核、实际代理/隧道验证、无凭据 MCP401、外部 admin403、有效凭据 MCP 初始化和白名单完全匹配、签名下载/失效、边界大小/超时/连接限制与快速关停演练。没有上述实际证据，不将“代码回归通过”标成“项目完整、可安全上线”。

## 4. 平台和 Google GPU

已在 Edge 登录后找到原“灾损核查-接入验证”草稿，原合成统计工作流存在。只读核对 MCP HTTP、请求头和 API Key 表单；已有另一项 Echo 测试服务不能当作项目网关。没有填入令牌、安装 MCP、提交版本或触发新的真实模型调用。关闭未提交表单后，按用户进一步明确授权保留草稿标签页。

用户询问 Google Pro GPU 权益。当前 [Google AI Pro 官方说明](https://support.google.com/googleone/answer/14534406?hl=en-001)列出 Colab 200 CCU，适用资格/地区、试用与家庭管理者限制须按实际账号核对；200 CCU 不是 GPU 小时。[Colab FAQ](https://research.google.com/colaboratory/faq.html)说明资源和会话时长有限。因此作为交互式推理/离线实验候选，不作为长期公网服务承诺；未登录检查该账号、购买或消耗其额度。

## 5. 接续执行顺序

1. 继续 E1 的 11 个空间工具源码语义、合成 Guard/FakeBridge/native 一致性；维持所有候选题与相同实验预算。
2. 并行处理实际数据/正式 dev、主机更新/无关入站规则复核、域名管理入口；不借临时预览伪造 dev 或 GSD。
3. 项目和主机前置通过后，先回环代理验证，再建立可撤销的单服务 HTTPS 隧道，运行既有 check-public，不直接转发原始网关。
4. 使用现有平台草稿，在已验证地址上配置 Header Bearer 鉴权，确认当前工具配额，再进行真实任务联调及脱敏样例采集；旧版本和正式登记沿用版本化规则。
