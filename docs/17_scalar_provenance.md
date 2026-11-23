# 17 v2 标量参数来源与 A2

2026-11-23。接续 [16](16_cpu_v2_contracts.md)，本批实现带显式来源的标量计算与答案链；工具仍为 15 个，不增加名称覆盖。独立样例为 configs/tool_contracts.scalar_v2.overrides.example.yaml。原 v1、上一批 cpu_v2 样例及其导出字节保留。没有读取真实题目、提取真实常量或执行正式 dev/test，验收用合成数据，执行记录见 [报告](codex_reports/N02_scalar_provenance.md)。

后续 chart_data 已在独立 chart_v2 中实现，当前开发契约为 16 工具；最新结果和接续顺序见 [18](18_chart_and_public_preparation.md)。本文件保留 E1b 的实现与当时下一批设计，scalar_v2 样例字节不覆盖。

## 1. 已确定并实施的设计

独立工具契约 v2 增加两个可选语义字段，均参与 contracts_sha256：

- scalar_flow：inputs 是参数名到来源角色的完整映射，outputs 只列可用于派生结果证据的字段。只用于所有参数均为必填 int/float 的 calc；至少包含一个上游证据参数。
- scalar_quantities：结果字段到 area_m2/volume_m3 的显式映射。只允许指向 value_outputs，用于面积、体积参数的角色验证，不凭字段名自动推断。

两个字段未配置时不进入序列化；v1 禁止启用。13 个运行时 Schema、Observation、Binding 字段、profile 和预算均不变。本批复用 Binding.arg/llm_value/bound_value/source，source 保存原表达式。

带 scalar_flow 的参数在公开工具 Schema 中接受原生数字或显式引用。原生数字仍可调用计算工具，但不能满足该参数的 A2 来源要求；不会因它恰好等于某次统计量而建立证据链。

|参数表达式|来源及边界|
|---|---|
|@s1.area_m2|本会话先前唯一的 SUCCEEDED 调用、明确声明的数值字段；不接受 REPLAYED、FAILED、未来步骤、跨会话、嵌套路径或输入回显字段|
|@public.depth|本会话保存的公开任务 metadata.scalar_constants.depth，必须恰有 role/value，role 与参数契约相同，value 为有限数且不是 bool|

公开常量的示例结构如下；这是合成示例，不是从真实题目提取的值：

```json
{"scalar_constants":{"depth":{"role":"depth_m","value":1.25},"capacity":{"role":"capacity_m3","value":4.0},"limit":{"role":"threshold","value":1000.0}}}
```

运行时只读会话的 public_task 快照，不接收模型提供的常量声明，不搜索题目中的数字，也不读取金标准。正式使用前，公开清单生成侧须依据公开问题/输入建立并核对这些常量，随后沿用原公开清单哈希和预登记。真实常量尚未生成，本批不会把合成元数据写入真实清单。

## 2. 各工具的来源约定

|工具|参数来源|可作终端证据的派生字段|
|---|---|---|
|calc.add|a、b 均显式引用上游有效证据|sum|
|calc.mul|同上|product|
|calc.sub|同上|difference|
|calc.diff|同上|diff|
|calc.div|同上；此新契约不启用旧版按数值反查 stat 的兼容分支|ratio|
|calc.greater_than|a 引用上游证据；b 引用 role=threshold 的公开常量|value（0/1）；布尔 result 不作为数值答案|
|calc.volume|area_m2 引用显式声明为 area_m2 的结果；depth_m 引用 role=depth_m 的公开常量|volume_m3|
|logi.truck_trips|volume_m3 引用显式声明为 volume_m3 的结果；capacity_m3 引用 role=capacity_m3 的公开常量|trips_required|

本样例将 ras.area.area_m2、ras.vectorize.total_area_m2、vec.intersect.intersection_area_m2 标为面积，将 calc.volume.volume_m3 标为体积。计数不能代替面积，面积不能直接代替体积。通用算术没有自动单位传播或完整量纲代数，因此其输出不能自动获得面积/体积身份。未定义的常量角色和计算方式继续拒绝 A2，不全局放行 calc。

原工具信封仍含输入回显，这些键继续接受 Q1 完整性检查；在新来源链中，输入回显不能用作派生结果证据。旧 v1 和 cpu_v2 的调用/答案行为保留。

## 3. 检查、记录与组间行为

处理顺序仍为 P1、S0、P2–P8。P1 先校验引用语法；S0 后将合格引用解析为数字，记录 Binding，再复核原生数值类型；P8 检查解析后的数字。缺引用、错角色/单位、非成功或越界来源按 S0/E-05 拒绝，所有组相同。这属于参数寻址与作用域检查，不提前强制执行 G3 的业务链。

A2 在答案阶段沿这些明确引用回溯。每层必须有与原表达式、解析值和 resolved_args 一致的唯一 Binding，上游仍须满足感知/显式 classes 或设施链；深度和运力还须为正数。不能通过修改 Binding 或只给字面数字补齐。严格更早的步骤关系阻断循环。

同一次链检查对共享子链做记忆缓存，避免两个参数反复引用同一前序结果时指数级重复遍历；缓存不跨提交或会话。40 层重复引用的合成测试验证检查工作量受链规模约束，改变上游成功状态后重新检查会立即失败。

G1/G2 的答案检查仍为 shadow，G3 为 enforce，使用同一纯函数；数字容量的 P8 仍按原 profile enforce/shadow。测试覆盖容量解析为 0 时的两种处置。来源地址无效时所有组均在执行前拒绝。

对新 scalar_flow，幂等身份包含解析数值和原来源表达式：来源不同但数字相同的请求各自记录成功调用；完全相同的请求仍返回原 Observation，本次记 REPLAYED。答案须引用原 SUCCEEDED 步骤。感知缓存仍只缓存感知产物，新计算不进入感知缓存；缓存产物和恢复后的调用仍能保留完整来源链。

证据 bundle 对这类调用增加 scalar_bindings，并包含公开 scalar_constants；原默认 bundle 不增加这两项。原始来源仍写入 calls.jsonl，派生答案能追溯到感知掩膜并生成叠加图。

## 4. 离线指标与独立导出

在线 AnswerGuard、离线证据完成率复用 has_answer_chain；不会把输入回显记为完整派生证据。离线运行必须选择与关闭会话 ReplayRecord.env.contracts_sha256 相同的契约；v2 缺身份或不匹配均拒绝，避免使用默认 8 工具表误评新调用。

```powershell
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent contracts export --overrides configs/tool_contracts.scalar_v2.overrides.example.yaml --out-dir '../prep/N02_scalar_provenance_20261123/contracts'
```

后续在已具备原评测前置的运行上使用 eval strict 的新增 --contracts 指向该运行的实际契约。该参数不跳过 Q004、转换文件身份或正式 test 登记。v2 的 strict.json 记录 contracts_sha256；v1 报告结构保留。没有运行真实评测或用本参数改写旧结果。

正式实验编排对新契约的选择与组间工具面仍须随扩展登记一并验收；默认编排不会自动改用本样例。使用错误默认契约解释已关闭的扩展会话会被明确拒绝。

## 5. 验收与下一批

本批验证范围是合成数据下的显式标量来源链，包含多级体积/运输计算、0/1 比较、错误引用、角色/单位、伪造绑定、数值相等但来源缺失、G1/G3、感知缓存、持久化恢复和未改 calculate stdio。完整结果记录于报告。

最终在 W 完整离线/固定 DORA CPU 回归为 1785 passed、2 deselected；Ruff 与兼容性检查通过。L、真实数据、真实模型和平台链未运行。

15 工具的名称覆盖仍为上一批的 45/239（18.83%），不是实际可完成题数。没有重读真实轨迹或重算题目覆盖，也没有扩大到 49/62 工具、运行真实 dev、改变 G0 模板、平台配额、预览暴露范围或 Q008。

下一批接入 tool.chart_data：先精确处理 ListOrDictStrAny/Optional 参数、声明字段路径的语法和嵌套取值，再审查原版合法空/缺键/路径输出。S0 的一般路径限制保持；图表字段路径只能在该工具明确声明的参数位置按专门规则解释。随后继续 11 个空间工具。公开常量生成、真实 dev 身份、事件/缺件和平台链按原依赖推进。

已只读复查固定 [calculate.py](../third_party/DORA/dora/tools/calculate.py) 的 _nested_get（L36 起）及 tool_chart_data（L432 起），下一批的具体检查点为：

|源码行为|接入时要验证|
|---|---|
|_nested_get 只沿 dict 的点分字段读取，不索引 list|字段路径参数采用独立语法/位置约束，不复用文件句柄或答案 ref 的嵌套解析器|
|values 接受列表/字典，源记录可缺数值字段；字典标量使用 __key__ 与 value_field 构造记录|明确容器类型、嵌套值与路径字符串的检查范围，不能将任意 JSON 字符串豁免 S0|
|label_template 使用限定占位符；标签有主字段、fallback、__key__ 和 item_idx 回退|验证模板语法和标签重复后缀，不能把模板当可执行格式化代码|
|sort_by、top_k、round_digits 可为 null；缺值记录跳过，空输入可返回空 data/records 和 0 计数|输出完整性按专门契约核 null 与合法空，不全局允许所有输出 null|
|结果回显 value_field/sort_by 等点分字符串|同时核 Observation 的字段路径展示，避免通用 public_result 的路径脱敏误删已验证字段；原始信封仍完整留审计|

以上是下一批的源码依据和验收入口，本批尚未开放 chart_data，也未把它计入 15 工具面。
