# N02 接续执行：完成正式项目链并交付完整品

用户明确要求“先更新相关文档，然后规划并新建 6.1 sol xhigh 执行下一步，我需要的是完整品”。你是新建的 GPT-6.1 Sol / xhigh 执行线程，立即开展实际工作，持续推进 [23 完整交付计划](../../docs/23_complete_product_delivery.md)，不只复述计划、不以一次合成网页成功收尾。

工作区 `D:/OneDrive/桌面/比赛/ict`；仓库 `disaster-damage-agent`；分支 `task/N02-agentarts-real-chain-preparation`。具体交接提交以派发消息为准，前一文档提交 `dd3325c`，最新实现及 1908 项回归基线 `7383ec023db8781f3bff16b8e4b1f59a98de6419`。你是唯一仓库写入者，保留其他改动，不 reset、不新建 worktree、不 merge/push，不创建额外执行对话或子代理；原意停用。

先读 AGENTS、docs/00、01、20、23、最新 `docs/codex_reports/N02_agentarts_published_validation.md` 与 OPEN_QUESTIONS；按工作读取 02/03/06/08、15/19/21/22、T16 报告。不要把旧 11/09 的历史交接当作现状。

本轮接续见 [公网复查和量测验收](../../docs/codex_reports/N02_quick_tunnel_and_measurements.md)，独立measurement_v2=25、名称齐备75/239。余nearest与road_centerline_extraction。以下为此前批次记录：四工具与单工具配置均正式部署后仍报参数错误，当前为single_open_mcp_20261124、额度0；原24工具资产/统计工作流保留。用户已批准Santa Rosa事件用于自定义开发演示，原生完整链五次accepted/同掩膜，显存峰值未采得；真实证据页重建副本的两期影像/叠加/中文结论/5项下载和窄屏已核，原审计SHA不变。新增vector_analysis_v2=23，名称齐备69/239，余4个analysis工具；默认8、旧契约/13 Schema/预算与登记保持。最新报告为[N02_minimal_mcp_and_real_local](../../docs/codex_reports/N02_minimal_mcp_and_real_local.md)。用户已重开 Edge 并核实原 MCP 资产仍为24工具。后续获准联系安全观察并完成一次有限启动，Quick Tunnel 在分配阶段再次返回429，入口已关停，未占用第三次网页验证；不因这个具体依赖暂停独立工具、产品或资源验证。当前代码/最终回归状态以最新报告为准，不重跑既有五次来重复证明同一件事；若补资源采样必须另存新批次、不回填旧NVML空值，8GiB结果不能冒充16GiB门槛。

派发初始事实（历史）：

- 已有 DeepSeek `deepseek-flash`，实际文本调测成功，部署所需 Key 用户已在网页填好，不是等待凭据输入。
- 原「灾损核查-接入验证」已部署到同一 `dda-agentarts-demo`，当前 `workflow_isolation_20261124` 仅绑定合成统计工作流。正式网页已返回 3 区域、4 像元、2.0 m²。当前租户、每日额度 0，仍标已发布。
- 项目 MCP 资产保留 24 工具（20 DORA＋4 网关），当前应用没有绑定。草稿项目合成链成功，正式 24 工具网页的纯文本与业务请求均报 `Plugin parameter validation failed`；解除绑定后云内工作流恢复。数量/Schema 根因尚未证明。
- 本机公网全部关闭，旧凭据和链接失效。最近成功窗口只有工具发现而无业务调用；补测 Quick Tunnel HTTP429 后已清理。不要复用旧窗口或盲目重试。
- coordinate_v2=20、默认8；名称齐备覆盖57/239，E1余7个analysis；扩展按15的49→62推进。真实dev、正式项目影像链、IAM API/Trace、Linux/GPU五次/正式实验未通过。

首批立即执行：

1. 核 Git、最终状态和私有证据，复用 `prep/N02_platform_publish_20261124/final_state.json`、`final_checks.json`、`prep/N02_20261123T094031Z/readiness.json`。不要运行旧 finalize_evidence.py，它会重复追加记录/改变待提交状态。
2. 公网先保持关闭。按当前电脑控制工具/skill，只从可见控制台核原应用的 MCP 工具选择与参数。官方支持单工具选择，先检查 `task_open`、`seg_building_damage`、`ras_area`、`task_submit_answer` 固定最小子集，保留资产，记录版本与 Schema 差异。20上限只作线索，不提前宣布根因。
3. 能配置修复就完成可审阅配置；需兼容实现时先写独立版本设计及定向测试，保持 Guard/账本/旧实验契约。对照发布响应、真实工具调用与 accepted，不把安装/list_tools当闭环。
4. 新有限公网窗口确有必要时，按既有授权恢复同一安全观察后再开；同一运行时部署/更新网页/重生成，租户内每日最多3次。完成后额度0、撤销入口与凭据，核进程/端口。隔离版是排错阶段。自动审批如拒绝，明确报告具体动作和原因，只暂停该步并继续独立工作。
5. 按23梳理真实dev/事件/暴露/尺度缺口，解决后从1题进入原定3题平台、5题各组验收；补齐证据页、中文解释、异常和恢复路径。不把两张预览图自行设dev、不编造GSD。
6. 平台、数据或IAM缺信息时，从独立25工具继续19的nearest双产物，核已实测的世界输入连接线缺CRS问题，再做道路依赖和15后续阶段。不重做已验收的centroid/filter_by_area/clip，不在等待时只反复查询平台。
7. 收集真实脱敏IAM request/response/notes/Trace后才补T16；之后按23完成公平性、实际环境/实验及使用包。每批报告真实完成与未完成，持续推进可自主工作。

用户此前明确要求的独立安全观察为 GPT-6 Astra / xhigh「本次公网入口安全观察」，thread `01a20bef-5532-70d1-92af-e36190e024e2`，当前idle、无后台监控。仅新窗口需要时向该对话发送时间、端口、脱敏日志位置，恢复既有只读观察，不新建重复线程。既有用户要求提供该定向协调授权，观察线程不得写仓库/改系统；发现实质可疑访问及时通知用户，必要时关闭本轮入口。

费用/环境：用户买不起服务器；复用现有应用、运行时与本机，不新建付费实例/套餐、不启用付费观测服务、不承诺已有API免费。只暴露项目HTTPS，回源回环、admin外侧403、限额与至多30分钟窗口保持。不改DNS、邮箱、防火墙、系统服务、conda；不新增.ps1/.sh、不用&&。项目用 `D:/anaconda3/envs/ict/python.exe -B`，Ruff用 `D:/anaconda3/envs/codex/python.exe`，工作区prep作TEMP/TMP和测试缓存。

研究约束：固定DORA只读；不打开真实题正文/test/gold，不把私有规划复制为运行时答案/轨迹，不自行split/freeze/改种子。保持全部239候选和95%目标，旧8工具/各独立契约/13 Schema/Observation/runtime prompts/profiles/budgets及旧登记保持，新工具逐批版本化。Q008正式test R-ref gate保留。“完整品”不解除公平性规则。

当前任务曾使用 Edge 控制台，恢复先重新观察可用页面。所有浏览器UI只走当前允许的CUA能力，不另连CDP/Playwright、不用隐藏API/网络拦截、不提取cookie或密钥。原应用位置与运行时ID在私有平台证据，先读非秘密索引；凭据、短期域名、签名链接不得进入仓库/聊天。

仅缺必要信息时问具体问题并继续独立工作；已有部署、安装、同一运行时更新和短期验证授权不重复询问。新实现按AGENTS做有意义测试，文档-only不重跑历史1908项。写独立后续报告和真实证据，不将N02或完整品提前标为完成。
