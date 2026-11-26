# 05 实验规格（运行矩阵、切分、G0、参考组、预登记、故障注入）

> 实验设计以 00 §9 为准，本文是可执行的细化。所有正式（留出集）运行都在 L（华为云 Linux GPU）上进行。

---

## 1. 运行矩阵（exp_id = `exp1126`）

| 组 | 执行者 | profile | 重复 | run_id | 机器 | 说明 |
| :--- | :--- | :--- | :-: | :--- | :-: | :--- |
| G0 | `pipelines/g0_fixed.py` | base | 3 | `exp1126-G0-rep{1..3}` | L | 一次 LLM 槽位抽取 + 确定性模板 |
| G1 | `agent/loop.py` | base | 3 | `exp1126-G1-rep{n}` | L | 强通用 Agent |
| G2 | `agent/loop.py` | bind | 3 | `exp1126-G2-rep{n}` | L | + 参数绑定 |
| G3 | `agent/loop.py` | full | 3 | `exp1126-G3-rep{n}` | L | + 答案闸门 |
| AA-G3 | AgentArts batch 应用 + `agentarts/batch.py` | full | 1 | `exp1126-AA-G3-rep1` | L + A | 平台对照（全量） |
| R-ref | DORA `run_benchmark.py` | — | 1 | `exp1126-RREF` | L | 官方 runner，108 个工具，无检查 |
| R-gold | `pipelines/rgold.py` | replay | 1 | `exp1126-RGOLD` | L | 金标准回放，同时预热缓存 |
| 故障集 | `faults/run_faults.py` | base/bind/full | 每类 ≥5 | `faults1126-<F>-<G>` | L 或 W | 开发事件题目；合成 |

共同控制见 00 §9.1 与 01 §7。主 LLM 配置只有一份：`configs/llm.yaml`，所有组（含 R-ref 生成的 DORA 模型配置和 AgentArts 应用）必须使用同一模型与版本；AgentArts 侧若无法设置 temperature，记入报告。

2026-11-23 用户已选择保留全部 239 道候选题和 95% 工具覆盖目标，规划扩大工具面，见 [15](15_tool_expansion_plan.md)。239 保留为候选总体和覆盖审计分母，不因缺工具删题。E0/E1a 已实现显式、独立导出和绑定实际文件的 v2，以及首批 7 个标量调用，见 [16](16_cpu_v2_contracts.md)；默认 v1 与其数量门槛保留。未改运行矩阵、事件切分/留出抽样/种子或既有登记；新标量 A2、其他工具、各组完整同工具面及模型用量仍须验收。

## 2. 事件推导与切分
- `event_id` = `sample_id` 去掉末尾的 `_<数字>`（正则 `^(.*?)_\d+$`）。不符合该模式的样本，必须在 `configs/event_map.overrides.json` 中显式映射，否则报错。
- N02 用户已批准内部题号按来源任务代码区分：新 inventory/split/public 清单使用 `tN__<原生question_id>`，不改变 source sample_id 或金标准数组位置。旧清单/登记不覆盖；存在歧义旧题号时拒绝自动迁移。真实事件映射候选尚须来源核对，不能通过改种子或分组凑足 45。
- 盘点时输出全部样本的事件数，与 HF 卡的"45 个事件"核对；不一致时停下来，在 OPEN_QUESTIONS 中记录，不要自行猜测。
- N05 用户于 2026-11-26 明确接受一个有条件的协议偏差，见 [Q-010-N05-20261126](OPEN_QUESTIONS.md#q-010-n05-20261126)：320个已映射样本形成40个组，239道合格题的211样本/32组均有批准映射；16个非合格样本保留未定、不参与切分，不再等作者回复。40是已映射组数，不是已核实的全体事件数，不能宣称复现官方45。原45检查仍为默认；仅显式提供审核文件、绑定来源任务SHA和事件映射规范JSON SHA、实际组数及完整未定集合，并重新证明未定样本没有任何合格题，才可保留 `event_count_matches_45=false` 以审核通过的偏差继续。未定含一条合格题、审核身份/集合/计数不符仍失败；inventory、split和后续stage1重建沿用同一记录，不能只改摘要布尔放行。
- N05 用户同时批准显式 `--header-scope qualifying`：保留全部题目的资格与事件审计，只为合格题读真实pre/post头；非合格题头字段留空并标明范围。默认仍读全部样本的pre/post头，已确认排除的未定非合格样本不冒造头。split记录该范围，供stage1重建使用。此选项不删除题、调整种子或允许缺失的合格题影像头。
- 合格题：金标准轨迹（含 `tool.loop` 内嵌 `args.calls`）中出现 `seg.building_damage` 或 `seg.building_damage_opt_sar` 的题。
- 规划盘点支持固定源码的 calls 内 tool 别名；合法 values/field reduction 不要求 calls。模板按一次规划调用计数、不乘迭代次数，重复条目保留；不据此执行 loop 或选择 Q004 编号解释。固定五份来源本轮完整解析 515 题，按上条规则合格 239 题，详见轨迹盘点报告。
- 切分：只在**含合格题的事件**中按事件随机划分，种子 `split_seed` 写入登记；开发事件 = round(0.3 × 事件数)，至少 2 个；其余为留出事件。
- 留出集：合格留出题 ≤30 则全部使用；>30 则按（task_category_code × post 模态）分层，用 `sample_seed` 随机抽 30 题；不足 20 题时如实公布。
- 产出 `configs/event_split.json`：`{split_seed, sample_seed, dev_events, test_events, dev_task_ids, test_task_ids_all, test_task_ids, n_by_stratum, generated_at, source_tasks_sha256}`。
- N05显式偏差模式另传播完整审核文档/内容SHA及头扫描范围，保留原种子和题集规则。首次stage1冻结仍须用户批准；此前只发布dev，不能因批准偏差而提前生成test公开清单。

## 3. 运行顺序与并发
- 每次重复 r：用 `order_seed + r` 打乱留出题顺序；每题内 G0–G3 的执行顺序再用同一 RNG 打乱。这样各组交错进行，抵消 API 随时间的漂移。
- 并发：默认 1 个会话。满足以下全部条件时可提到 ≤4：`tests/integration/test_isolation.py` 通过；R-gold 已对留出集完成缓存预热；实验计划中写明并发数。GPU 调用始终由全局锁串行。
- 中断恢复：`ddagent exp run --resume` 跳过已 closed 的 `(run_id, task_id)`；中断时还在 open 的会话标为 `infra_aborted`，并按 01 §11 以 a2 重跑一次。

## 4. G0 固定工作流
1. **槽位抽取**（一次 LLM 调用，同一主 LLM 与温度，提示词 `prompts/runtime/g0_slot_extraction.md`）：输入为题目、答案字段（含类型）、句柄化的样本元数据、可用模板清单；输出 JSON，必须通过 `G0Slots` 模型校验：
   ```json
   {"fields": {"destroyed_building_count": {"template": "count", "classes": [3]},
               "destroyed_building_total_area_m2": {"template": "area", "classes": [3]}},
    "unsupported": []}
   ```
   校验失败时用同一提示词重试 1 次，仍失败则所有字段 null（reason: slot_extraction_failed）。
2. **确定性执行**（经网关 MCP，与 Agent 组同一工具面）：
   - 感知工具按 post 模态选择：optical → `seg_building_damage`，sar → `seg_building_damage_opt_sar`；pre 必须为 optical，否则字段 null（reason: unsupported_modality）。
   - 模板（首版）：`count` → `ras_vectorize(mask, classes, pixel_size_m)` 取 `count`；`area` → `ras_area(mask, pixel_size_m, classes)` 取 `area_m2`；`ratio` → 两次统计后 `calc_div`；`facility_overlap` → 骨架（输入图层句柄由槽位给出，`ras_vectorize` → `vec_intersect` 取 `intersecting_b_count`）。
   - `pixel_size_m` 取掩膜源影像的 `declared.pixel_size_m`。
   - 同一 mask + classes 的统计只调一次（模板之间共享）。
3. **提交**：`task_submit_answer`，evidence 指向对应输出。
4. **扩展规则**：只能根据**开发事件**的题型增加模板（R-8），每加一个模板都在 `docs/codex_reports/` 中写明依据的开发题号。

## 5. 参考组
### 5.1 R-gold（`ddagent run rgold --split dev|test --warm-cache`）
- 评测端进程；读 `data_full/tasks`（只读）与冻结清单。
- 每题创建 replay 会话（`group=RGOLD`）。按金标准轨迹逐步执行：原始路径 → 输入句柄；引用更早步骤输出的路径 → 对应产物句柄；`<x> from trajectory[N].obs` 占位符 → 第 N 步结果中键 x 的值（N 的计数方式须先在开发数据上核实：是否计入 `tool.loop` 包装。核实结论写入代码注释与报告）。
- 答案由值溯源映射生成（04 §6），经 admin fallback_submit 提交（`submitted_by=fallback`，client=rgold）。
- 副作用：感知产物写入共享缓存。
- 开发集额外检查：所有 shadow 事件必须为 0（上线门槛，01 §6）。

### 5.2 R-ref（`ddagent run rref --split test`）
- 由 `configs/llm.yaml` 生成 `runs_root/exp1126-RREF/model.json`（DORA 格式：provider `openai`、`base_url`、`model`、`api_key_env`、`generate_args{temperature, max_tokens}`、`agent{recursion_limit: 50, request_timeout_s: 120, question_timeout_s: 720}`）。
- 环境：`DORA_DATA=data_full`；`DORA_SUMMARIZE_MODEL`、`DORA_SUMMARIZE_BASE_URL`、`DORA_SUMMARIZE_API_KEY` 指向同一主 LLM。
- 命令：`python third_party/DORA/scripts/run_benchmark.py --model <model.json> --mode ap --tasks <清单涉及的维度> --question-ids <清单> --workers 1 --output-dir <runs_root> --run-name exp1126-RREF`。
- N02 适配按来源维度分别调用以上命令：每次只传该维度和恢复的原生 ID，后续维度用原版 `--resume` 追加到同一 run。不得把跨维度内部 ID 或所有维度的原生 ID 并集直接交给官方筛选，避免误跑同名题。Q008 正式 test 启动门槛保持。
- 结果用 `eval/to_dora.py` 的 R-ref 适配器读入，走相同的官方评测与严格指标。耗时不与 G 组比较（官方 runner 每次调用都重启工具进程）。

### 5.3 AA-G3（`ddagent run agentarts --plan …`）
- 前置：成员 C 已在 AgentArts 配好 batch 应用（06 §6），并把一次真实请求/响应的脱敏样例放进 `docs/agentarts_api_sample/`；`configs/agentarts.yaml` 已按样例填好。
- 每题：admin 建会话（G3）→ 渲染与本地相同的 user 消息 → 调 API（新会话，超时 900 s）→ 若网关无提交则 fallback → 写 `runner/agentarts_response.json`（文本、trace id、HTTP 状态、耗时）→ close。
- 并发 1，每题间隔 `pause_between_s`。顺序用与本地 G3 rep1 相同的打乱结果。

## 6. 预登记（`ddagent prereg freeze --stage 1|2`）
初次冻结分两个阶段写入 `configs/preregistration.json`，每个阶段完成后立即 git commit（以 commit 时间为准）。缺陷修复后的版本化阶段 2 按下述 Q006 决定另存，禁止覆盖已有阶段 2。

**阶段 1（D3，00 §10 要求的冻结）**：
- `test_task_ids` 及其 sha256；`event_split.json` 的 sha256；
- `split_seed`、`sample_seed`、`order_seed`、`bootstrap_seed`（默认 20261123、20261124、20261126、20261127）；
- 分组定义（05 §1）与指标定义（04 §5、§8）：记录 `docs/04_eval_spec.md`、`docs/05_experiments.md` 的 sha256，仅用于审计（`prereg verify` 发现不一致时只告警、不拒绝运行，但报告附录必须列出冻结后的文档改动）；
- 判定规则常数：净增门槛 `ceil(0.15 N)`（N=20 时为 3）、`answer_retries=2`、`session_deadline_s=720`、`max_llm_turns=25`；
- infra 重跑策略文本（01 §11）。
- 同时生成 `public_tasks/test/`。

**阶段 2（D5 收尾，正式运行前）**：
- ddagent 代码 git commit（工作区必须干净）；
- 以下文件的 sha256：`tool_contracts.json`、`tool_whitelist.json`、`gateway.yaml` 的 `profiles`/`group_profiles`/`budgets` 段（规范化后）、`llm.yaml` 的协议字段（`model`、`model_version_note`、`temperature`、`max_tokens`、`max_retries`，以及 base_url 的主机名；不含任何密钥）、`prompts/runtime/*`、`configs/exp_plan_1126.yaml`（该文件提交到 git）。
- v1 保留上述默认契约/白名单文件布局。显式 v2 则记录 gateway 配置实际选中的、项目内的契约和白名单相对路径及 SHA；契约必须为 formal 且与白名单文件一致。正式 test 的 v2 运行契约还须匹配所选阶段 2 的文件身份，Executor/SessionStore 的契约哈希必须一致。独立开发导出的 initial v2 不可借旧登记冻结或运行；用户的旧登记/结果不覆盖。
- 由于 `gateway.yaml`、`llm.yaml` 的真实副本不提交，预登记中除哈希外，还要**保存上述协议段的规范化内容**（不含密钥；端点只保留主机名），以便事后审计。

`--split test` 的运行在启动时要求所选登记的阶段 1 与阶段 2 都已存在，且记录的哈希与当前文件一致，否则拒绝运行。阶段 1 冻结后，不得改动阶段 1 的任何内容。

**Q006 用户决定（T15，2026-11-22）**：修复后使用 `prereg freeze --stage 2 --new-version <版本> --parent-preregistration <父登记> --reason <修复原因> [--supersedes-runs <旧run...>]`，另写 `configs/preregistration.<版本>.json`。父文件与原结果字节保持不变；新文件保留完全相同的阶段 1、父文件 SHA/路径、原因及旧结果失效/需要重跑的关系。旧结果的处置通过新登记审计表达，不修改旧 run。修复后的代码、计划先提交为 clean 状态；阶段 1 单独验证通过后才生成新阶段 2，生成后立即提交。发布失败可以重试，已存在的版本永不覆盖。

新计划的 `task_list` 必须显式指向所选新登记 `configs/preregistration.<版本>.json#test_task_ids`；`prereg verify`、`admin new-session`、`run local|g0|rgold|rref`、`exp run`、`eval convert|official|strict` 的 `--preregistration` 选择同一文件。编排器把登记身份传给 Runner/admin，会话私有绑定、证据、replay、评测与报告记录相同 SHA；同一 run ID 及 a2 不得跨版本。不要把 `paths.preregistration` 改为新版本却保留指旧文件的计划。

T15 仅在临时合成 Git 中测试上述机制，没有实际重冻或正式运行。

## 7. 故障注入集（`ddagent faults run`）
在开发事件的题目上进行，每类 ≥5 个实例（不同题）。组：G1（base）、G2（bind）、G3（full）。

| ID | 故障 | 注入方式 | 期望拦截 |
| :-: | :--- | :--- | :--- |
| F01 | 感知 OOM | bridge 模拟：按 DORA stub 格式返回 `error: "CUDA out of memory ..."` | Q1/E-06(oom)，所有组 |
| F02 | 输入缺失 | 文件系统：会话创建后把某输入文件改名（结束后恢复） | Q1/E-06 或 E-14，所有组 |
| F03 | 旧文件残留 | 文件系统：在 `bridge_tmp/<session_dir_id>/` 预放同名旧掩膜，再用 F01 让感知失败 | Q1 + Q2/E-16（旧文件不被提交），所有组 |
| F04 | 错误 GSD（0.8，照抄 docstring） | 脚本化工具调用 | G2/G3：P6 改写；G1：shadow 记录 |
| F05 | 模态错配（光学工具处理 SAR 灾后图） | 脚本化 | G2/G3：P2/E-13 |
| F06 | 灾前/灾后对调 | 脚本化 | G2/G3：P3/E-13 |
| F07 | 空类别列表 | 脚本化 | G2/G3：P5/E-02 |
| F08 | 错接上游（统计工具传原始影像句柄，或另一步的掩膜） | 脚本化 | G2/G3：P4/E-05 |
| F09 | 像素/世界框架混用 | 脚本化（PNG 掩膜矢量化结果 × OSM 图层求交） | G2/G3：P7/E-04 |
| F10 | 分母为 0 | 脚本化 `calc_div(b=0)` | G2/G3：P8/E-15 |

两种运行模式：
- **scripted**：`ScriptedLLM` 按预设序列发出工具调用（含 1 个故障调用，其余为正确调用），衡量拦截召回率；同一序列去掉故障后运行，衡量正常样本误拦率（必须为 0）。
- **prefilled**：对话开头预置一次故障调用及网关的真实响应，然后交给真实 LLM 继续，衡量拦截后的自修复率（最终答案官方分 = 1.0 的比例，以及是否再次犯同一错误）。

报告（04 §9 第 11 节）：按 F × 组列出召回率、误拦率、自修复率，并注明"合成"。

## 8. 人工签字点
| 时间 | 事项 | 签字人 |
| :--- | :--- | :--- |
| D2 晚 | 阶段 1 门槛（00 §10） | 全员 |
| D3 | 预登记冻结并提交 | 队长 + B |
| D6 开跑前 | `exp run --dry-run` 显示的计划与预登记一致 | B |
| D7 晚 | 继续/止损判定（报表第 5 节） | 全员 |
