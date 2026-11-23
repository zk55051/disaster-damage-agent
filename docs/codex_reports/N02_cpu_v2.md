# N02 E0 本地契约版本化与 E1a CPU 标量调用

2026-11-23，W。从 17352243aba6136479dd2a684c911f636d2f5d7b 接续；用户已选择保留全部 239 候选题/95% 目标，并再次要求继续规划和执行。本轮范围为版本化契约及首批明确的标量调用，不将 49 工具规划宣称上线。详见 [16](../16_cpu_v2_contracts.md)。

## 实现

- 增加 opt-in v2：显式、参与哈希的 dora_tool_limit（1–62）；默认 v1 仍保留 ≤11 DORA + 4 网关的原规则。v1 序列化不出现新字段，并拒绝显式 null 容量字段；已验证旧契约重建字节完全相同。
- export 支持 --overrides/--out-dir，v2 必须输出独立目录。data inventory 支持显式工具数草案上限，默认 11 不变，越界参数在读取配置/数据前拒绝。没有自动生成正式白名单或修改工具选择规则。
- 新增 example 语义文件，含原 8 工具和 calc.add/mul/sub/diff/greater_than/volume、logi.truck_trips。7 个函数从固定 DORA 复制并附 Apache-2.0/源码行号，FakeBridge 扩展；不改原推理或 DORA 文件。
- 引入 positive_number，用于运输容量的 P8；原版容量≤0 返回 0 的分支保留在工具/FakeBridge，G1 shadow 与 G2/G3 enforce 共用原规则解释器。未改 profile/预算。
- 修复实际发现的非有限结果路径：Infinity 在 Q1/E-16 记为可持久化失败，raw_output=null，不触发假存储故障/会话 infra_aborted。Native stdio 与 FakeBridge 均覆盖，执行记录和后续调用保留。
- 补齐 v2 冻结身份：阶段 2 改为记录实际选中的、项目内的 formal 契约与匹配白名单；v1 快照布局保留。v2 Executor/SessionStore 契约哈希必须相同；正式 test 的运行契约必须命中所选阶段 2 的实际文件 SHA，不能借用旧路径/旧登记。仅运行临时合成 Git 冻结正反例，没有真实冻结。

新增生成器维护的 cpu_scalar_cases.json；正常运算、负数/零容量、stub、溢出均为纯合成值。默认 v1 Executor 不会因 FakeBridge 扩展而暴露新工具。7 个新增函数的 AST 与原函数去装饰器后相同，原版 CPU 函数与 FakeBridge 的成功/失败信封完全一致。

实际已执行 CLI 导出到私有 contracts/：108 静态签名、15 个 DORA 契约、version=2/limit=15，仍为 initial，非正式批准。Native calculate stdio + Executor/Guard/审计测试中 7 个成功、1 个溢出失败均记录，服务在测试末退出；没有 HTTP/公网部署或平台调用。

## 协议、边界和后续

用户的扩展授权已落实至 01/02/03/05 与 15/16。旧 v1 配置、原始数据、登记/结果、运行时 13 Schema、Observation、runtime prompts、profiles/budgets 不改；没有安装依赖、下载、GPU、真实 LLM 或 AgentArts 调用，没有子代理/worktree/新对话/merge/push。本轮不读取原始真实任务正文，只重用此前私有工具集合审计计算覆盖汇总。

工具名称覆盖从 18/239 增至 45/239（18.83%）；不等同业务完成率或精度。现有 A2 对新终端 calc 的必要来源链仍拒绝，未为让新工具通过而放行全部 calc。这是下一小批需明确的参数来源/常量角色与证据链工作，随后才是 chart_data 和空间工具；G0、正式 dev/Q004、45 事件/缺件、平台配额与 Q008 保持。

## 检查记录

首次定向收集遇到 tests/integration 和 tests/dora 新文件同名；已只将 dora 文件改名为 test_cpu_v2_native.py，未改 pytest 模式或跳过。第二轮 63 通过、1 失败，是新增测试把 contracts_sha256 mismatch 的消息误匹配为 hash；改为精确消息断言，实际篡改拒绝逻辑未放宽。随后契约/CLI/盘点/Schema 与原版 CPU 相关定向 **114 passed**；v2 快照/Session/旧预登记门槛等后续定向 **70 passed**，两个集合有重叠，不相加。

第一次完整回归为 1732 通过、1 失败（2 deselected、100 warnings，892.59 秒）：新增 example 尚未登记到“所有配置样例都必须验证”的清单。已将其纳入同一完整加载/非法字段校验，保留精确文件集相等断言；契约校验错误同时隐藏输入值，与其他配置的错误呈现一致，数据序列化不变。相关配置/契约/快照定向 **74 passed**。此前 full.log/.xml 保留失败证据；修正后用独立 full2 重新执行完整回归，没有同时运行两套完整回归。

修正后的完整离线回归在 W 实际完成：**1735 passed、2 deselected、100 warnings，940.12 秒，退出 0**（包括 DORA CPU，排除 gpu/realdata/network）。Ruff、git diff --check、32 个变更文件的 UTF-8/LF、文档本地链接及敏感模式检查通过。重新导出的 13 个运行时 Schema、重建的旧 v1 契约与提交内原字节完全一致；已跟踪的原配置、runtime prompts 与旧登记不变，5 份原始任务只做字节哈希核对，固定 DORA HEAD/clean 均通过。

私有目录为工作区 prep/N02_cpu_v2_20261123，含 targeted*.log/.xml、保留的首次失败 full.log/.xml、最终成功 full2.log/.xml、独立 contracts/、cpu_v2_acceptance_summary.json；最终摘要写入 final_checks.json，readiness.json 记录本批与外部前置的状态。只提交代码、合成测试、公开配置样例和文档，不提交私有证据或真实配置。下一批按 16 的来源链验收表执行，仍不把当前 45/239 的工具名称覆盖视为业务完成率。
