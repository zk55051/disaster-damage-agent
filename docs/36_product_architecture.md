# 案例提问如何成为可复查的报告

N14c 结束后，既有实例 `n03-mcp-bisect` 已恢复为 N13 方案 A。实际模型为「灾损核查-接入验证」，挂载 N03 工具与 N10 知识库，报告工作流卡为零。网页同步到最新回退版本 `1796202125946`，限当前租户，每日限额 0。[回退配置、渠道与实例](../../prep/N14/D/n14c-window/cloud-rollback-and-channel.json)

N14c 在移除报告工作流的 v4 单智能体配置下完成了五次正式网页请求。五次均有独立网关会话，从开案、热分割、七项统计走到受理。前四次网页显示七项和本次报告链接，第五次仅显示系统错误。该题的受理记录比首次观察到网页错误早 61.143 秒。平台分享页缺同题父调用链，网页错误发生的具体环节仍待定位。[正式网页和每层时间](codex_reports/N14.md#n14c--正式网页与辅助检查) · [第五题账本](../../prep/N14/D/n14c-window/R01c-terminal-gateway-audit.json)

```mermaid
flowchart LR
    subgraph platform["AgentArts 测试应用"]
        chat["正式网页 · 案例编号与提问"]
        agent["当前 N13 方案 A · 单智能体 v4 与五项 MCP 工具"]
        model["已恢复 N13 方案 A · 外接 DeepSeek"]
        candidate["本窗曾试测 · 华为云 MaaS DeepSeek-V4.1-Flash-1017"]
        flow["N14 标准报告工作流 · 已发布资产"]
        kb["六篇产品文档"]
        kb -->|方法与局限| agent
        chat --> agent
        model -->|当前模型| agent
        candidate -.->|N14 试测时启用，深度思考关闭| agent
        agent -.->|N14 试测时挂载，正式路由未证实| flow
    end
    subgraph workstation["研判工作站"]
        upload["本机上传 · 灾前图、灾后图、GSD"]
        registry["独立案例登记表与校验后的影像"]
        gateway["MCP 网关 · 产品 DEMO / base"]
        gpu["本机 GPU · DORA 损毁分割"]
        stats["掩膜矢量化与分类面积统计"]
        ledger["本次会话的持久化账本与产物"]
        report["本机 HTTP 报告 · 三图、分级、步骤引用"]
        review["复核记录 · 本机逐区追加判定"]
        snapshot["复核后统计 · 版本与覆盖率"]
        accuracy["精度汇总 · SHA 校验"]
        files["PDF、整页截图、掩膜、矢量与统计回执"]
        ledger -->|原始要素与掩膜| review
        review --> snapshot --> report
        accuracy --> report
        health["双期影像体检 · 分辨率、外观、疑似云雾"]
        confidence["离线补算 · 固定 DORA 四类概率"]
        upload --> health -->|绿灯或黄灯| registry
        health -->|红灯| refusal["拒绝登记并给出原因"]
        registry --> confidence
        confidence -->|绑定输入、权重和代码的本案旁挂| report
        registry --> gateway
        gateway --> gpu --> stats
        gpu --> ledger
        stats --> ledger
        gateway -->|提交结果| ledger
        ledger --> report --> files
    end
    agent -->|授权窗口内调用| gateway
    gateway -->|工具回执和报告地址| agent
    flow -.->|控制台实测完成开案、分割、七项统计和提交| gateway
    gateway -.->|两案均提交受理，控制台收到本次报告链接| flow
```

登记网页和命令行共用体检判定。参考统计来自开发事件的双期光学影像。计算偏离时，同一瓦片的两期影像都从参考集中留出。报告按原案例身份读取独立体检记录和七项统计。单独的 CPU 补算命令载入模型，保存每个像元的最大类及其概率。报告 GET 将最大类与本次原生掩膜逐像元核对，再按原始矢量要素计算区域平均概率。打印视图、截图和 PDF 同时绑定体检、区域可信度、统计回执与复核快照。[N17 协议](../prompts/codex/N17_trust_check_and_region_confidence.md) · [可信度体检怎么看](kb/可信度体检怎么看.md)

实线表示 N13 方案 A 与研判工作站的处理流程，虚线标出 N14 首次试测的模型和技能。MaaS 模型通过本机七题后，应用版本 `v20261201165757` 曾部署到既有实例 `n03-mcp-bisect`，网页渠道从 `1796110138667` 升至 `1796162347503`。正式网页第二题报错后已从历史卡恢复 N13 方案 A。关窗时渠道实读 `1796163242822`、限额 0、当前租户，正式应用的技能列表已移除 N14 工作流。[N14 部署核对](../../prep/N14/D/area-retest/deployment-and-web-channel.json) · [历史卡回退及最终渠道](../../prep/N14/D/area-retest/rollback-and-channel-closed.json)

草稿重载后有 27 个节点、46 条边。主路径 22 个节点，含十次 MCP 调用和十个代码节点。五类异常出口均通往结束，成功出口指定回复本次报告正文。技能描述限定一个已登记案例的完整报告。工作流版本 `v20261201165507` 已发布，试测时曾在既有应用的技能列表读回。前一窗口的 Florence 复测的三个矢量化节点使用独立资产，四个面积节点收到的请求都遗漏分类，汇总代码因拿不到四个独立的面积步骤而未能交付报告。本轮改绑后，两案均在控制台完成七项统计并交付各自的报告链接。另在正式网页两题均观察到正文进度。Santa Rosa 最终数字和链接正确，整段文字与冻结工作流渲染结果不同；Florence 网页报错，只在后台受理。平台未提供足以确认实际路由的逐节点追踪。[草稿重接读回](../../prep/N14/D/window-retest/draft-readback.json) · [离线汇总回放](../../prep/N14/D/window-retest/aggregate-replay.json) · [网页验收协议](platform_eval/n14_protocol.md)

上窗产品网关为每个案例保存各自的 executor 和 bridge，同时只启用一个案例的服务组。切案时先停止旧组，再依次启动新组的 perception、analysis 和 calculate。两案控制台的提交均完整保留冻结汇总的七项测量原值。两案正式网关各收到一次提交，均多出非空的 `answer.model_summary`，面积值也已按两位小数舍入。这些记录排除了冻结汇总原样直传的解释。确认技能是否执行、正式提交由哪个环节构造，仍需同次平台调用记录标明调用方和技能起止。[服务启动顺序](../src/ddagent/dora_bridge/stdio_bridge.py) · [四次提交逐字段核对](../../prep/N14/D/cold-start-review/route-comparison.json)

N14b 的产品网关支持同时保留最近使用的两个案例服务组，两个案例之间仍串行执行工具。每案有独立的影像根、临时目录、会话、句柄和账本。第三个案例需要原生服务时，先停止最久未使用的组。固定 DORA 在分割后将模型移回 CPU，复用收益来自原生进程和已载入主存的模型。产品提示词 v5 把完整报告交给工作流，并要求原样返回技能正文。正式路由是否生效，逐题用同次平台调用链和后端提交核对。[网关驻留与淘汰](../src/ddagent/product/runtime.py) · [容量与分段计时](../../prep/N14/D/n14b-local/capacity-20261202T015215Z/result.json) · [产品 v5](../prompts/product/agentarts_n14_v5.txt)

本次应用预检确认了从 v5 到「生成标准灾损报告」的技能选择，调用携带本次 Florence 案例编号。网关未形成开案或提交记录。同期唯一的 `initialize=401` 缺少可归属该技能的请求标识，技能内部到网关的具体失败位置仍未知。[模型节点及技能调用](../../prep/N14/D/n14b-window/trace-previewR02.json) · [同期网关传输](../../prep/N14/D/n14b-window/previewR02-post-send-http-0401.json)

关窗时应用草稿已还原至 N13 方案 A 的提示词、模型和技能。既有实例状态正常，正式网页沿用已发布版本 `1796163242822`。本机隧道、网关及两组原生服务均已回收。[云端回退及正式版本](../../prep/N14/D/n14b-window/cloud-rollback-and-channel.json) · [本机回收核验](../../prep/N14/D/n14b-window/local-close-verification.json)

N14c 草稿的成功路径将「生成正文」节点的 `report_text` 同时绑定到结束节点的输入 `result` 和字符串输出 `report_text`。指定回复模板继续使用 `{{result}}`。按平台说明，输出参数组成供调用方读取的 JSON，直接绑定工作流的单智能体会用模型总结。开案、分割、统计、提交、返回五个异常出口各抛出阶段错误并中断当前分支，这五条路径此前没有生成成功正文。草稿保存时尚未发布，父应用能否收到正文或阶段错误文案仍待同次运行取证。[结束节点草稿与异常出口](../../prep/N14/D/n14c-offline/draft-end-output.json) · [平台结束节点说明](https://support.huaweicloud.com/lowcode-agentarts/end_node.html)

N14c 随后将五个抛错出口换成代码节点，分别返回固定的阶段文案。重开草稿后共 28 个节点、47 条边，其中 20 条异常边分入这五个出口。「生成正文」和五个出口各提供一个字符串，变量聚合组 `Group1` 取首个非空值。结束节点输入 `result` 与输出 `report_text` 均引用实际字段 `变量聚合.group1`，指定回复仍用 `{{result}}`。两案成功回放保留正文与原链接。该次验证没有发起云工作流运行。[节点与绑定](../../prep/N14/D/n14c-offline/terminal-tenant-readback.json) · [实际脚本离线验证](../../prep/N14/D/n14c-offline/terminal-tenant-verification.json)

正式开窗后，租户草稿中十个 MCP 节点的三处 N03 和七处 N14 资产、七个统计节点共 28 处入参均获确认。Florence 从开案走到损毁分割时，该 MCP 节点触发 80.0 秒超时。结束节点的 `report_text` 和 `responseContent` 均输出分割阶段失败文案。正式试测因此采用路线二。06:23 UTC 同步的渠道版本 `1796192288611` 由 MaaS DeepSeek-V4.1-Flash-1017 配合 v4 提示词直接调用 N03，保留知识库，应用中已移除报告工作流技能。[十节点绑定](../../prep/N14/D/n14c-window/canvas-gate1-confirmed.json) · [结束节点双输出](../../prep/N14/D/n14c-window/canvasR02-end-details.json) · [部署与渠道](../../prep/N14/D/n14c-window/route-selection.json)

网关用 `X-DDA-Tool-View` 为工作流专用资产 `N14-Workflow-MCP` 提供单独的工具发现描述。五项工具中有两个可选字段在默认描述中使用「具体类型或 null」。本轮离线读回的工作流描述将 `ras_vectorize.pixel_size_m` 列为 number、`ras_area.classes` 列为整数数组。两字段均可省略，默认描述的 6,162 字节与旧窗快照完全一致。本轮改绑窗口在同步前已从七个统计节点读回全部 28 处引用。三个矢量化节点使用专用资产，四个面积节点均使用 `N03-Project-MCP`。控制台同步专用资产首次收到 401，同窗交接凭据后工具发现成功。四个面积节点已从 N03 画布节点换为 N14 节点，原 N03 资产保留。重新打开草稿后共 27 个节点、46 条边；四个面积面板的 classes 下拉均显示可选 `Array<Integer>`。三个矢量化和四个面积节点的 28 处输入、四个面积节点的 12 条关联边和 14 项下游引用均已重新读回。[五工具默认描述](../../prep/N14/D/window-retest/tool-definitions.json) · [本轮工作流专用描述及逐字节核对](../../prep/N14/D/area-retest/offline-discovery.json) · [同步前七个节点的资产及绑定](../../prep/N14/D/area-retest/pre-sync-bindings.json) · [重载后逐项回执](../../prep/N14/D/area-retest/post-sync-draft-readback.json)

正式网页负责提问与工具编排。原始影像、GPU 推理、账本和报告服务位于研判工作站，报告通过该工作站的回环 HTTP 地址打开。阶段 C 的本机对话直接接入同一产品网关。[实现与验收记录](codex_reports/N08.md)

工作站的独立核对脚本读取正式网页原答、同次工具回执和可核实的引用证据。平台免费评测额度为 0/0。正式网页已发基线 16 题、回归 4 题；网页未给出可绑定知识回答的切片，该项保留缺失。[产品问答核对](40_platform_eval_results.md)

分割精度的独立离线评测生成已提交的精度汇总。报告服务校验汇总 SHA，在本机读取本案原件及复核记录，按同一版本导出网页和 PDF。Agent 对话继续使用原先的工具契约。演示影像来自开发集 xBD 数据，用于展示流程，未验证跨域精度。[实测范围与局限](38_seg_accuracy_results.md)
