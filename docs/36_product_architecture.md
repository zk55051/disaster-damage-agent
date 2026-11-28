# 案例提问如何成为可复查的报告

```mermaid
flowchart LR
    subgraph platform["AgentArts 测试应用"]
        chat["正式网页 · 案例编号与提问"]
        agent["产品提示词与五项 MCP 工具"]
        chat --> agent
    end
    subgraph workstation["研判工作站"]
        upload["本机上传 · 灾前图、灾后图、GSD"]
        registry["独立案例登记表与校验后的影像"]
        gateway["MCP 网关 · 产品 DEMO / base"]
        gpu["本机 GPU · DORA 损毁分割"]
        stats["掩膜矢量化与分类面积统计"]
        ledger["本次会话的持久化账本与产物"]
        report["本机 HTTP 报告 · 三图、分级、步骤引用"]
        files["PDF、整页截图、掩膜、矢量与统计回执"]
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
```

正式网页负责提问与工具编排。原始影像、GPU 推理、账本和报告服务位于研判工作站，报告通过该工作站的回环 HTTP 地址打开。阶段 C 的本机对话直接接入同一产品网关。[实现与验收记录](codex_reports/N08.md)

演示影像来自开发集 xBD 数据，用于展示流程，未验证跨域精度。
