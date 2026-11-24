# 15 保留全部候选题的工具扩展计划

2026-11-24 后续：独立 measurement_v2 有25个DORA工具，新增长度与周长，名称齐备75/239；E1尚余最近距离和道路中心线。详见[本轮验收](codex_reports/N02_quick_tunnel_and_measurements.md)。

此前独立 vector_analysis_v2 已为23个DORA工具，新增 centroid/filter_by_area/clip 见[24](24_vector_analysis_tools.md)，E1尚余4个analysis工具；名称齐备覆盖69/239。原平台资产的24个MCP工具包含20个DORA工具和4个网关工具，未同步本地23工具版本。正式发布24工具、四工具和单工具均参数错误，当前为 single_open_mcp_20261124、额度0；减数量本身未解决故障，根因和49/62容量仍待分别核验。下方8/15/16/18数量与“尚未实施”均为相应历史批次，不要求重做已完成实现；49→62、全部239候选与共同工具面目标保持。

2026-11-23，W。用户明确选择“保持全部 239 题和 95% 目标，规划扩大工具面”。本文件落实该路线；当前生产工具面仍是原有 8 个 DORA 工具，新工具尚未上线。执行记录见 [轨迹盘点与扩展规划报告](codex_reports/N02_trajectory_and_expansion.md)。

后续 E0/E1a 进展：本地 v2 显式容量、独立导出和实际冻结文件绑定已实现；首批 7 个标量工具已通过调用/审计链，形成 opt-in 15 工具契约，默认 v1 仍为 8 个。新标量 A2、chart_data、空间工具等继续按下表推进；详见 [16](16_cpu_v2_contracts.md) 和 [E1a 报告](codex_reports/N02_cpu_v2.md)。下文“本轮尚未实施/数量检查保持”描述规划提交时的状态，最新实现以 16 为准，平台配额和真实业务链仍未完成。

后续 E1b：独立 scalar_v2 已补显式来源、公开常量角色和递归 A2，保持 15 工具及原样例字节；详见 [17](17_scalar_provenance.md)。下一批为 chart_data，再继续 11 个 analysis 工具；真实常量/dev、平台配额等前置未由本批替代。

最新 E1c：独立 chart_v2 增加 tool.chart_data，为 16 工具，名称齐备覆盖 47/239（19.67%），不等于业务成功率；详见 [18](18_chart_and_public_preparation.md)。calculate 的 8 个扩展调用已齐，下一批继续 11 个 analysis 工具；原 8/15 工具契约字节保留。下表“已有契约”是最初规划基线，当前未部署工具仍不计入生产工具面。已只读核对平台 HTTP MCP 表单，49/62 工具配额仍待实际租户验证。

后续 E1d：独立 spatial_stats_v2 增加 ras.count_pixels、vec.max_polygon，为 18 工具，名称齐备覆盖 57/239（23.85%）；[19](19_spatial_statistics.md)记录最大面积的有来源 GSD 和派生矢量限制。仍有九个 E1 analysis 工具及后续阶段待完成；不把工具名称齐备或合成成功当成真实业务完成。

## 1. 目标和已经完成的工作

固定五份任务 JSON 共 515 题。此次仅修复数据侧规划盘点：内嵌 calls 支持固定源码的 tool 字段，合法的 values/field 汇总记录不再被误判为缺 calls。515 题均可解析，按原建筑损毁工具出现规则得到 239 道候选题，分维度为 46/71/45/13/64；此前 228 只是可解析部分的下界。

239 是完整候选总体，也是本次工具覆盖审计的分母。扩展过程中不因工具缺失、回放困难或模型失败剔除题目。正式 dev/test 仍须完成事件核对、暴露处理和原定预登记；本次没有把 239 题全部设成 test，没有更改原定切分、抽样规则或种子。

盘点计数是规划结构遍历：每个 loop 模板计一次，保留重复调用，不乘实际迭代次数，也不执行绑定。它不能当作实际调用轨迹。R-gold 的结构/占位符门槛未放宽；239 题中仍有 2 道在现有回放解析器处阻断，另 237 道通过形状解析也不代表可执行或答案已验证。Q004 必须在真实 dev 身份确立后诊断。

## 2. 工具数量的实测依据

239 题涉及 62 个固定 DORA 工具，全部可回查当前固定源码和签名。现有 8 个工具已有语义 overrides，其余 54 个尚缺人工语义契约。

原草案最多选 11 个 DORA 工具，只完整覆盖 24/239 题，即 10.04%。95% 至少要求覆盖 228 题，至多有 11 题工具不齐。31 个工具分别出现在超过 11 道题中，因此每个都必选；原 11 工具预算在数学上已不可能满足目标。

使用现有 scipy.optimize.milp / HiGHS 求解二元覆盖模型：工具是否选择为 y，题目工具是否齐备为 x；对每道题所需的每个工具约束 x≤y，要求 Σx≥228，最小化 Σy。求解状态 Optimal，目标下界和可行解均为 49，gap=0；逐题重新核验覆盖 228/239（95.397%）。这是一种最小工具集合，不声称最优集合唯一。

|工具服务|95% 方案|全量工具需求|当前已有契约|
|---|---:|---:|---:|
|calculate|10|10|2|
|analysis|15|24|4|
|poi|5|7|0|
|perception|8|9|2|
|vis|9|10|0|
|model|2|2|0|
|合计|49|62|8|

49 是直接工具名称覆盖的最小数，不是成功率、准确率或全部运行依赖数。第一目标为 49 个工具达到至少 95% 工具覆盖，随后补齐其余 13 个到 62，达到 100% 工具名称覆盖。未齐备的 11 题继续保留在 239 分母中，不导出为“排除清单”。

## 3. 实施顺序与每阶段验收

|阶段|计划工作|相对现有 8 个的新增量|验收要求|
|---|---|---:|---|
|E0 协议与平台核验|明确版本化扩展契约、工具数量配置与平台工具配额；确认 G0/G1–G3/AA 的同一工具面及共同预算|0|新版本设计写入规格；旧契约和旧结果保留；未通过平台配额验证不宣称 AA 可接入|
|E1 CPU 计算与空间处理|补 calculate 的 8 个与 analysis 的 11 个新工具|19|逐参数语义、路径角色、坐标框架、类别/GSD、值与文件输出、合法空与 stub 条件均有源码出处；合成 CPU 端到端和原版一致性通过|
|E2 POI|补 5 个 POI 工具|5|绑定输入/上游证据，明确经纬度与像素坐标转换；验证列表、字典、点/矢量等输出，不凭字段名猜角色|
|E3 新感知|补 6 个感知工具（含多类/255 掩膜）|6|逐工具类别、模态、尺寸、GSD、权重身份与缓存契约通过；真实感知仍串行，保持原模型精度/窗口；不把现有 {1,2,3} 无条件放宽给全部工具|
|E4 可视化|补 9 个可视化工具|9|图像类产物独立契约、路径隔离、SHA/回执与证据页验证；不把图表当可用于面积计算的分割掩膜|
|E5 报告与模型工具|补 model.summarize、report.extract_evidence|2|审查外部模型调用、会话/轨迹上下文、敏感字段和用量；共同主 LLM 身份与预算有证据，不继承原工具默认 Gemini；不静默增加模型调用或回退|
|E6 剩余工具|补其余 13 个固定工具|13|相同逐工具契约/Guard/真实来源测试；达到 62 工具后重算全部 239 题的工具覆盖|

E1–E5 完成后为 49 个 DORA 工具，另预留原有 4 个网关工具共 53 个名额；非 demo 的实际 tools/list 仍按 task_open 的既有暴露规则统计。阶段顺序是实施依赖顺序，不代表各中间阶段已经达到 95%。各组运行时看到同一完整已验收集合，不能按某题金标准动态筛工具或提示下一步。

需要同步改造的代码点：Whitelist 的 15 总数校验、merge_contracts 的 15 总数校验、draft_whitelist 的 11 截断；54 个缺失语义 overrides；FakeBridge 和对应合成服务；Guard/账本对新输出类型的明确契约；vis/model/poi 常驻服务与故障恢复；runtime 工具表/预算和预登记身份。不得只删除数量检查就发布未经审查的工具。现有数量检查、Schema、冻结配置和 runtime 提示词本轮保持，以免规划批准被误当成部署完成。

G0 仍须是事先登记的确定性模板。其新增模板只能依据工具源码和正式 dev 诊断实施，不能把本次全体候选题的 gold 规划复制成运行时脚本。R-ref 的 Q008 正式 test gate 继续保留。

## 4. 平台、资料和数据前置

已复查华为云当前[添加 MCP 服务说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0021.html)：页面明确的是最多 5 个 MCP 服务，未在该表给出工具数量数值。官方[错误码说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0228.html)同时存在工具数量超限/申请扩容说明。因此本轮不能确认当前租户支持 49/62 个工具，也不能把原项目的 15 数值当成已核的新平台配额。六个内部 stdio 服务可由一个项目网关提供，服务数和工具数必须分别验收。不用“单一调度工具”掩盖工具面差异。

239 题对应 211 个样本，其事件均在已有 309 条候选归属范围内；但候选仍未经正式事件语义核对，全部数据的 45 事件门槛尚未通过。剩余 27 个未定样本虽不含本轮合格题，也不能借此跳过全体事件盘点。RescueNet 原作者[数据说明](https://github.com/BinaLab/RescueNet-A-High-Resolution-Post-Disaster-UAV-Dataset-for-Semantic-Segmentation)明确来源为 Hurricane Michael，与 DORA 相关记录的 Mayfield 标签存在冲突；保留两侧来源，不直接覆盖原标签或合并事件。

已形成更小的补件范围：239 题的 input_data 直接引用 332 个文件，已有 2 个、缺 330 个，manifest 体量 1,341,568,535 字节；其中 12 个为 GVLM 路径。另需 18 个评分多边形（169,993 字节）。这些是当前规则下的直接输入/评分依赖，不等于完整运行包；影像头、工具特有的间接依赖和数据许可仍须核验。没有下载这批数据，也不把 1.34 GB 当作一次下载的实际网络流量。

9 个所需感知工具共用 7 份发布权重：building_damage、building_damage_opt_sar、road_damage、isaid、landslide_bitemporal、lava、water；新增 vehicle 与 playground/pool 共用 isaid。保持已核光学建筑权重与两张预览图，不重复下载；其他权重只先做需求盘点，不导入模型或运行 GPU。

可直接执行的下一段是 E0 的版本化契约设计和 E1 的逐工具源码审查、合成契约测试；真实切分、冻结、外部 API 调用、权重/数据获取和平台实测按各自明确依赖推进。本轮已执行基础盘点修复与上述可行性/资源审计，扩展工具接入本身尚未实施。

## 5. 可审阅的工具集合

以下为一种经求解和逐题复核的最小 49 工具方案；这是待逐工具实施的规划集合，不是已发布 whitelist。

- calculate：`calc.add`、`calc.diff`、`calc.div`、`calc.greater_than`、`calc.mul`、`calc.sub`、`calc.volume`、`logi.truck_trips`、`ras.area`、`tool.chart_data`。
- analysis：`ras.count_pixels`、`ras.sample_point`、`ras.vectorize`、`vec.buffer`、`vec.centroid`、`vec.clip`、`vec.connected_components`、`vec.filter_by_area`、`vec.intersect`、`vec.length`、`vec.max_polygon`、`vec.nearest`、`vec.perimeter`、`vec.pixel_to_world`、`vec.road_centerline_extraction`。
- poi：`poi.filter_by_attribute`、`poi.filter_by_damage`、`poi.group_by`、`poi.search_by_name`、`poi.world_to_pixel`。
- perception：`seg.building_damage`、`seg.building_damage_opt_sar`、`seg.flood`、`seg.landslide_bitemporal`、`seg.lava`、`seg.playground`、`seg.road_damage`、`seg.swimming_pool`。
- vis：`vis.add_map_elements`、`vis.bar_chart`、`vis.before_after_panel`、`vis.damage_map`、`vis.line_chart`、`vis.overlay_mask`、`vis.pie_chart`、`vis.report_page`、`vis.temporal_panel`。
- model：`model.summarize`、`report.extract_evidence`。

后续补齐的 13 个：`poi.filter_by_intact`、`poi.to_vector`、`ras.focal_stats`、`ras.reproject`、`ras.resample`、`seg.vehicle`、`vec.build_graph`、`vec.filter_by_attribute`、`vec.filter_by_distance`、`vec.graph_shortest_path`、`vec.point_in_polygon`、`vec.simplify`、`vis.heatmap`。

每个工具的固定源码位置与签名 SHA 存于私有 expanded_tool_source_inventory.json；求解结果及实际覆盖复核存于 expanded_tool_optimization.json。真实逐题规划和尚未覆盖的身份只存私有审计资料，不写入 runtime。
