# N02 云端完整品交接

记录日期为 2026-11-24（America/New_York），准备时点为 `2026-11-24T15:22:59Z`。用户要求更新相关文档、规划方案，并新开 GPT-6 Astra / xhigh 持续执行。用户明确要求完整品在云端运行，拒绝租用 AutoDL，并再次强调完整品目标。

## 1. 本次更新

新增 [25 云端实施方案](../25_cloud_product_delivery.md)，更新 [23 交付验收](../23_complete_product_delivery.md)与 [执行提示](../../prompts/codex/N02_complete_product.md)。方案把已有资源核实、目标架构兼容、原生推理、持久化、正式 AgentArts 闭环及研发电脑服务关闭后的云端新任务验证按依赖排序。所有约定工具、数据和原公平实验继续纳入完整品验收。

README、20 当前状态、09 下一步、10 费用路线及 OPEN_QUESTIONS 的当前入口已同步。00、01、06 增补最新产品部署条件及到 25 的引用，便于同时理解原研究环境与新产品交付要求。

原方案的类型化证据账本、Pre/Post/Answer 三道检查、参数来源与修正、数值回执关联构成产品展示重点，实际研究收益依原实验数据评定。CPU 托管是须实测的部署候选。当前账号是否具备足够云资源、镜像构建条件和持久化额度仍待执行者核查。

## 2. 交接起点

- 代码 HEAD 为 `77889f6781285c43fd32731f2cbcdd46c4fe5593`，分支 `task/N02-agentarts-real-chain-preparation`。
- 历史 W 完整回归为 1987 passed、2 deselected，含 168 项固定 DORA CPU 用例。相应实现批次见 [报告](N02_quick_tunnel_and_measurements.md)。
- 已有 25 工具开发契约，名称齐备覆盖 75/239。固定候选、49→62 工具及正式业务/研究目标仍按 15 验收。
- 正式应用最近核实为 single_open、当前租户、每日额度 0。四/单工具版本测试时地址离线，具体参数错误仍未定位。现有模型 Key 已填写，合法 IAM 调用样例和 Trace 仍待获取。
- Santa Rosa 已获批用于开发演示和暴露登记，真实本机链及证据展示已多次通过。云端新推理和独立在线运行尚未验收。

接手时以下三份实现文件已有未提交修改，内容涉及参数来源、拒收/修正记录和结果证据呈现。本次仅更新文档，未重新测试这些实现，历史回归成绩不覆盖它们。后续执行者先审查差异与定向测试，再接续实现。

|文件|本次接手 SHA-256|
|---|---|
|`src/ddagent/gateway/evidence.py`|`a2eaa0192e61199f8164ec901083cbd8b46cd396dcb776e29987c80089e7299a`|
|`src/ddagent/gateway/templates/evidence.html.j2`|`f11951bdc1c21b1818400f6e92c108dfe866a444747d7ab06f27989879664dbe`|
|`tests/integration/test_evidence.py`|`0e436dbe4bb1c3570e399f96f07fa096a3d36ecfd27bd4fdfd5bf74994570e3c`|

## 3. 文档依据与待实测条件

官方运行时说明要求 ARM64 镜像，并说明临时沙箱回收的磁盘影响。部署前须核目标依赖、持久化和资源限制。当前产品可选择的实际规格以用户账号控制台为准。[运行时概述](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_029.html)

官方 MCP 部署示例使用无状态传输。项目现有任务状态、幂等与原生服务目录需要适配和恢复实测。旧 x86 本机结果不能替代目标云环境验收。[MCP 部署说明](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_127.html)

运行时 API 支持 debug/published 两种调用模式、IAM 认证要求和请求标识。下一批在有效云端入口上用实际请求定位正式失败，保存脱敏样例驱动适配。[运行时调用](https://support.huaweicloud.com/api-agentarts/InvokeRuntime.html)

官方网页分享链接有有效期，运行时资源按使用计量。最终交付需记录真实访问方式、期限、配额与费用。控制台额度尚未代核，云端 CPU 推理尚未验证。[网页发布](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0032.html) · [计费项](https://support.huaweicloud.com/price-agentarts/agentarts_08_0003.html)

## 4. 本次验证与执行交接

本次检查通过，12 份相关文档的本地相对链接全部存在，执行提示包含指定模型、AutoDL 约束、独立云端验收和全工具/研究范围。Git diff 空白检查通过，三份既有实现文件 SHA 与接手值全部一致。Git 报告用户级 ignore 文件访问受限，工作区差异及文档检查正常返回。本轮文档更新未重复实现回归。

派发目标为同一 ict 项目的新 GPT-6 Astra / xhigh 对话，模型标识 `gpt-6-astra`。完整任务通过 [N02_complete_product](../../prompts/codex/N02_complete_product.md)接续。新对话接手后成为仓库执行者，按 25 的 C0–C6 持续完成产品、全工具与研究交付。

文档交接完成只说明新执行任务已准备。本报告记录时，云端完整品仍待实施与验收。
