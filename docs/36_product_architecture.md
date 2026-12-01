# 案例提问如何成为可复查的报告

```mermaid
flowchart LR
    subgraph platform["AgentArts 测试应用"]
        chat["正式网页 · 案例编号与提问"]
        agent["N13 已发布 · 单智能体 v4 与五项 MCP 工具"]
        model["外接 DeepSeek · 本机模型 ID 为 deepseek-flash"]
        candidate["N14 本机验收通过 · 华为云 MaaS DeepSeek-V4.1-Flash-1017"]
        flow["N14 标准报告工作流 · 租户开发草稿"]
        kb["六篇产品文档"]
        kb -->|方法与局限| agent
        chat --> agent
        model --> agent
        candidate -.->|阶段 D 核鉴权并发布后切换| agent
        agent -.->|工作流发布并挂载后，按完整报告意图选择技能| flow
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
        upload --> registry
        registry --> gateway
        gateway --> gpu --> stats
        gpu --> ledger
        stats --> ledger
        gateway -->|提交结果| ledger
        ledger --> report --> files
    end
    agent -->|授权窗口内调用| gateway
    gateway -->|工具回执和报告地址| agent
    flow -.->|开案、分割、三次矢量化、四次面积、提交| gateway
    gateway -.->|本次报告地址与七项步骤| flow
```

实线标示最近已核验的正式版本及工作站处理流程。N14 已在租户创建任务型开发草稿，重载后整幅画布共 27 个节点、46 条连线。主路径含 22 个节点、21 条连线，包括十次 MCP 调用和十个代码节点。五类异常出口均连至结束，成功出口指定回复本次报告正文，虚线表示仍待发布验收的连接。七次统计与提交间由确定性代码汇总七项值和实际步骤。租户草稿的技能描述已限定单个已登记案例的完整报告，实际挂载和发布路由待验。中途消息能否送达网页、数字和链接能否原样返回均待现场验证。MaaS 的 DeepSeek-V4.1-Flash-1017 已通过本机七题，阶段 D 选择该型号。图中的外接 DeepSeek 为当前已验证的正式实例配置。[N14 阶段记录](codex_reports/N14.md) · [草稿节点与连线](../../prep/N14/C/tenant_draft_readback.json) · [汇总代码实测](../../prep/N14/C/aggregate_replay.json) · [租户核实](../../prep/N14/B/official_research.md) · [正式网页协议](platform_eval/n14_protocol.md)

正式网页负责提问与工具编排。原始影像、GPU 推理、账本和报告服务位于研判工作站，报告通过该工作站的回环 HTTP 地址打开。阶段 C 的本机对话直接接入同一产品网关。[实现与验收记录](codex_reports/N08.md)

工作站的独立核对脚本读取正式网页原答、同次工具回执和可核实的引用证据。平台免费评测额度为 0/0。正式网页已发基线 16 题、回归 4 题；网页未给出可绑定知识回答的切片，该项保留缺失。[产品问答核对](40_platform_eval_results.md)

分割精度的独立离线评测生成已提交的精度汇总。报告服务校验汇总 SHA，在本机读取本案原件及复核记录，按同一版本导出网页和 PDF。Agent 对话继续使用原先的工具契约。演示影像来自开发集 xBD 数据，用于展示流程，未验证跨域精度。[实测范围与局限](38_seg_accuracy_results.md)
