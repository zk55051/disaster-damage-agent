# T00–T18 最终离线验收汇总

更新：2026-11-22（用户本地日期）。被测代码：`c28f4f162e84620a6447276e4dc05b3ba167e810`，分支 `task/T18-deploy-hardening-runbook`；DORA固定 `0463254facde24302fa4fef360975f6d1f195eee`。

结论：已授权的 Windows 离线工程与合成机制验证通过，自动阶段流程推进至T18。T16真实平台剩余实现和真实部署/实验尚未完成，范围见下。本文把已存在的父验收结论同步进仓库；本次文档整理未重跑全套，不改变被测代码身份。

## 最终提交证据

|检查|实际结果|
|---|---|
|默认完整pytest|1587 passed / 96 deselected / 237 warnings，803.15秒|
|固定DORA CPU|94 passed / 1589 deselected / 78 warnings，21.64秒|
|Ruff / diff|均退出0|
|状态|HEAD、工作区、DORA在检查前后稳定且clean|
|七组父专项|public、health/warmup、fresh lifespan、日志、runpack、文件系统边界/CLI、运行手册43条参数解析全部通过|
|本轮演练独立核对|27项通过：八会话closed、resume无新增a2、四组raw/resolved/strict身份、报告SHA与十二节|
|阶段提交继承|T00–T18共19个阶段分支提交全部在最终HEAD中，旧分支保留；未merge/push|

父验收原件保留在仓库旁 `../prep/`（本机工作证据，不随仓库重新分发）：

- `T18_acceptance_20261123T014720Z/checks.json`：`passed=true`、`stable=true`，同目录有测试日志、`rehearsal_audit.json` 与验收结论。
- `T18_final_probes_20261123T014054Z/checks.json`：七组最终专项通过。
- `T00_T18_lineage_20261122.json`：19阶段提交继承核验。
- `AUTO_WORKFLOW_20261121.md`：逐阶段基线、对话、修复与验收记录。

目录时间为UTC，不能据UTC日期把用户本地完成日期误写为11月23日。首轮父完整验收 `T18_acceptance_20261123T014053Z` 因工具会话重载中断，不算通过。T18实现方1580项默认结果是Digest晚修前的集合；上表采用父对最终clean提交的1587项结果，失败与中断证据均保留。

## 已闭环修复

T18的预热`.session`恢复、端口0校验、诊断类型保留、正常用量和失败终态归档、Basic/Digest/Proxy-Authorization脱敏、首次启动缓存目录均已修复并复验。手册补齐匹配题集预热、RGOLD评分前置以及缺AgentArts样例时的人工采样顺序。没有已知未闭环的离线工程缺陷。

之前各阶段的修复细节保留在对应 `Txx.md`，本汇总不重写历史测试结果。项目命令使用ict Python3.11，Ruff使用codex工具环境；未安装/改环境、改DORA、应用补丁或读取真实受保护数据。

## 尚未完成

- T16 当前完成JSONPath、可配置JSON/SSE客户端和离线parity；probe-message、batch/resume/fallback与Trace适配等待Q002真实脱敏样例。
- Q001模型/端点、Q003云区域/域名、Q004真实dev轨迹编号仍需外部证据。
- Q008重试公平性未裁定，正式test R-ref gate保持；Q005/Q006/Q007已定规则保持。
- 真实LLM/GPU/Linux/HTTPS/AgentArts、真实冻结和正式实验、原T18第7项L人在旁演练没有执行。合成成绩不能当真实性能或上线证明。

下一步按 [09 接入与实环境推进计划](../09_next_steps.md) 从N01开始；准确人用命令在 [08 运行手册](../08_runbook.md)。
