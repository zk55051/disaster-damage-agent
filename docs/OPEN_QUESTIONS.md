# OPEN_QUESTIONS：待人决定的问题

Codex 遇到实质规格歧义、错误或缺少外部信息时，在这里记录事实、影响和待决定项。仅暂停依赖该决定的步骤，其余已获授权工作继续推进。已有用户决定直接落实。

N05 阶段 A 接续（2026-11-25，America/New_York）：用户已决定 R8 采用兼容写法，普通数值字段平铺字符串，`scalar_dict` 保留与答案同结构的逐叶字符串引用，禁止 `{value_ref: ...}` 包装；02 §6.1 / 03 §6 与 Guard 不变。实际拒收证据为 1 次 S0/E-05 原始路径检查、2 次 A1/E-12 对象 evidence，随后 accepted，不能确认 session 复制错误；原始错误 session 不可取得，不触发条件性规则。阶段 A 只修提示词说明与下载响应，离线回归结果见 [N05](codex_reports/N05.md)。Q-001 的模型精确身份/端点/价格、Q-010 的候选事件映射与27未定样本处置、数据输入/评分多边形缺件及后续冻结/预算批准仍保持原状态；本轮没有开展留出集、付费试点或平台窗口。

N05 B1 前序决定及核查：A 已独立提交 `2df2ed4`（默认1917 passed、170 deselected；Ruff通过）。用户批准采用309条候选及40候选/45未完整核对的如实措辞，并明确“先核清这27个样本再继续”；现已创建正式 overrides，SHA与候选逐字一致。239题/211样本全覆盖、合格题涉及32候选组、27未定无合格题依赖。来源核查为：Tokyo7缺模拟日期/事件口径，Japan7缺派生图块对照，Kodagu–Nepal2明确跨事件依赖；RescueNet11的固定声明来源链支持Michael2018纠错候选，应复用既有hurricane_michael组，仍待用户批准，缺失图像字节/GPS不冒称已核。Q-010全体核验未过，B2以后暂停；来源确认草稿尚未发送。Q-001及输入/评分缺件未因本轮解除，后续下载/冻结/LLM预算/平台窗口须分别批准。详见[N05报告](codex_reports/N05.md)最新节。

N05 B1 最后决定（2026-11-26，America/New_York）：RescueNet11已获用户批准并入既有hurricane_michael（12→23），正式overrides现为320样本/40组，SHA=`5fbbeb06e3916d3d2355b15a9f9c4edfe82764e0e6cc3c15e30583a00f74ee5d`，原309条保留。320项helper核验和最终事件/配置定向57项通过；不把A的全量覆盖冒称已包含新增JSON。剩余16条待来源方资料，用户选择自行联系维护者，Codex仅保留草稿、没有发送授权。Q-010和45事件门槛仍未闭环，B2以后暂停。既有330输入/18评分多边形缺件记录本轮未刷新、未下载，Q-001在C阶段另核模型身份/端点/价格，未发起任何LLM收费调用。

## Q-010-N05-20261126

**最新用户决定优先于上述 B1 历史停止点。** 用户明确决定：剩余16个未定样本（Tokyo7、Japan7、Kodagu–Nepal2）均不含合格题，保持“未定”，不编造事件、不参与切分，不再等待维护者回复。用户自行并行联系维护者，回复只用于更新数据集描述，不改变已批准的切分原则。

用户接受“全体事件数与45不一致”作为已记录的协议偏差：320个已映射样本形成40个组，239道合格题涉及的32组全部有已批准映射，211个合格样本均已覆盖；336个样本中的16个仍未定，因此不能把40声称为核实的全体事件数。此处批准的是上述偏差及条件性继续，不宣称官方45已经复现。

执行要求：保留原45事件检查为默认；只有显式选择引用本节决定的审核文件，且绑定真实任务来源SHA、事件映射身份、实际已映射组数、合格组数和完整未定样本集合后，才允许以偏差状态继续。程序必须重新确认每个未定样本均不含任何合格题；有一条合格题未映射、未定集合不完整/变动或来源/映射不一致仍报错。摘要与切分保留 `event_count_matches_45=false` 和偏差审计，不伪报通过。95%工具名称覆盖门槛继续保留，按Q-012扩展规划显式设置容量，规划白名单与实际网关开放工具分别说明。

允许继续B2最小下载盘点；对应下载范围随后已单独获批，执行状态见下方B2最新增补。切分沿默认 `split_seed=20261123`、`sample_seed=20261124`，只发布dev。stage1冻结仍须先询问，留出集正文与评分多边形隔离、既有登记和运行结果保持原规则。

## Q-012-N05-20261126

执行前已向用户说明：优化49集合覆盖228/239（95.40%），完整62集合覆盖239/239；当前按频次算法的limit49仅224/239，limit62提前停在52工具、230/239，不能混称。用户明确选择优化49集合、规划结果独立保存。未来inventory显式传 `--dora-tool-limit 49`、规划工具集合与独立输出路径，保留95%门槛；不创建/覆盖默认 `configs/tool_whitelist.json`，不自动扩容实际网关或改变运行时工具Schema、语义与预算。默认8、S5诊断16个DORA加4网关、已实现独立25工具及规划49/62分别报告；后续B4实际工具面由用户另选。

用户同时选择 `--header-scope qualifying`，保留全体资格/事件行，仅读合格题的真实pre/post头。对应296个缺失目标含2个已核本地复用，新增网络294个（HF282、GVLM12）；范围选择当时不构成下载批准。用户随后对精确清单单独回复“继续”，批准下载、所需GVLM官方源包与2个本地复用，当前执行状态如下。

## N05 B2/B3/B4 最新完成状态与 C3 决定（2026-11-26）

以下最新状态接续后面的历史下载阻塞：298个必需pre/post输入全部通过固定manifest的大小/完整SHA验证，共1,293,200,254 bytes；HF282、GVLM12、本地复用2、原已有2，无异常，下载owner/worker已结束且凭据未保存。inventory/split/public依次通过；515行/239合格题/211样本/32合格组、40映射组/16未定零合格及false的45事件比对状态与已批准偏差均保留。独立规划49工具覆盖228/239（95.40%），默认白名单/实际网关未扩容。

默认种子20261123/20261124形成dev10事件117题、留出22事件122候选并分层抽30题。先仅发布dev；告知最终30题中的3题涉及Nepal已暴露事件、1题直接共享已暴露输入及冻结效果后，用户明确批准首次stage1冻结。已冻结、stage1验证12项通过且单独提交a14d22f，30份test清单由受限数据程序生成，Codex未打开正文；stage2/正式test评测仍未批准。暴露声明保留，不宣称这些题为独立未见验证。

B4用户选择S5的16个DORA+4网关：名称覆盖20/117（17.09%），默认8+4为4/117（3.42%）；固定覆盖子集及全117题计划在私有pilot_plan.json，SHA=`73a183c0d0cafdade508b54e739b03dd5fd6a90d8ec312ea85836a956a1d2469`。S5是保留默认语义的独立v2诊断面，不是完整measurement_v2。全部dev声明输入尚缺19个（18时序影像、1矢量），覆盖20题的声明输入均在；其中19 optical/1 SAR，SAR权重仍缺，公开资源根尚未构造。不据名称覆盖宣称可执行率或关闭其他运行依赖待办。

Q-001的N05当前决定：用户指定SDK base_url=https://api.deepseek.com、model=deepseek-flash，价格/费用上限暂缓；未知费用不记免费。官方当日文档映射至DeepSeek-V4.1-Flash-1017，并要求带工具的思考模式回传全部历史reasoning_content。用户已在两方案中明确选择“保留思考并实现回传”；C3实现/测试接下来进行，真实LLM尚未调用。不得自行关闭思考、改共同预算或把别名公开映射当作账户响应已验证。详情见[N05最新报告](codex_reports/N05.md)。

N05 C3最新验收：用户选择的reasoning_content原样回传已实现；实际SDK/本地合成API/MCP覆盖G1/G2/G3，定向50 passed，最终默认1961 passed、170 deselected、125 warnings（1107.97秒），Ruff通过，源码身份795d03c7…最终前后不变。新增字段继续落盘脱敏，不改答案来源、Guard、提示词或预算。光学smoke的本机配置和299文件公开资源根已准备；DDA_LLM_API_KEY尚需本机受保护输入，真实LLM仍未调用，费用/批量上限按用户要求暂缓。详细证据见[N05报告](codex_reports/N05.md)末节。

N05 C2最新澄清：用户已明确批准固定1道光学dev题、G1/G3各一次的潜在计费调用与环境/内存owner凭据处理；这接续首次自动审批拒绝，未绕过拒绝。首次执行在模型请求前因DEMO关闭但仍列出task_open而启动失败，0会话/工具/LLM调用。用户随后批准非DEMO本机工具面修正为16个DORA+3常驻网关=19个；原20道覆盖子集、pilot_plan字节与stage1不变，补充记录SHA为c6bbd14a…，scope.v2为2a3aaf43…。真实health与SDK19工具列表已通过，服务已关闭；旧窗口关闭后凭据已清，现重新等待受保护本机输入。生产代码/Guard/预算及GET405/stateful未改，不把该准备失败计入模型失败，不增加批量/test授权。8+4/16+4只适用于包含DEMO条件接口的口径，非DEMO实际为11/19，覆盖仍4/117与20/117。

## N05 B2 历史部分下载状态（2026-11-26）

精确下载范围已经批准。独立重核296个原缺失目标：HF网络3/282、GVLM12/12、本地复用2/2，共17个通过大小/完整SHA校验、279个缺失、0个异常；剩余740,230,637 bytes。清单和固定manifest SHA不变，未覆盖已有目标或修改本地素材。源包整体1,048,726,380 bytes及其观测SHA已记录；这不是上游预提供整体哈希，最终12个PNG另匹配固定manifest。旧330输入/18评分多边形缺件记录不作为本轮更新后的全部依赖统计，评分资源和其他运行依赖仍未补齐。

HF匿名CLI返回401，既有浏览器取得3个文件后，官方下载出现Edge `ERR_BLOCKED_BY_CLIENT`；具体客户端原因未定，未改变安全设置或绕过阻止。当前仅等待用户选择可用获取方式：现有只读HF token经本机隐藏输入，或用户自行下载剩余精确文件；不再请求相同下载范围批准。临时无凭据回环队列已停止并确认监听关闭。详见[N05报告](codex_reports/N05.md)末节及私有 `prep/N05/b2_partial_download_targets_review.json`。

真实inventory/split/public/freeze均未执行，B4实际工具面未选；Q-010已批准的偏差条件和默认种子不变。Q-001模型精确身份/端点/价格及LLM预算仍待C阶段确认，无本轮LLM调用/费用、GPU推理、AgentArts或公网窗口；stage1和正式test使用仍须另批。

## N05 默认种子与历史暴露决定（2026-11-26）

默认种子事件级预检（仅既有安全资格审计，不是真实split/30题抽样）将Santa Rosa分到dev，将 `nepal_flooding` 分到test候选池。历史准备文档的输入 `nepal_flooding_00000436` 与本轮2道合格题直接共享影像，该事件共有9道合格题/7个合格样本；事件层应记历史已暴露，不等于9道题答案全被看过，也不能把候选池说成最终30题已选中。

已向用户提交上述具体影响，用户明确选择：“按默认种子只推进dev，记录暴露；test/冻结另问”。因此不改种子、不删题、不移动事件；本轮dev试点继续，涉及该事件的未来test不得称独立未见验证，正式test使用与stage1冻结仍须单独批准。B2下载请求可独立继续，来源确认和45事件偏差批准均不自动解除此声明限制。安全证据：工作区 `prep/N05/default_seed_exposure_review.json`。

N04 最终状态（纽约2026-11-25晚，UTC 2026-11-26 03:40）：**传输与正式开发演示已闭环。** A1/A2后，有效S4的12工具strict、S5的20工具strict/stateful/GET405均正式回复N03_MCP_OK；网页版本分别1795661268643、1795662564982，新URL变更及预检时效均单独核验。原S4旧链接/过期预检无效证据保留。随后独立Santa Rosa阶段经正式网页完成原生影像工具链、accepted、证据页及掩膜/矢量两份下载哈希核验，结果18个损毁连通区域、15,856.64m²；热分割4.641秒、无缓存，全部工具低于80秒。最终隧道/网关/owner退出、8080无监听、外部health530、额度0/当前租户，03:40:05.841Z当日凭据清理。详见[N04报告](codex_reports/N04.md)末节与工作区`prep/N04/acceptance_n04.json`。

N04 剩余产品/研究问题：Agent文字将vector模式误述为拓扑合并，固定DORA实际返回矢量要素数；数值和证据页正确，文字须人工复核。模型配置「灾损核查-接入验证」保持，但精确上游LLM修订身份未独立取得。一次DOM提取遗漏相对下载URL的签名脱敏，随后已修正，最终凭据清理，详见报告偏差。上述结果为本机历史影像dev演示，不关闭云端独立运行、新影像泛化或冻结评测的待办。N03客户端内部连接池机制仍未知；单工具strict/compat相同，旧失败不能作Schema差异证据。平台实测User-Agent为`python-httpx/0.28.1`。N04要求的12/20工具与Santa Rosa正式链不再列为未完成。

N04 第一窗口历史：Windows 默认 1908 passed、Ruff 通过，stateful 78 ms / stateless 110 ms，实现 `b352e66`。网络授权补充后，首窗公网与鉴权预检通过，但旧版本 `1795611007134` 的唯一 A1 initialize 401，提前关窗并归零；当时准备候选 `1795627822650`，没有在该窗重试。晚间经用户批准例外轮换，已被新版本 `1795653864546` 的有效 A1/A2 通过结果接续。旧版本鉴权快照仍非确定根因，最新 12/20 工具和独立 Santa Rosa 待办见上文及 [N04 报告](codex_reports/N04.md)。

N03 固定入口及正式步骤 1–3 已实测。待核实的问题是项目单工具 strict 在正式网页的运行时错误。网页限额提高到 100 并重新绑定后，网关握手通过，直到网页报错仍未收到 tools/list。正式 Santa Rosa 闭环与工具数上限等待这条链路恢复。[N03 报告](codex_reports/N03.md)

## 最新用户决定（2026-11-24，America/New_York）

2026-11-24（America/New_York）用户最新要求为云端完整成品，并新开 GPT-6 Astra / xhigh 继续执行，明确拒绝租用 AutoDL。最终验收包含关闭研发电脑项目服务后，线上仍能发起新影像分析并取得结果与证据。部署实施以 [25 云端方案](25_cloud_product_delivery.md)和 [23 验收计划](23_complete_product_delivery.md)为准。 当前代码 HEAD 为 `77889f6`，独立工具 25 个、名称齐备 75/239，历史回归 1987 项通过。三份既有未提交证据页修改待验证。完整云资源和正式链尚待核实，详见 [交接报告](codex_reports/N02_cloud_product_handoff.md)。

Q003 的下一步是核实现有云端资源、架构、持久化和费用条件。Q002 需要有效云端 MCP 地址上的正式错误证据、合法 IAM 样例及实际 Trace。Q012 的当前实现为 25 个工具，原 49→62 目标继续按 15 推进，并尽早处理平台容量。Q004/Q008 等仅限制各自依赖的研究步骤。

## 历史状态索引（2026-11-24 前序批次）

- 最新实现/演示批次见[报告](codex_reports/N02_minimal_mcp_and_real_local.md)：独立 vector_analysis_v2 为23工具，名称齐备覆盖69/239，余4个analysis工具。固定DORA filter_by_area全筛空时会产生null几何占位要素，当前Q2拒绝、不签回执；没有修改原版或伪造空成功。旧契约、13 Schema、实验预算与登记保持。
- 用户已明确批准 Santa Rosa 已预览事件用于开发与产品演示并登记暴露。已创建独立自定义dev演示清单，原生链串行五次accepted且掩膜一致；尺度采用已核公开输入元数据声明0.8m，未独立测量。原图/预测与历史Nepal暴露均登记。证据页的两期影像、叠加、中文结论、签名下载与窄屏已实际核验；原审计记录哈希保持不变。无正式test/split/freeze、gold评分、LLM或平台真实影像验收；五次峰值显存null仍不满足完整资源门槛。下方2026-11-23的dev暂停记录为历史，完整事件表/正式切分仍待验收，Q004/Q008保持。
- 平台最新为 single_open_mcp_20261124、绑定task_open，原24工具资产和工作流/历史版本保留。获明确批准后四工具和单工具均正式部署、更新网页并重生成链接，纯文字仍报 Plugin parameter validation failed；不能断言20工具或嵌套Schema为唯一根因。网页每日额度0、当前租户，本批没有新公网窗口；服务级元数据/离线入口与正式运行时适配继续排查。下方“当前无MCP隔离版”已被这一实测状态接续。IAM样例/Trace仍缺。

- 2026-11-24完整品接续：用户明确要求更新文档并新建GPT-6.1 Sol/xhigh执行，交付范围和验收写入[23](23_complete_product_delivery.md)，派发提示为[N02_complete_product](../prompts/codex/N02_complete_product.md)。先核官方支持的应用内单工具选择与Schema；原24工具资产不删，20工具限制仅为诊断线索。完整品包含正式项目链、真实影像/证据页、API/Trace、49→62工具、数据与原定实验/运行包。本轮无实现变更、无新公网窗口；Q001–Q004/Q008/Q010及Q011回放依赖继续分别处理。无需用户重复批准已完成的模型Key输入、隔离部署或旧链接重生成。

- 当前接续：[20](20_n02_status_and_continuation.md)为入口，N02部分完成。原AgentArts草稿24工具项目合成链曾19.16秒成功（92.16 m²、accepted、FakeBridge）；随后已正式部署。已发布网页在24工具绑定下出现插件参数校验错误，用户批准解除离线MCP绑定的隔离版后，原云内统计工作流实际返回3区域、4像元、2.0 m²。当前运行时为该隔离版，原MCP资产/历史版本保留，网页每日额度0、本机入口全部关闭；见[最新平台报告](codex_reports/N02_agentarts_published_validation.md)。已发布项目MCP链、正式IAM API样例/Trace、真实影像、稳定入口等仍待验收。24工具草稿成功不能外推正式渠道上限或49/62工具验收。用户已完成模型Key输入，不再等待登录或该凭据交接。Q008保留。

- 最新 E1e：coordinate_v2=20 工具，新增 ras.sample_point / vec.pixel_to_world，绑定实际栅格边界、CRS和输入SHA，Q1独立复核返回值；定位/采样值不作为终端损毁统计来源。名称齐备覆盖仍57/239，余七个analysis工具按19继续，见[21](21_coordinate_tools.md)和[接续报告](codex_reports/N02_public_entry_and_coordinates.md)。五份旧契约与13 Schema保持；下方18工具/1856项为历史批次，最新回归以接续报告为准。没有新需用户裁定的协议歧义；本轮没有实现变更，未重复1908项回归。

- 最新 E1d：18 工具的 spatial_stats_v2 增加像元计数与派生矢量最大多边形统计，名称齐备覆盖 57/239；GSD、回执和剩余九个 analysis 工具的条件见 [19](19_spatial_statistics.md)及[报告](codex_reports/N02_spatial_stats_v2.md)。本批暂不开放原始矢量直连 max_polygon，以免默认 CRS/面积属性被当作已验证来源；不删候选题。用户确认域名管理可登录但有邮箱转发，已只读核对公开 MX/TXT，保留现有记录；腾讯云账号登录不可用，计算资源未核实。下方 15/16 工具为历史批次，公网仍未开放。

- 最新 E1c：独立 chart_v2 接入 tool.chart_data，16 工具的名称齐备覆盖为 47/239；默认 v1、既有 v2、13 个 Schema 和固定 DORA 保持。详见 [18](18_chart_and_public_preparation.md)与[报告](codex_reports/N02_chart_v2.md)。下一批是 11 个 analysis 工具；下方 E1a/E1b 的下一步描述为历史阶段状态。
- 用户已授权项目完整后使用本机提供公网服务、提供域名候选，并允许保留原平台草稿标签。仅完成 NS 和平台表单只读核对，未改 DNS/安装 MCP/开放隧道。用户指定的独立安全对话被平台机制中止，部分主机证据存在待处理项，不能当作审计通过；代理模板未验证，主机更新/防护与实际入口限制仍是上线前置。缺外部信息仅暂停相关步骤，继续本地实现。Google AI Pro 的 Colab 200 CCU 只作离线 GPU 候选，账号资格未代核。

- E1b 的独立 scalar_v2 已实现显式来源、公开常量角色与 A2；工具数量仍为 15，默认 v1 和原 cpu_v2 字节保持。设计和限制见 [17](17_scalar_provenance.md) 与 [报告](codex_reports/N02_scalar_provenance.md)。本批没有需用户重新批准的路线选择；真实公开常量未生成，正式 dev、事件/缺件和平台配额保持原门槛，下一批转入 chart_data。下方 E1a“未放行 A2”指原 cpu_v2 的历史/保留行为。

- E0/E1a 已落实本地 v2 显式数量/独立导出/实际文件快照绑定，7 个新增 CPU 标量可经过相同 Guard/审计链调用；默认 v1 字节与 8 工具面保留，opt-in v2 为 15 工具。当前仍未给新标量终端答案放行 A2，下一小批先处理必要来源链，再做 chart_data/空间工具。详见 [16](16_cpu_v2_contracts.md)和 [E1a 报告](codex_reports/N02_cpu_v2.md)。未做真实切分、冻结、GPU/LLM 或平台部署。

- 用户已授权数据侧读取并代执行。Q009 身份修复已实施；Q011 的 59 道规划盘点形状已修复，515 题完整可解析，239 题合格。用户已选择 Q012：保留全部候选题和 95% 目标、规划扩大工具面；实测至少 49 个 DORA 工具覆盖 228/239，全部需求 62 个。见 [轨迹与扩展报告](codex_reports/N02_trajectory_and_expansion.md)和 [15 计划](15_tool_expansion_plan.md)。当前生产仍是原 8 工具；Q010、真实输入/影像头、正式 dev/Q004 和扩展契约/平台工具配额仍待核。没有生成真实切分或登记。

- N02 已完成独立 RGB 派生与源码/元数据审计，补安装缺少的 dora-bench 后，W 正式网关原生服务健康与 MCP 列表通过；没有建立真实任务会话或重跑 GPU 预览。[报告](codex_reports/N02.md)与[操作步骤](12_local_gateway_preparation.md)已更新。当前 health.cuda 缺 Bridge 属性会默认 false，不能当作 CPU/GPU 实测判据。
- 按用户“或者你看看”已查本地文件：未找到真实 dev 清单、真实 paths/event_split/preregistration 或完整“45 事件—样本”表；历史合成清单不算。已有数据完整性已在授权后核清。336 个 sample_id 已整理为 309 条候选归属及 27 条未定，未发布正式映射或自行切分。见 [14 事件复核](14_real_data_identity_and_events.md)和下方历史 dev/暴露记录。
- 固定版本 LICENSE.md 已完整保存；DINOv3 发布文件普通请求 401，已知本地发布路径不存在，仍待补，不用源码许可替代。资源问题的用户回答是“必须要服务器吗”，可借资源状态仍未知；已解释本机准备无需额外主机、平台托管也是待核候选，未新开收费服务或公网中继。

- N01 已完成平台原生合成试用、本地依赖安装与原版 DORA 单次真实预览，见 [N01 §12](codex_reports/N01.md#12-两张原图到齐原版dora本地真实预览成功)。安装后 1681 项离线回归及 Ruff 通过；下方首轮缺包和下载暂停记录保留为历史，不表示仍缺素材或 torch。
- 用户此前要求新开 `gpt-6.1-sol` / `xhigh` 对话，本对话已按 [11 交接](11_agentarts_real_chain_handoff.md) 接手 N02。无华为云服务器、未决定报名、尽量不新增支出；学校/队伍资源仍未知，早期已询问并解释用途，不重复确认已知状态。
- 两张原图是 RGBA，N02 已用保留原字节与 SHA 映射的 RGB 派生方式满足三波段描述，没有放宽 P2 或改冻结契约；它仍不代表真实 dev 任务通过。需要补的是实际公开任务身份/元数据和既有预览暴露的处理。
- T18代码c28f4f1已通过父独立1587默认+94 DORA CPU、Ruff/diff与专项验收，见 [汇总](codex_reports/T00_T18_acceptance.md)。真实 HTTPS/MCP/AgentArts 影像链、T16 剩余实现与正式实验仍未完成。
- 待外部输入：Q001–Q004；待具体规则裁定：Q008；数据准备待核：Q010、Q011 的回放部分。已决定并实现：Q005/Q006/Q007/Q009；Q012 已决定扩展路线、待逐工具实施。
- 缺信息只暂停依赖它的步骤；环境盘点、文档、合成验证继续。下一步执行 [09计划](09_next_steps.md)，真实接入和实验不得依据“离线通过”标记完成。

## N02 dev/暴露输入记录（2026-11-23）

现有入口 02 §3 的 PublicTask 必须具有实际问题/字段、来源 SHA 与 dev/test 身份；`gateway/sessions.py` 从公开清单创建会话。独立预览不能凭文件名或缺省值补成正式题。最初只查存在性，用户授权后已执行数据核验与失败的 inventory，仍没有正式 dev 清单。已匹配到源任务声明 GSD=0.8 m、CRS=null、无时间戳；不是独立测量，不能替代事件切分与预览暴露处理。

后续由评测成员先核数据完整性、盘点 45 事件/资格/覆盖；按 00 §9.2、05 §2 处理已暴露的 Santa Rosa 原图/预测范围，再进入首次真实切分。如默认切分与暴露边界发生冲突，须提交具体影响及可选方案再问用户，不通过改种子、删除事件或把预览图直接标 dev 解决。当前只暂停真实会话、split/public/freeze 与依赖它的平台影像链；现有服务准备、许可和资源评估可继续。Q005/Q006/Q007 不变，Q008 gate 不解除。

这不是新增已批准的协议例外；真实 GSD/CRS/时间和公开任务身份继续保持未知。具体所需人工命令及汇总回传字段见 [12 §2–3](12_local_gateway_preparation.md)。

## N01 首轮状态（2026-11-22 用户本地日期）

- W 已用 ict Python 3.11.18 重新盘点：项目直接依赖 21/21 匹配、pip check 通过；全量 DORA lock 仍有缺失/版本差异，torch 等未安装。T00 的旧 seaborn/matplotlib 缺口不作为现状。GPU 只有静态设备/驱动证据；完整 doctor/推理未执行。
- Q001：用户授权直接操作后，已核模型编码 deepseek-flash，将 AgentArts 模型服务根地址改为完整 `/chat/completions`，文字调测成功，服务已发布，验证草稿亦预览成功（1.23 s）。UI 此次仍显示思考过程，原调测默认为流式/2048/0.5；实际版本身份、关闭思考、冻结参数与两端工具调用仍待核验，不宣称 Q001 闭环。当前 Runner 未传递思考模式要求的 reasoning_content；真实文字回复不证明多轮工具兼容。实际范围见 [N01 §8](codex_reports/N01.md#8-用户授权直接操作404-修复与草稿验证)。
- Q002最新：接入验证应用已部署为IAM认证API，网页隔离版实际响应成功；正式IAM API尚无实际签名调用与request/response/notes，样例目录仍只有README。真实工具链样例到齐后才补T16剩余部分，见[最新平台报告](codex_reports/N02_agentarts_published_validation.md)。Q003：用户无华为云服务器，未来云GPU/区域/稳定公网网关和预算待定；当前AgentArts区域不代定GPU主机位置。Q004仍待真实dev诊断。已发布网页合成统计不代表项目MCP/真实开发题/API适配通过。
- 后续实际推进（见 [N01 §9](codex_reports/N01.md#9-下一步实际执行非思考参数与低成本路线)）：平台工具/思考标签与关闭思考能力已补，草稿非思考/0.1/4096已保存，一次文字验证0.97 s；本地SDK两次模拟请求21项通过。实际版本、真实多轮工具、调用上限/重试公平性仍未知，不把UI/模拟结果当Q001完整闭环。用户偏好尽可能不花钱，按 [10低成本路线](10_low_cost_execution.md) 优先核报名审核及官方资源/学校设备；本队云券额度、GPU覆盖和有效期未取得，不启动自费采购。本轮无新协议歧义，Q008 gate不变。
- 最新用户方向（2026-11-23）：先搭建看效果再决定报名，且要在AgentArts试。已完成原生合成掩膜工作流真实调用及中文报告，正常1.63 s/缺面积1.26 s，最终独立代码16项通过，见 [N01 §10](codex_reports/N01.md#10-先试效果再报名平台原生工作流试用)。报名审核不再阻塞试用；下一项确认本机dev影像/权重目录。该工作流不含DORA推理/项目账本，不代替Q002真实dev API样例或Q001两端验收；不新开云资源/公网中继，不改变正式实验地点和Q008 gate。
- 素材/安装初期记录（2026-11-23 UTC；后续结果见下一条）：用户授权下载最小素材及安装缺少的torch。ict现为torch 2.11.0+cu128/torchvision 0.26.0+cu128，固定DORA lock适用161项匹配、23项不适用，pip check通过；小型CUDA矩阵/NMS及DORA感知模块导入通过，尚未模型推理。已有光学建筑权重核对官方固定revision清单条目并硬链接复用；选定的两张原始PNG尚未下载。浏览器下载超时、电脑控制因当前网址访问校验终止，当前只暂停相应下载/真实预览，不重问报名或索取凭据。详见 [N01 §11](codex_reports/N01.md#11-真实素材准备与用户授权安装pytorch)。
- 后续已完成（2026-11-23 UTC）：用户手动下载两张PNG，SHA/完整性/1024×1024 RGBA核验通过；固定DORA原码取RGB前三通道后单次真实识别成功，工具调用16.29秒，PyTorch峰值已分配1.93 GiB，输出掩膜/叠加图。原版FP32/window518/batch2，无补丁或感知缓存；没有金标准精度/GSD面积结论，不修改网关冻结契约。安装后1681项离线回归及Ruff通过，见 [N01 §12](codex_reports/N01.md#12-两张原图到齐原版dora本地真实预览成功)。当前只将本地预览记完成，项目HTTPS/AgentArts真实影像链和原N03门槛仍待办。
- 没有新增协议歧义；Q005/Q006/Q007 保持，Q008 仍未裁定，正式 test R-ref gate 维持。缺外部输入不暂停其他独立准备。证据 `../prep/N01_20261123T025800Z/readiness.json`，本次仅按用户授权修改项目依赖环境，未改协议、冻结或运行正式实验。

## T18 部署诊断与人工边界（2026-11-22）

- 完成 W 离线 check-public（系统 CA、origin/token、MCP 精确白名单与无凭据 admin403）、UTC 日志/14 份轮转、真实状态 health、合成可选预热及 .session 恢复、受限 runpack 与 D2–D7 手册。两题 × G0–G3 × 一次仅为 FakeBridge/ScriptedLLM 机制演练；不替代原 T18 第 7 项 L 人在旁确认。
- Caddy 日志 URI/header 删除是编码过滤，不改实际签名请求；语法按官方 log 文档核对，本机没有运行 caddy validate/systemd/Linux。真实公网证书链诊断、GPU 预热、AgentArts 演示及正式实验/冻结仍需人执行。
- docs/06 的样例采集顺序已修正：当前 probe-message、batch/run agentarts、Trace 适配均未实现；先用已实现 admin/prompt 人工采样，取得脱敏样例后补映射、完整 batch/resume/fallback 与 Trace 回归，不能调用占位 CLI 取得样例。
- Q001–Q004 和 Q008 保持未决，Q005/Q006/Q007 已定规则保持；“继续”不构成 Q008 重试公平性规则选择。本轮没有新增需人裁定的协议歧义，不改变冻结 Schema/Observation/profiles/budgets/runtime prompts/预登记或 DORA。具体命令与待验收项见 08_runbook、codex_reports/T18。

## T17 离线范围与评分边界（2026-11-22）

- 无新增需用户裁定的规格冲突。F03 的 OOM 在真实 Q1 短路，另用独立同名旧产物 stale-envelope companion 取得 Q2/E-16；两条证据都验证没有旧产物提交，不把 companion 计入主故障分母，不制造错误码或改变 PostGuard。
- F01–F10 使用确定性公开合成开发题、FakeBridge 与 ScriptedLLM；每场景/组/模式至少五道不同题及配对正常序列。F02/F03 仅操作本轮拥有的合成资源，异常/取消/写盘失败时 finally 恢复 hash、mtime 与存在性。
- prefilled 先取得一次真实故障响应再继续；模型无回答保持未提交，模型回答/提交与脚本对照分开。自修复率只有独立官方评分、当前 attempt/source/registration 和字节来源都匹配才可报告，无分保持 null。同类错误按实际 guard/shadow 事件判断，不要求错误参数完全相同。
- 公开序列构造保守支持单面积字段、公开明确类别/模态/GSD；不支持的真实问题失败关闭。真实题选择、LLM/GPU/Linux/AgentArts/公网及真实 gold 评分未执行。Q001–Q004、T16 样例缺失与 Q008 正式 test R-ref gate 保留。实现、合成证据、独立评分配置与人用命令见 `codex_reports/T17.md`。

| 编号 | 提出任务 | 日期 | 问题 | 影响 | 决定（人填写） |
| :-: | :-: | :-: | :--- | :--- | :--- |
| Q-001 | 规划 | 11/21 | 主 LLM 的具体模型与端点（必须是 OpenAI 兼容并支持 function calling，且 AgentArts 能用同一模型） | T12、T15、T16、AgentArts 配置 | N05用户确认SDK端点api.deepseek.com与deepseek-flash；官方当日映射V4.1-Flash-1017，账户实际响应身份仍未验证。用户选择保留思考并回传，C3已离线验收；价格/费用上限暂缓，批量仍须单独预算批准。平台Key输入的历史成功不等于本地DDA_LLM_API_KEY已设置；当前准备受保护本机输入，未发起收费LLM调用。 |
| Q-002 | 规划 | 11/21 | AgentArts 已发布 API 的请求与响应格式（见 `docs/agentarts_api_sample/`） | T16 | 已部署IAM认证运行时，正式网页云内统计成功；实际签名API调用、脱敏request/response/notes和完整Trace仍缺，网页结果不替代。 |
| Q-003 | 规划 | 11/21 | 云端区域与域名方案（是否需要 ICP 备案） | T07 部署、AgentArts 联调 | 2026-11-24 用户要求云端独立成品并排除 AutoDL。先核现有云资源、额度和 ARM64/CPU 原生推理可行性，再完成持久化与入口。资源不足时给出具体预检和费用方案，新的付费支出需授权。见 25。 |
| Q-004 | 规划 | 11/21 | 金标准占位符 `trajectory[N]` 的计数方式（T13 用开发数据诊断后填写） | R-gold |  |
| Q-005 | T02 | 11/21 | value_outputs 的源码可空/有效空条件，历史证据见 T02 记录 | T08 Q1/Post-Guard、契约语义 | 已决定：仅三处明确条件例外，其余缺失/null 拒绝。T08 已落实并见 03 §5.10.1；不补 0、不删 value_outputs。 |
| Q-006 | T03 | 11/21 | 已有阶段 2 的重冻授权、旧版本与结果作废记录 | T15 实验编排前置机制 | 已决定且T15已实现：保留旧阶段2/原结果，另存版本化新预登记并记录旧结果失效/需重跑。机制与合成验收通过；未执行真实重冻。 |
| Q-007 | T06 | 11/21 | mcp 1.27.0 + FastMCP 3.2.3 的真实 calculate stdio 把 DORA 的 JSON 字符串返回为 structuredContent={"result":"…JSON对象…"}，而 03 §8/T06 要求优先结构化结果。是否允许只对这个单字段包装做精确 JSON 对象解包（仍优先 structuredContent、保留 raw_text），让 parsed 保持 DORA 原生字段？ | 真实 CPU stdio 已复现；只在自有传输边界适配，不改 DORA/Schema/Q-005/Q-006 | 用户于本对话 2026-11-21 明确选择“允许精确解包（推荐）”。仅解包单字段 result 且其字符串能解析为 JSON 对象的情况；仍优先结构化内容，保留 raw_text。其余形状原样保留。 |
| Q-008 | T15 | 11/22 | 固定 DORA `dora/agent/llm.py` 的 `build_chat_model` 没有向 ChatOpenAI 传 `max_retries`；额外 generate_args 会进入请求 extra_body，不能用于设置客户端重试。如何满足各组重试次数一致，或是否明确接受参考组的预算差异？ | 只暂停正式 test R-ref 的真实子进程启动；不修改 DORA、不改变冻结主 LLM 预算。W 缺 langgraph/langchain_openai，不能以默认值记忆声称一致。配置、假 runner、独立真实 CPU 评测可离线完成。 | 待人决定；未执行真实 R-ref。 |
| Q-009 | N02 | 11/23 | 515 道题只有 447 个原题号，66 组跨维度冲突。用户选择内部 `tN__原题号`，官方保留原 ID 与任务类别作用域。 | 来源作用域已接入盘点/公开清单、gold/R-gold/R-ref、转换与官方评分解析；02 等身份语义已同步。 | 用户明确批准并已实施；515 个内部 ID、文件名与 session_dir 唯一，原 JSON SHA 不变。回归记录见 [身份修复报告](codex_reports/N02_identity_repair.md)，旧登记/结果不改。 |
| Q-010 | N02 | 11/23 | 336 个真实 sample_id 不能由旧末尾数字规则解析，需显式事件归属，并处理跨地区/多事件样本。 | 默认45门槛保留；经显式审核的条件性偏差允许数据流程继续，真实缺件仍须处理。 | [2026-11-26最新决定](#q-010-n05-20261126)：批准320样本/40组；16未定不含合格题、不参与切分，不再等待作者。239合格题/211样本/32组全映射。接受与45不一致的已记录协议偏差，要求显式审核、来源/映射身份绑定和未定零合格验证；任何未定含合格题仍错误。B2下载和stage1冻结另批，默认种子、只发布dev；联系维护者由用户自行进行。 |
| Q-011 | N02 | 11/23 | 原 iter_gold_steps 不识别合法 reduce 的 values/field 形状及内嵌 tool 模板，导致 59 题失败。 | 原阻塞全量资格盘点；规划计数和真实回放必须分开。 | 数据侧已按固定源码修复并重审：515 题可解析、239 合格；不再用 228 下界。R-gold 在合格题仍有 2 道形状阻断，其他形状解析也不证明绑定/执行成功；Q004 的真实 dev 门槛保留。 |
| Q-012 | N02 | 11/23 | 239 候选题涉及 62 个工具；原 11 个 DORA 名额不能满足 95% 完整题工具覆盖。 | 扩展涉及数量、语义契约、Guard/FakeBridge、必要来源链、G0、平台同工具面及模型用量。 | [N05最新决定](#q-012-n05-20261126)：选择优化49集合（228/239），以显式容量和独立规划白名单保留95%门槛，不污染默认8工具配置。当前独立25已实现（75/239），49仍缺24个实现，62完整需求覆盖239/239；实际试点工具面在B4另选，不把规划覆盖当准确率或自动上线。旧冻结、运行时Schema/语义/预算保持。 |

## T16 Q-002 样例与离线实现边界（2026-11-22）

- 等待 AgentArts API 样例。开始及实现后复查 `docs/agentarts_api_sample/` 均只有 README，没有 request.json、response.*、notes.md 或 Trace。按原 T16 前置规则完成第 1、2、4 项：JSONPath、可配置 JSON/SSE 客户端及模拟服务测试、评测端 parity/报表接入；不推测真实 API 字段。
- batch/probe/resume 与 Trace 适配仍待样例，未宣称完整批量运行或平台联调。成员 C 提供脱敏样例后再补具体映射和 batch 三类模拟 MCP 集成/真实验收；本轮仅可配置适配与回环假服务验证。
- parity 的 fallback 来自核验后的实际有效接受提交；超时率明确只统计最终网关 expired，API-only 超时来源尚无真实 batch 记录定义，保持 null。缺题保留计划分母；最终 attempt 的 DORA 工具数两侧都剔除 gateway/REPLAYED。详见 `codex_reports/T16.md`。
- Q-008 正式 test R-ref gate 以及既有 Q-001–Q-004 待人工安排保持；本轮未冻结/重冻，未执行真实 LLM/API/AgentArts/数据/GPU/Linux/公网。离线范围完成后由父验收继续 T17，不因样例缺失冒称真实闭环完成。

## T00 预检修正记录（2026-11-21）

以下为根据用户“先检查附件、查漏补缺”的请求完成的机械修正，不是对上表业务问题的代答：

- 提示词覆盖包缺少基础工程输入，已由同目录 `ddagent_codex_kit.zip` 补齐，并使用 ICT 版 AGENTS/T00–T18 覆盖旧版。
- `.gitignore` 的 `data/`、`eval/` 等规则误伤源码包，已限定为仓库根数据/产物目录。
- `dev` extra 包含 ruff 与 ICT 工具环境约定冲突，已移除；ruff 仍按 T00 装入 codex，所有 DORA 重叠依赖版本不变。
- 01 开头引用不存在的 `07_task_plan.md`，已修正为 `07_structure_and_tasks.md`，没有改变规格语义。

来源、检查范围、注意事项与执行方案见 `docs/codex_reports/T00_preflight.md`。Q-001–Q-004 保持待定；它们不阻塞 T00。

## T00 执行记录与非阻塞环境事项（2026-11-21）

- 用户追加的 `ddagent_codex_kit_v2.zip` 已通过 SHA-256/CRC 和逐文件核验。54 个输入文件与原合并输入一致，没有新增规格；没有重新覆盖工程。SHA-256：`85d45f9f0de28bf679cc54cf191655053374b29fa271cab830ee81cef8ef4e3f`。
- 将真实 YAML 配置的忽略规则扩展为 `/configs/*.yaml`，显式保留示例和人工维护的 `tool_contracts.overrides.yaml`，补上原规则遗漏的真实实验计划配置。源码 `data`、`eval` 包继续可提交。
- README 和 06 中 W 的环境安装示例机械替换为用户指定的 ict/codex 解释器；L 的环境约定、依赖锁、实验协议没有改变。
- T00 仅做轻量安装。DORA 子模块已锁定，但 DORA Python 包、torch、NVML 和真实 `paths.yaml` 尚未安装/配置；doctor 的 `ok=true` 只表示本任务的三类阻断条件未命中，不代表 GPU/感知环境就绪。
- `pip check` 返回 1：既有 `seaborn==0.13.2` 缺少 matplotlib。seaborn 不属于 ddagent 的直接依赖；本任务未删除既有包，也未为消除此提示提前安装完整 DORA。后续全量环境安装使用 DORA 锁定的 `matplotlib==3.10.8`，再运行 `pip check`。
- 83 项测试通过；保留了 anyio 4.13.0 与 pytest 9.2.0 的弃用告警，以及本机 `.pytest_cache` 的权限告警。默认临时目录的沙箱访问失败后，已通过标准审批在沙箱外完成同一套离线测试，未跳过或放宽断言。
- 没有新增阻塞 T00 的规格冲突；Q-001–Q-004 仍留待各自后续任务处理。实际命令、结果和脱敏 doctor JSON 见 `docs/codex_reports/T00.md`。

## T01 契约解释与验收记录（2026-11-21）

本轮没有新增必须由人决定的协议冲突；以下解释可由 01/02/03 消解，不修改 02 的字段。Q-001–Q-004 不阻塞 T01，仍保持待定。

- 02 开头要求每个顶层模型带 `schema_version: "1.0"`，而短示例常省略它：以默认值兼容解析，序列化时写出。ErrorObject 的 `subcode` 在 E-02 示例中省略，按可省略且 nullable 处理；Observation 各状态示例中省略的成员也可省略。其他明确列出的 nullable 字段不因此自动变成可省略。
- E-03/E-07/E-08/E-09 的 retryable“—”保存在 ErrorSpec 为 None，不擅自变成 false。E-04 的 retryable/source 依赖无 GSD 或框架混用场景；E-13 的 source 有 model/data 两种。`make_error` 对无单一默认值的参数要求显式传入；信息通常用 GuardEvent 表达，ErrorObject 本身仍要求 bool。调用方可以显式覆盖默认 retryable（03 §5.6 的改写即不适用重试）。
- 01 §5.1 允许无提交即过期/中止，因此 ReplayRecord.final、RunIndexLine 的 submitted_by/verdict 可以为 null；03 §1.1 允许 fallback evidence=null；03 §8 规定无 NVML 时资源字段为 null。02 §6.3 明确 AgentArts 只记可取得的 LLM 用量，因此允许部分 llm 字段省略。栅格专有字段可以在非栅格产物中省略。未把状态迁移、720 秒期限或 Guard 执行提前实现在 T01。
- 02 §2.1 的路径启发式严格保留扩展名长度 1–6 的原规则：裸 `bare.geojson`（7 个字符扩展名）本身不命中，带斜杠的 GeoJSON 路径命中；非法的 `@…` 引用交给严格句柄解析拒绝，不会静默回退成路径。
- 本机 Pydantic 2.12.5 默认将 Any 中的 NaN/Infinity 转成 null；契约配置保留其数值直到 canonical_json 明确拒绝。jsonschema 的可选 date-time 检查器未安装，测试以标准库日期解析补足格式语义检查；不增加依赖。全套 501 项通过、ruff 通过，两次独立 CLI 导出与 docs/schemas 的 13 份文件逐字节一致。既有 matplotlib 缺口、anyio 告警、GPU/真实路径/Linux 未验证状态未改变，详情见 T01 报告。

## T02 源码与输出协议差异（2026-11-21，Q-005 待人决定）

固定 DORA commit `0463254facde24302fa4fef360975f6d1f195eee` 的以下分支，与人工 overrides 把数值列入 value_outputs、03 §5.10 第 4 项要求其存在且非 null 的组合规则有差异：

- `ras.vectorize`：analysis.py L1594 描述面积可为 None；L1653 在没有有效 area_m2 时计算 total_area=None，L1655–L1661 返回 total_area_m2。省略可选 pixel_size_m 或空多边形时可发生；当前 Q1 将拒绝该数值，即使 vector_path/count 正常。
- `vec.intersect`：analysis.py L2083、L2111 在空交集且 pixel_size_m=None 时返回 intersection_area_m2=None；L2144、L2152 在面积无法推导时也可返回 None。当前 Q1 的有效空例外只允许 null 路径，没有明确允许 null 面积。
- `vec.buffer`：analysis.py L2386–L2388 的空输入分支返回 buffer_path=None 与 empty_input note，却省略 value_outputs 中的 distance_input_m（仅正常分支 L2415 写出）。当前 Q1 即使承认有效空，仍会因数值键缺失拒绝。

T02 已暂停对此处的语义修订：未新增 nullable 字段、未删 value_outputs、未改变 03 或 overrides，也未在导出器中推测修复。原样导出仍准确；是否维持严格拒绝或定义条件性输出要求，由人确认后另行修改，后续 Guard 实现不得静默猜测。Q-001–Q-004 继续原样待定。

## T07 执行记录（2026-11-21）

- Q-003 保持未决；本轮仅完成随机回环端口、FakeBridge 合成联调与可配置部署模板，没有选择区域、域名或证书，没有部署云资源。
- Q-004/Q-005/Q-006 保持未决；Q-005 涉及的完整 Post-Guard 可空/缺失数值语义留给后续任务。T07 按交接的明确要求只检查 stub/error，error 键存在即失败（包括空字符串），不据此修改冻结契约。
- Q-007 的既有用户授权继续有效，未改 T06 的精确解包。
- 启动自检区分拒绝根的配置引用（data_full/gold_root）与实际运行路径；不打开前两者，eval_root 只供离线评测。真实网关在新进程验证禁止导入 eval/data.gold，未删除 sys.modules 项。
- T07 close 不伪造尚属 T10 的 ReplayRecord；答案/证据接口明确未实现，未把工具链成功称为 GPU 或 AgentArts 验收。详见 docs/codex_reports/T07.md。本轮没有新增需人裁定的协议问题。

## T08 决定与实现边界（2026-11-21）

- Q-005 的用户授权已传入 T08：三处精确条件例外，见 03 §5.10.1、overrides 的
  output_exceptions 与真实固定 CPU 源码对照回归。T02 上文是历史暂停记录，不再是未决。
  额外源码核验发现非空 ras.vectorize 在缺 GSD 时 area_m2 属性实际写 0，故不能因缺
  GSD 放行 null；只有验证为空的筛选结果允许 null total_area_m2。未修改 DORA、未补 0。
- 为维持 T01 Artifact.path 必填及可追溯性，有效空 buffer 的 null 路径对应一个网关
  明确标注来源的空 FC；DORA raw_output/公开 result 仍保留原 null，数值仍保持缺失。
- checkpoint 两个文件名在 T07 基线契约中已存在；本轮只读固定 MODEL_ZOO 再核对、
  重导出并实用实际 SHA，不导入 perception/torch。无 checkpoint 时关闭缓存，不虚构 SHA。
- 父验收进一步发现旧半目录恢复遗漏 run index 的已提交证据；新增索引核查并回归，
  有提交证据的缺失状态明确报损坏，不隔离、不复用 attempt。原失败证据保留。
- T08 最终独立审查的两项 P2 已按失败回归修复：Q-005 混合几何规范化与二次写盘失败
  的未完成输出事务恢复。审查与原探针保留，修复后 W 默认 880 项、DORA 61 项通过；
  详细范围与最终日志见 T08 报告。这些是原 T08 真实性/恢复要求的修复，没有扩展到 T09。
- Q-001–Q-004 不阻塞本轮离线功能；Q-006 按用户决定留至 T15，Q-007 精确解包继续有效。
  T08 不实现 T09 P2–P8/T10 A1–A3，不修改核心 Schema/Observation、错误码、runtime prompts、
  profiles/group_profiles/budgets 或旧预登记，不执行 GPU/Linux/AgentArts 或真实实验。

## T09 实现解释与边界（2026-11-22）

- 没有新增需人决定的协议冲突。P1 的必填性先于 P6：必填 GSD 缺失仍为 E-01；可选
  GSD 缺失才由 P6 补齐。Observation.notes 保持冻结 GuardEvent 列表，英文说明写 message。
- replay.allow_raw_paths 还需要内部 Executor 的显式构造能力；公开 HTTP/admin 通过
  RGOLD/replay profile 或配置映射不能启用任意路径访问。真实 MCP 回环已覆盖拒绝。
- T08 栅格回退 Q4 与缺 GSD 的 Q-005 场景在明确 base/shadow 路径保持原检查；bind/full
  不放宽 P4/P6。当前输入的 frame/GSD 会在缓存命中后重新推导，shadow 不作参数改写。
- 合成正确回放链 zero-shadow 已覆盖；真实开发集门槛仍留 T13，未运行真实任务/GPU/
  Linux/AgentArts。Q-001–Q-004、T15 前置 Q-006 与 Q-005/Q-007 已定授权均保持原安排。

## T10 实现解释与边界（2026-11-22）

- 本轮没有新增需人裁定的协议冲突。task_open 按 03 §3.2/T10 的明确入口要求作为
  无旧 session 的唯一开会话工具，其余工具仍要求 session。fallback 的 shadow 违规
  标记 accepted_unverified；G0/G1/G2 的 agent shadow 提交恒 accepted，原答案不改。
- 可空的环境/LLM 字段拿不到写 null；冻结 Schema 中的必填哈希、patch 身份不能
  伪造，采集失败时不签发成功证据。实现不导入 torch、不初始化 CUDA、不安装 GPU 栈。
- 证据的内部签名 URL 在不可信内容脱敏后生成；连续失败的恢复证据目录逐事务登记。
  这些为私有持久化/展示细节，不修改冻结核心 Schema、错误码或实验协议。
- 真实开发集/GPU/Linux/AgentArts/公网尚未验证。Q-001–Q-004 仍待对应任务；Q-006
  保留旧登记/旧结果并另建版本的机制维持 T15 前安排，Q-005/Q-007 授权不扩展。

## T11 验证解释与边界（2026-11-22）

- 无新增需人决定的规格冲突。E09按01 §5.2/02 §5.3/03 §7的REPLAYED、executed=false、
  idempotent_of及原Observation逐字节重放验证信息语义，不造幂等检查号、不借用Q5、不改原记录。
- G1/G2的AnswerGuard均shadow；另用G3验证enforce。答案工具保持T10契约的status=ok，
  用result.verdict表达rejected/accepted_unverified，错误码核对持久化ToolCallRecord/SubmitRecord事件。
- 断连已受理调用按既有shield完成原子提交，之后无pending且锁释放、会话继续；不误断言必须取消。
- L未运行：父预检确认现有WSL只有Python3.10且缺依赖、Docker无项目环境。本轮不安装环境，
  Windows结果不冒充Linux结果；人用命令与全部测试范围见docs/codex_reports/T11.md。
- 本轮只新增离线测试与测试专用故障服务，不增加生产HTTP故障入口；冻结协议、DORA与既有
  Q005/Q006/Q007决定保持。真实数据/GPU/AgentArts/公网/实验/冻结仍留用户。

## T12 执行范围记录（2026-11-22）

- Q-001 未决，只暂停真实主 LLM 联调；本轮使用 ScriptedLLM 与本地回环假 OpenAI，不选择真实端点、模型或单价。
- W 缺 langgraph，DORA runner 不能完整导入。固定原源码三个解析纯函数通过 AST 原样提取执行的一致性测试；不安装依赖，不将其报告为完整 runner 验证。详见 codex_reports/T12.md。
- 没有新增需用户裁定的规格冲突。expired 未关闭用量回填、CLI 路由/失败退出码、已知凭据出站脱敏均属按既有规格修复；不改 runtime 模板/冻结 Schema/Observation/分组预算，不触碰旧已关闭结果。Q-005/Q-007 保持，Q-006 仍安排 T15 前。

## T13 Q004 诊断与执行边界（2026-11-22）

- 真实金标准未读取，Q004 仍未决。dev-only 命令比较包含 loop/reduce 包装的前序计数和展开后计数；合成数据只验证机制，不代表真实编号。两个解释均失败或 producer/key 不同均阻断；同一 producer/key 可记 equivalent。test 不选择编号，必须复核已有 dev 诊断身份。
- 固定 DORA evaluation.py L663–686 描述“包装后跟已展开调用”；仅嵌套和此展开形态均有合成覆盖。若嵌套体又跟着无法与展开表示区分的调用，诊断 structural_ambiguity，不双跑、不按工具/参数全局去重。真实 dev 出现此情况时，将诊断关联 Q004 再由人核实；只暂停依赖该真实解释的步骤。
- R-gold 只在评测进程构造内部 replay capability，拥有独立 runs/scratch、共享感知 cache，bridge 根仅 data_public。公开 HTTP/admin 不获得原始路径/gold 或阶段 1 豁免。replay.answer=off 保持；A 零计数不能解释为已运行 A 检查。
- 真实 dev shadow=0 上线门槛、真实预热和真实 G0 均未运行。Q001–Q003、T15 前置 Q006 与已定 Q005/Q007 安排不变；没有新增需人决定的协议冲突。实现、合成证据及人用命令见 codex_reports/T13.md。

## T14 评测解释与执行边界（2026-11-22）

- 没有新增需用户裁定的规格冲突。官方轨迹保留 FAILED/REJECTED，与严格 resolved 的 executed_or_cached 过滤分开；缓存无 resolved_args 合法。最终 attempt 用数字排序，旧 attempts 不改动。
- Q004 继续复用 T13 的解析/诊断及 dev 身份核验；真实数据未读取，合成结果不决定真实编号。包装与后续展开重复表示仍阻断，不全局去重。
- 证据、A2 完成率与无依据断言各按 04 定义统计，空分母为 null，非 null 但类型非法的数值字段仍计入分母。scalar_dict 拒答按预期叶节点，整体 null 的 reason 传播；其他结构化字段整体计数。运行中的 replay.answer=off 不变，离线 AnswerGuard 诊断不宣称开启过运行检查。
- taxonomy 的参考逐字段比较调用固定官方函数、不改容差。固定 score_scalar(None,None)=1，双方对原 gold 字段得 0 且互相比为 1 时按 04§7 的 perception 条件归因，报告同时保留两侧原分与匹配分，不将 R-gold 当完美答案。
- 相同 run ID 的转换选择/source/split 改变明确拒绝，避免官方刷新前后使用不同分母；缺题保留并继承可核实的单组身份，无法核实组身份时显式 unknown。
- 真实 LLM/API/GPU/数据/Linux/AgentArts/公网/实验/冻结未执行。Q001–Q004 外部未知、Q005/Q007 已定例外、T15 前置 Q006 的版本化机制安排不变。实际结果、人用命令见 codex_reports/T14.md。

## T15 版本化、编排与统计边界（2026-11-22）

- Q006 已按用户决定实现版本化机制：保留父登记/旧结果原字节，以新登记审计记录失效/需重跑。阶段 1、题集、种子和公开清单完全沿用，不重新采样；原 AGENTS/05 的原地重冻歧义以该明确决定消解。只运行临时合成 Git 正反例和失败恢复，没有改动真实登记。
- 登记版本贯穿计划、admin、Runner、私有结果、证据/replay 及离线评测。转换/官方分/strict 通过稳定输入摘要关联，报表拒绝把旧 a1 评分与新 a2 replay、同 attempt 变化或被改写的 R-ref 数据混合。
- 正式 test 固定三次重复；dev 可取一次（T18 两题演练）或三次，一次不生成 stable/pass³/F。统计按题和事件聚类，缺失计零且保留来源，不把重复当独立样本。空严格分母保持 null，未确认的零价格不用于宣称成本更低。
- §9.6 只对有完备证据的量化条件自动判定；每道净增题保留对应成功 G2 的 guard 记录。定性收益来源、“几乎全部感知”“频繁 OOM”与缺数据条件显示 PENDING_MANUAL，并留签字，不自造阈值。
- Q008 是固定 runner 的实质公平性缺口，仅暂停正式真实 R-ref；Q001–Q004 保持未决，不阻塞离线机制。Rgold 仍 replay.answer=off，离线指标不等于运行过 A 检查。没有执行真实数据、LLM/API、GPU、Linux、AgentArts、公网、正式实验或真实冻结。
- T15 父验收 P2 修复：报表逐 attempt 核实际 Session/replay/strict 的 group/client 与计划一致。本地 G0–G3 实际均 local_runner，AA-G3 使用冻结枚举 agentarts_batch，RGOLD 为 rgold；不新增枚举。缺题 unknown 仅在报告副本按计划归组并保留分母。无新增规格冲突，原提交保留，另交修复提交；详见 T15 报告。

## N02 正式渠道与现有入口（2026-11-24）

Q002 的正式渠道错误、真实 IAM 样例和 Trace 仍待核实。Q003 的本轮临时入口申请返回 HTTP 429，本地 24 工具回环实测通过，现有候选子域的公共 DNS 查询为 NXDOMAIN。未发现需要租 GPU 的证据。最近距离连接线坐标系及道路类别的工程约束见[本批报告](codex_reports/N02_quick_tunnel_and_measurements.md)。

## N03 固定入口与发布诊断（2026-11-25）

**当前待核实**　华为云正式网页版本 `1795611007134` 在 `2026-11-25T12:53:22.286Z` 的请求已通过网关鉴权并建立 MCP 传输，随后网页显示“系统出现故障或错误，请重新输入。”。此时间段的 `tools/list` 与 `tools/call` 均为 0。控制台安装同一资产能列工具，较早的 strict 失败也曾列工具 1 次。需平台侧请求标识与 Trace 解释两种表现。步骤 1–3 已完成，步骤 4–6 与正式演示按首次失败规则停止。最新公网关停已从外部确认。[逐次记录](../../prep/N03/publish_bisect.json)

### 10:55 UTC 之前的历史记录

接续更新：用户明确批准继续、60分钟公网窗口与仅限现有体验额度的独立运行时。12工具的 `check_public.json` 已于 `2026-11-25T10:05:03.541Z` 全部通过，最小meta compat/strict的公网协议与远端Schema也均通过。公开资源目录的服务用户读取权限已修复，清单/隔离/Guard保留；过程与ACL备份见报告。网关/隧道于 `2026-11-25T10:52:40.129530+00:00` 关闭，外侧healthz已核实530/1033、不再成功。

平台新增对照：已有模型＋Echo草稿成功6.90秒；只换模型、独立运行时完整部署、解除所有MCP绑定以及从控制台按钮访问，正式网页均返回同一数字码。无MCP版本 `1795603003788` 的失败使当前问题不能归因于项目Schema或工具数。新运行时 `n03-mcp-bisect` IAM保持，额外收费观测项未启用；原运行时不改，测试页最终当前租户/每日0次。后续缺证为这个无MCP正式版本的详细响应/请求标识和通用平台校验原因。未发送工单；正式步骤2/3、4–6和Santa Rosa闭环未通过，不能称N03完成。下述未开窗/首次失败段为此前历史，最新状态以接续报告和私有最终关窗记录为准。

用户已完成新域名的Cloudflare登录、dda-mcp创建和DNS绑定；本地config.yml、ingress validate和admin匹配404已核。公网只在用户批准的时间窗口运行，目前未开窗。用户完成AgentArts登录后，已通过指定的ChatGPT Edge扩展创建独立测试应用，仅绑定公共Echo的 `echo`，实际网页版本 `n03_s1_echo_20261125` / `1795596309566`。统一不调用工具请求只发送1次，页面返回 `AgentArts.11010304`，已停止步骤2–6和正式Santa Rosa闭环。新测试网页首次发布直接采用默认所有租户/100次；请求前已收紧为当前租户/1次，结束后归零。原正式应用未改。

下一项缺证是该数字码的详细响应/Trace、正式运行时实际加载的MCP定义与上游访问结果；已查官方错误表相关章节未检出精确映射，不能直接称它是历史 `Plugin parameter validation failed`，也不能归因于本项目nullable/Any/工具数。公共端点实际有4个工具，平台选择器仅选echo；发现探针的 `ok:false` 来自旧“总数应为1”断言，实际发现成功。失败后的无凭据SDK发现复核也成功，但不证明失败瞬间的平台访问状态。Echo访问日志未知，未记作0。截图与单次请求在工作区 `prep/N03/step1_formal_error.jpg`、`formal_web_result.json`、`publish_bisect.json`。用户确认后再继续正式诊断，不追加调用。

Santa Rosa原生光学链热调用全部低于80秒且accepted；SAR因没有获批匹配输入未测。Q002/Q003的最终闭环仍需公网检查/正式渠道证据，见[手册](26_publish_bisect.md)与[N03报告](codex_reports/N03.md)。

已实证最小meta工具在strict/compat下Schema相同，原步骤2/3不能独立识别nullable/Any/pattern兼容性。保留用户表格顺序，若仍需字段归因，记录实际Schema不同且工具数量不变的配对为下一条待用户确认的证据；不增加正式网页请求或据此猜测根因。
