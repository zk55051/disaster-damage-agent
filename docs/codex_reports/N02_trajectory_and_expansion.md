# N02 轨迹盘点兼容修复与工具扩展规划

2026-11-23，实际环境 W，起点 21965c7ef5b3b734c98e10891fdfb1bd8650c40f。沿用用户对本轮真实数据侧读取的授权，输出只含结构、公开 metadata 与汇总，不输出答案/参考数值。固定 DORA、原始任务文件和运行时隔离保持。用户进一步选择“保持全部 239 题和 95% 目标，规划扩大工具面”。没有子代理、worktree、新对话、下载、GPU、真实 LLM/平台调用或 merge/push。

## 已执行的修复和审计

1. 对固定源码核实：analysis.py L378–394/L582 的 loop 内嵌模板支持 call/tool；L627–642 的 reduce 消费 values/field，不需要 calls；evaluation.py L663–686 跳过 loop/reduce。数据侧原解析器把合法 reduction 判为缺 calls，并不识别内嵌 tool，因此 59 题失败。
2. 仅修复 data.dora_compat.iter_steps 的规划盘点语义：内嵌 calls 接受 tool 别名，合法的 values/field reduction 排除出工具计数。顶层只有 tool、无效嵌套工具名、空/非法 calls、缺必要形状仍拒绝；重复调用和原记录字节保留。没有实现 loop 绑定、迭代执行或 R-gold 语义推测。
3. 新增生成器维护的纯合成 inventory_shapes.json，覆盖别名、终端/中间 reduce、重复调用、非变异，以及 inventory 合格题计数。固定 DORA CPU 用例实际运行未改 tool_loop 调 calc.div，核实 tool 别名；另对比官方 flatten 对合法 reduce 的处理。
4. 真实只读重审结果：515 题全部可解析、0 失败，239 道按原规则合格（46/71/45/13/64），不再使用 228 下界。239 题中现有 R-gold 形状解析为 237 通过、2 阻断；其余的绑定、占位符、正式 dev 身份等仍待核验。没有把形状解析通过记为回放通过。
5. 工具覆盖审计发现原预算矛盾：62 个直接工具需求，原 11 工具频次草案覆盖 24/239；95% 至少覆盖 228 题。31 个必需工具给出明显下界；现有 scipy 1.17.1 / HiGHS 的二元覆盖优化得出一种最小 49 工具方案，目标/下界均 49、gap=0，逐题复核 228/239。所有 239 题保留分母，未创建正式 whitelist/切分/登记。
6. 按用户选择完成 [15 工具扩展计划](../15_tool_expansion_plan.md)：49 工具达至少 95%，随后 62 达完整工具覆盖，分 E0–E6 审查与验收。62 个工具的固定源码/签名已定位，只有 8 个已有语义契约；当前生产 MCP 面未扩容。

239 题直接输入共 332 个，缺 330 个、manifest 体量约 1.34 GB；评分多边形缺 18 个，共 169,993 字节。不是完整可运行依赖包；没有伪造影像头、创建正式 inventory 或启动下载。9 个感知工具共需 7 个权重文件，需求仅用 AST 和发布 manifest 核实，未导入感知模型。

## 来源与协议影响

用户选择替代原“最多 11 个 DORA 工具/总计 15”初版范围，239 候选总体和 95% 目标保留。该决定落实为可审阅扩展规划，尚未修改 Schema/merge 的数量门槛、overrides、runtime prompts、profiles/budgets、Observation 或旧登记。新版本的契约、各组公平性、G0 模板、模型工具用量及平台实际配额是 E0–E5 的明确验收项，不能通过只删除数量检查完成扩展。

查核的官方网页支持 5 个 MCP 服务的限制，但未取得当前租户的工具数量配额。没有把服务数当作工具数，也不保证 49/62 工具在当前租户已获准。RescueNet 原作者说明与固定数据的 Mayfield 标签存在来源冲突；未擅自给 11 个样本定组。239 题对应 211 个样本，均已有候选事件归属，但全体 45 事件核验仍未过。网页来源与具体实施次序见 15。

本轮结构审计只返回键名/类型、包装器形状和计数，首轮输出过长后已改为归并的异常形状摘要；没有打印真实问题、答案、轨迹参数值或观测值。资格和工具覆盖脚本在数据侧运行，真实按题工具清单仅存私有目录，不送入运行时。Q004/Q008、原数据只读及保留全部失败的要求保持。

## 测试与检查

首轮定向 21 通过、1 失败：新增原版 loop 用例把 calc.div 的真实信封误写得不完整。已按实际源码/运行结果补齐 tool、a、b 字段，保留完整相等断言。随后覆盖事件、inventory、固定 DORA 及 R-gold 原有门槛的定向回归 **41 passed**。数据侧审计脚本的初稿还遇到 tools 列表/字符串形状及不存在的正式 whitelist 路径问题，均在私有审计脚本修正；没有为其修改生产 Schema。

完整离线回归在 W 实际完成：**1695 passed，2 deselected，100 warnings，1040.53 秒，退出 0**。选择 not gpu and not realdata and not network，包含默认离线与固定 DORA CPU 测试；未运行 L、GPU 或真实数据推理。保留依赖弃用、合成栅格无地理参考/CRS 等告警，不把告警隐藏或改成跳过。

Ruff、git diff --check、改动文件 UTF-8/LF/本地链接和敏感模式检查通过。固定 DORA clean 且仍为 0463254；五份原始 JSON SHA 再次匹配 manifest。现有契约/Schema/runtime prompts/profiles/budgets 与配置无差异，旧登记/结果未修改。私有最终验收为 final_checks.json。

私有证据目录为工作区 prep/N02_trajectory_20261123：shape_audit.json、qualification_summary.json、qualification_rows_private.json、tool_scope_feasibility.json、expanded_tool_optimization.json、expanded_tool_source_inventory.json、input_requirements_summary.json、expanded_resource_requirements.json、event_candidate_qualification_summary.json、provenance_research.json、source_hashes_final.json、targeted2.log/.xml、full.log/.xml。

本轮无需用户再代跑已执行检查。后续先按 E0/E1 做新版本契约设计和逐工具 CPU 语义审查；事件核对、缺件、真实 dev、平台工具配额与 Q004 是后续真实执行的必要输入。没有把“工具覆盖”报告成任务成功率、模型准确率或正式平台链完成。
