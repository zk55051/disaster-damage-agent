# 16 v2 契约与首批 CPU 标量工具

后续 E1b 已实施独立 scalar_v2 的显式参数来源和 A2，多级计算/公开常量/缓存与恢复验证见 [17](17_scalar_provenance.md)。下文记录 E1a 历史边界；原 cpu_v2 契约本身保持原行为和字节。

2026-11-23，用户要求继续执行 [15 扩展计划](15_tool_expansion_plan.md)。本轮实施 E0 的本地版本化机制和 E1a 的 7 个标量工具调用层；默认 v1 文件和 8 工具面保留，新增 opt-in v2 契约为 15 个 DORA 工具。没有平台部署、真实数据运行或正式冻结。执行记录见 [报告](codex_reports/N02_cpu_v2.md)。

## 1. 版本与文件身份

|项目|v1|v2|
|---|---|---|
|工具数量|原规则：DORA ≤11，另预留 4 个网关工具|必须显式声明 dora_tool_limit，取值 1–62；实际 DORA 工具数不得超过它|
|序列化|不增加 dora_tool_limit 字段；显式传入 null 也拒绝|version 和 dora_tool_limit 一并参与 contracts_sha256|
|默认文件|原 configs/tool_contracts.overrides.yaml / tool_contracts.json 保留|新增 configs/tool_contracts.cpu_v2.overrides.example.yaml，limit=15，含原 8 个及本轮 7 个工具|
|导出|原命令、默认目录和结果字节保持|必须显式选择 overrides 和独立输出目录，拒绝导出到旧 configs 默认目录|
|正式快照|沿用原快照文件布局|选中的实际契约和白名单须在项目内；契约须为 formal 且内嵌白名单与文件一致；快照记录实际相对路径及字节 SHA|
|运行时|既有行为和读取路径保留；非有限结果缺陷按下节修复|Executor/SessionStore 必须使用同一契约；正式 test 还核运行契约与所选阶段 2 文件身份，替换路径或内容均拒绝|

62 是本地扩展路线的契约上限，不是已核的华为云工具配额。该配置只开放有完整语义 overrides 的工具，不允许仅凭静态签名直接接入全部工具。原 Q005 的三项精确条件例外保留。

data inventory 新增 --dora-tool-limit N（1–62），默认仍为 11；非法数量在 argparse 阶段拒绝，先于配置和真实数据读取。该参数只控制按频次产生的草案，不会自动批准白名单、改变候选题或变成上一轮的最小覆盖整数优化算法。

N05（2026-11-26）用户选择已批准的优化49集合，独立保存规划结果。当前频次算法的limit49仅覆盖224/239（93.72%），limit62会在52工具、230/239（96.23%）达到95%后停止，分别不同于优化49的228/239（95.40%）和完整62的239/239。为落实该决定，inventory可显式输入规划工具集合并指定独立白名单输出；显式集合按原样计算完整题覆盖，不提前截断，仍受 `--dora-tool-limit`、已知工具与95%门槛约束。选择规划集合或容量大于11时必须独立输出，不能误写默认 `configs/tool_whitelist.json`、覆盖契约或登记。默认频次算法和旧v1容量保留。

规划白名单不自动开放工具。默认v1仍为8个DORA工具；已实现独立measurement_v2为25个，名称覆盖75/239；N04 S5的20个MCP是16个DORA加4个网关工具的独立诊断契约，不能当作25工具契约。49集合尚需24工具实现，完整62尚需37个，以及相应服务、权重、语义和共同模型用量验收。inventory规划/切分中的95%名称覆盖与后续B4选择的实际试点工具面分别记录，不把前者当作真实可执行率。

## 2. 本轮接入的 7 个工具

全部来源于固定 DORA calculate.py，签名和计算/信封未改；FakeBridge 中为带行号与 Apache-2.0 出处的原函数复制，AST 与原函数（去装饰器）相等。调用仍经过 P1/S0/P8、全局 Bridge 锁、Q1 和持久化记录。

|工具|参数|必须存在且非 null 的结果字段|额外处理|
|---|---|---|---|
|calc.add|a、b|sum、a、b|接受有限 int/float；bool 不作为 number|
|calc.mul|a、b|product、a、b|同上；溢出结果按 Q1 失败|
|calc.sub|a、b|difference、a、b|保留带符号差值|
|calc.diff|a、b|diff、a、b|保留原版绝对差|
|calc.greater_than|a、b|value、result、a、b|原版 0/1 及 false/true 均可作为有效结果，不按真假性丢弃|
|calc.volume|area_m2、depth_m|volume_m3、area_m2、depth_m|按原版计算；不额外猜测输入的来源或物理口径|
|logi.truck_trips|volume_m3、capacity_m3|trips_required、volume_m3、capacity_m3|capacity_m3 标记 positive_number；P8 对 ≤0 记 E-15，按原 profile enforce/shadow 处理|

原版 capacity≤0 会返回 0；FakeBridge 保留该行为。G1 shadow 因而仍能执行并记录 P8 shadow 事件，G2/G3 enforce 在调用前拒绝。这没有改 profiles 或预算。

算术溢出时，原版可能产生包含 Infinity 的 JSON 文本。网关现在在工具返回后先验证规范 JSON：非有限或不可序列化的原始对象记 Q1/E-16、raw_output=null、executed=true，失败记录先落盘，会话仍可继续。不会把它误作磁盘故障触发 infra_aborted，也不会发布假成功。13 个运行时 Schema、Observation、错误码集合均未改。

本轮只验证工具调用层。现有 A2 对未知终端 calc 默认拒绝必要来源链，因此这些新标量结果尚不能自动成为通过 G3 的业务答案证据。后续须明确标量参数的上游来源/常量角色并增加合成证据链回归；不能通过按数值相等猜来源或直接放行 category=calc 来补齐。G0 新模板、真实 dev 与 Q004 也未由本批替代。

## 3. 可复现的独立导出

在项目目录使用 ict 解释器执行：

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent contracts export --overrides configs/tool_contracts.cpu_v2.overrides.example.yaml --out-dir '../prep/N02_cpu_v2_20261123/contracts'
```

本轮已实际执行：导出静态 108 工具签名和 15 工具 v2 契约；输出为 initial、whitelist=null，明确带非正式白名单告警。原 v1 生成结果逐字节一致，旧文件没有被覆盖。

这是独立开发产物，不是新实验登记。后续正式 v2 须在项目内独立目录保存实际契约和对应正式白名单，例如 configs/contracts-v2/，再按原两阶段/版本化规则建立登记。旧登记与旧结果保持原字节；仅更换网关配置路径不能借用旧登记。RGOLD 的阶段 1 内部预热能力保持原边界，不由 HTTP 参数授予。

本轮实际使用未改 calculate 服务、仅启用 calculate 的 StdioBridge 和合成公开任务，7 个调用逐一通过 P1/Q1 并记录；溢出失败也保留。没有导入感知模型、使用 GPU、调用主 LLM 或启动公开网关。默认 v1 Executor 仍拒绝新工具，即使 FakeBridge 已有对应实现。

## 4. 进度与下一小批

重用上一轮只读工具需求账本计算名称覆盖：默认 8 工具覆盖 18/239；本轮 opt-in 15 工具覆盖 45/239（18.83%）。分母仍为 239。这只是工具齐备程度，包含尚未完成的回放/答案链，不是可完成题数、准确率或真实演练结果；当前不能声称达到 95%。

E0 的本地版本化、独立导出及快照绑定已实施；当前租户 49/62 工具配额仍未确认。E1 原计划新增 19 个工具，本轮完成其中 7 个的调用层；还需 tool.chart_data 和 11 个 analysis 工具。

下一小批先处理新标量的 A2 来源规则，再处理 tool.chart_data 的 ListOrDictStrAny、Optional 参数及嵌套字段路径（如 x.value）的精确验证。现有 S0 会将部分带点字符串识别为原路径，不能为接入图表而全局放宽。随后按源码逐项接入空间工具的文件、坐标框架和有效空契约。继续保留原 239 候选总体、事件/缺件门槛与 Q008。

下一批标量来源链的验收范围先固定如下，具体参数表达须先形成版本化设计，再实施；本轮没有增加这些能力：

|工作|必须证明|合成反例|
|---|---|---|
|上游统计量引用|引用指向本会话先前成功调用的明确结果字段，并保留必要感知链|跨会话、未来步骤、失败调用、字段不存在、仅数值相等|
|公开常量角色|深度、运力等常量有公开输入依据，按工具参数分别验证，不能替代受测统计量|任意常量冒充面积/体积、缺来源、错参数角色|
|多级标量计算|每层来源均可回溯，缓存命中也保留同一证据含义|循环引用、越过中间失败、缓存丢失来源|
|组间一致性|G1 shadow 与 G2/G3 enforce 共用检查函数，旧 v1 行为与记录格式有回归|为新工具直接放行全部 calc、修改默认预算或提示词|
