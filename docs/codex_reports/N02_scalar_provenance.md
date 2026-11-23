# N02 E1b 显式标量来源链

2026-11-23，W。从 eb0643932ae806d1571a661fa7631282093d98be 接续，用户要求规划并执行下一步。本批按 [16](../16_cpu_v2_contracts.md) 的验收表实施 opt-in 标量来源，设计和操作见 [17](../17_scalar_provenance.md)。无子代理、worktree、新对话、安装、下载、GPU、真实 LLM/AgentArts、真实任务或正式冻结。

## 实现

- 新增独立 scalar_v2 example，仍为 15 工具。scalar_flow 与 scalar_quantities 为可选且参与哈希的 v2 语义；默认 v1 和上一批 cpu_v2 的导出字节保留。
- 通过 @sN.field / @public.name 显式解析参数，复用原 Binding；公开常量从会话 public_task 元数据读取，限定角色和值，不按字符串中的数字猜来源。
- A2 递归核上游成功调用、明确结果字段、Binding/原参/解析值和原有感知/classes/设施链；面积与体积只按显式契约确认。原数字仍可调用，但数字相等不构成该新链的来源。输入回显不能作派生终端证据。
- 新幂等键保留来源表达式；感知缓存身份与行为保留。证据包 JSON 保存新标量绑定与公开常量，沿明确引用生成原感知叠加图。G1/G2 shadow、G3 enforce 及原 P8 规则保留。
- 证据完成率与在线 A2 共用终端字段检查；eval strict 新增 --contracts，核关闭会话 env 契约身份并在 v2 报告记录哈希，避免用原 8 工具表解释新链。

原记录/Observation/13 Schema、runtime prompts、profiles/budgets、DORA 和旧登记不改。合成常量由 fixture 生成器维护，未写入真实公开清单。通用算术不自动推断或传播量纲；greater_than 本样例的 b 只允许公开阈值角色；未定义的常量/计算模式不会自动获得 A2 支持。当前名称覆盖仍为 45/239，未达到 95%，不能当业务完成率。

## 实际检查与修复记录

初次定向调用的相对 cache_dir 被当前 pytest 安全校验拒绝，随后统一改绝对私有路径；一次命令误写不存在的 test_cli.py，在收集前退出，改为已有 test_cli_smoke/test_eval_cli。均保留原日志，没有跳过或削弱测试。

第一轮有效定向 86 通过；后续 107 通过、2 失败，为新增接受答案测试漏设合成签名 secret，证据生成按原规则拒绝，已在该测试模块设置合成测试环境变量，未放宽产品签名校验。修正后较广定向 202 通过；补齐面积/体积、缓存和恢复后定向 105 通过，集合重叠不相加。另修复离线完成率只核调用来源、未核新派生终端字段的差异，改为共用 has_answer_chain。

第一次完整离线/固定 DORA CPU 回归在 W 为 1784 passed、2 deselected、99 warnings、931.05 秒，退出 0。收尾审查发现多级重复引用可能导致 A2 指数级重复遍历，随后增加单次检查内共享子链缓存及 40 层重复引用/不跨提交缓存测试；不减少必要来源检查。优化后相关定向 **114 passed**。第二次完整回归实际完成：**1785 passed、2 deselected、100 warnings，896.78 秒，退出 0**，包含固定 DORA CPU，排除 gpu/realdata/network；只在 W 执行，不冒充 L 验收。

Ruff、git diff --check、31 个变更文件的 UTF-8/LF、本地文档链接及敏感模式检查通过。原 v1 和上一批 cpu_v2 的重建字节、13 个运行时 Schema、原有配置和 runtime prompts、5 份原始任务文件的字节哈希与固定 DORA HEAD/clean 均保持。最后再次核对被测代码字节与提交清单，只提交代码、合成测试、公开样例和文档；私有证据及真实配置不进入提交。

私有证据目录为工作区 prep/N02_scalar_provenance_20261123，包含 targeted*.log/.xml、首轮 full.log/.xml、最终 full2.log/.xml、独立导出与 final_checks.json。两次完整回归不并行，不将首轮结果冒充优化后结果。

## 后续

本批不需重复路线授权。下一批按 17 §5 接入 chart_data 的专门结构/字段路径，再处理空间工具。真实公开常量的生成和人工核对仍依赖正式 dev 身份；不自动提取题目正文、不读取金标准、不改真实 split。事件/缺件、Q004、Q008、G0 新模板与平台租户工具配额仍待各自前置。
