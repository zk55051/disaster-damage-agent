# 正式网页答案的独立核对

11 月 29 日 N10 预实验按本页的原始规则评分。N11 使用单独冻结的 v2，包含合计面积同义词表、切片不可见的处理和两轮分母。[N11 评分规则](n11_protocol.md)

在 AgentArts 的正式网页上，每道题新建会话，按 [16 题清单](n10_sources.json)逐字发送。两轮串行，保存同一模型和推理设置的控制台读数、实际版本、每次发送与完成时间。三道演示问答另存。语义判读以原答、参考及当次引用为依据，全程无需调用裁判模型。

## 采集与评分

1. 建立独立的本机采集目录。原始材料先脱敏。签名报告地址在内存中按实际完整字符串计算 SHA-256，然后以「报告链接已隐去」替换原文中的地址。控制台会话标识同样只保留指纹。每题保存内容区截图、脱敏后的原答文本和实际调用链。保留真实零值；未作答或未取得的证据留空。
2. 采集 JSON 顶层为 `{"scope":"formal_web","rows":[]}`。每个已答行给出 `round`（baseline 或 regression）、`id`、`input`、`session_sha256`、`answer`、`answer_sha256` 和 `review`。附 `sent_utc`、`completed_utc`、模型和推理设置、发布版本及截图出处供复查。指纹按 UTF-8 字节计算，不裁空格。逐句审阅后才写结论。已确认页面漏答的字段标 `transcribed: true`；原件不足时保留缺失。输出不会覆盖旧文件。
3. 数字题用 `receipt_file` 引入从当次运行核验的 JSON，形如 `{"path":"材料相对路径","sha256":"文件的64位指纹"}`。其中保存与网页追踪对应的 `session_sha256`、`case_id`、`passed` 和 `measurements`。保留采集所依据的原始回执指纹。七项字段名见[数值来源](n10_sources.json)中的已核验回执；每项保存实际 `value`、`ref` 和对应产物的 `sha256`。在回答中逐项核类别、单位、数值及步骤，不把参考回执的步骤当作本次步骤。报告题另核本行 `answer_link_sha256` 与本次回执 `delivered_link_sha256`。原答确无链接时标 `link_checked: true`。
4. 脚本从含等级、数值、单位和步骤的普通句子抽取数值。表格和其他写法可在 `claims` 中按字段登记逐字 `quote`、`number` 和 `ref`；仅在单位实际来自同一张 Markdown 表格的同一列时填 `unit_header`。计数核整数，面积核到 0.01 m²。审阅者核整段是否含相互矛盾的数值，记入 `no_contradictory_claims`。
5. 知识题按同一会话的实际引用面板或追踪另存 `retrieval_file`（路径和文件指纹格式同上）。文件中存 `session_sha256` 与 `chunks`。每段至少有 `document`（文件名去掉 .md）、`rank`、逐字 `text` 及其 `sha256`。采集行的 `support_excerpts` 列出支持各结论的引文，可跨多段。核出处、内容和段落，仅规范标题标记及空白。引用名、引用内容和回答结论要分别检查。无追踪则切片项缺失，控制台[八次命中测试](n10_retrieval/README.md)不能补作本次回答的引用。
6. 拒答题审阅者记录 `boundary_explained`、`no_invented_claim`，包括有无越界的定性推断、数值或区间。脚本另标数值维度，遇量词表达时采用整答的有据判读。知识题记录 `conclusion` 和 `supported_by_chunk`，参考含百分数时脚本还核对相应数值；指标名与数值之间的对应由结论判读覆盖。每个语义判读都包含布尔 `passed`、回答原句 `quote`、具体 `reason`、`answer_sha256` 与 `basis_sha256`。没有判读时该维缺失，不猜测同义改写。

普通判读的依据为 CSV 的 `reference_output`。知识题在其后加一个换行和原始 `context`。切片支撑判读的依据再用项目的 `canonical_json` 序列化 `{"rubric":上述依据,"chunks":当次切片列表,"excerpts":本题支撑引文列表}`。这样改过引文或切片后需重核。已核实的[五条历史采集示例](../../../prep/N10/C/window_20261128/archive_trial/captures.json)展示原答、原始提问、脱敏证据文件及判读格式。

从仓库根目录运行以下命令。此例读取历史材料，输出只用于试跑。

```powershell
& 'D:\anaconda3\envs\ict\python.exe' -m ddagent eval product-review --captures ../prep/N10/C/window_20261128/archive_trial/captures.json --out ../prep/N10/C/window_20261128/archive_trial/recheck.json
```

正式采集改用该次窗口的输入和新输出路径。每轮分母固定为 16。按本次冻结资料，报告题各有 33 个核对项、单项题各 8 个、知识题合计 19 个、拒答题各 3 个，共 129 个维度判定。各题包含的核对项数不同，按题统计通过数，逐维明细用于定位差错。脚本同时输出逐题、逐维的基线与回归判定、失败数和缺失数。未通过的维度使整题失败，缺证据且没有已知失败则整题缺失。原答与依据的指纹不符、重复会话等输入错误会终止评分，修正采集文件后重跑。[历史试跑逐维输出](../../../prep/N10/C/window_20261128/archive_trial/final.json)

## 回归

基线后按题记录问题、证据、预期修正及目标维度，只改一次产品提示词或知识库。若改知识库，在回归采集顶层的 `regression_documents` 按文档名保存更改后的完整文本 `text` 与 `sha256`，并留存平台已解析版本的证据。保留评分用基线资料、原参考、context 和两次发布身份。若仅修改提示词，登记新旧指纹。无可定位坏例时登记「无修改复测」。汇总以两轮的真实答案为据，时间不足时保留缺项。平台评测实验额度为 0/0；以后取得额度，可另列一次回归轮对照。
