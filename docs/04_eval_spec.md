# 04 评测规格（转换、官方评测、严格指标、统计、报表）

> 评测端代码位于 `src/ddagent/eval/`，**允许**读取 gold；网关相关代码**禁止**导入本包（01 §8）。

---

## 1. 输入与输出
- 输入：`runs_root/<run_id>/…`（网关记录 + runner 记录）；`gold_root/<frozen_list_sha>/`（整样本过滤后的金标准）；`public_tasks/<split>/`；冻结清单（`configs/preregistration.json`）。
- 输出：`eval_root/<run_id>/{dora_raw,dora_resolved}/<task_stem>/benchmark.jsonl`、`eval_root/<run_id>/official_{raw,resolved}.json`、`eval_root/<run_id>/strict.json`、`artifacts/benchmark_<exp>.{md,json}`。
- `task_stem` 与 DORA `TASKS` 一致：`t1_perception_and_assessment`、`t2_spatial_relation_analysis`、`t3_operational_planning`、`t4_multi_temporal_reasoning`、`t5_multi_modal_report_synthesis`。由 `task_category_code` 或来源文件决定，盘点时写入公开清单。
- N02 身份修复：新项目 task_id 为 `tN__<原生question_id>`，sample_id 保留原值；来源维度参与所有金标准、轨迹和评分定位。原生 ID 不再被当作跨维度全局唯一键。旧无前缀清单仅在可唯一回映射时读取，歧义拒绝；不迁移/覆盖旧产物或登记。

## 2. 内部 Step 表示（`eval/steps.py`）
```python
@dataclass
class Step:
    idx: int                 # 会话内 step_idx
    tool: str                # DORA 点号名
    status: str              # SUCCEEDED/FAILED/REJECTED/REPLAYED
    executed_or_cached: bool # 真正执行或缓存命中
    args_raw: dict           # 句柄原样
    args_resolved: dict | None
    outputs: dict[str, str]  # 输出键 -> 内部路径（仅 SUCCEEDED）
    values: dict             # raw_output 中的非路径值
```
网关记录、R-gold 记录、R-ref（DORA 格式）都要转换成 `list[Step]`；R-ref 的 args_raw 与 args_resolved 相同。

## 3. 转换为 DORA `benchmark.jsonl`（`eval/to_dora.py`）
每题一行，字段与 DORA `_write_result` 相同：
```json
{"question_id": "...", "task_scoped_question_id": "<task_category>::<question_id>", "task_category": "...",
 "task_category_code": "...", "sample_id": "...", "worker_id": 0, "question": "...",
 "predicted_answer": {...} | null, "error": null | "...", "trajectory": [...], "elapsed_time": 0.0,
 "timestamp": "..."}
```
- **trajectory**：只包含 DORA 工具调用（网关自有工具剔除），保留所有状态（含 REJECTED、FAILED；REPLAYED 剔除，因为它在 Agent 视角是一次重复）。每步写 `{"call": "<alias>(<参数名逗号分隔>)", "args": {...}, "obs": [{"text": "<json 字符串>"}]}`：
  - `dora_raw` 变体：args = `llm_raw_args`，其中句柄按 §3.1 映射为路径；
  - `dora_resolved` 变体：args = `resolved_args`（未执行的调用回退为 raw）；
  - obs = SUCCEEDED 时为 `raw_output`（内部路径），否则为 Observation 中的 error 对象。DORA 的 `_build_trajectory_output_map` 会从 `{"text": …}` 中解析出输出路径。
- **句柄映射（§3.1）**：`@in.*` → 公开清单中的 `rel_path`（与金标准 input_data 写法一致）；`@s<k>.<key>` → 该产物的内部绝对路径；找不到的句柄保留原字符串。
- **predicted_answer**：取最后一条被接受的提交（`accepted`/`accepted_unverified`）；没有则取最后一条 fallback；都没有则为 null。答案中的文件句柄替换为内部路径（用于 polygon_iou）。
- N06的fallback_from_last_submit仍按上述最终回执选答案。离线读取先校验fallback.json权威来源及其answer/evidence整对象SHA、最后持久Agent调用、最终未验证回执、bundle与replay一致；Runner镜像存在时也须一致。只在存在此策略时把fallback.json、证据bundle、可选镜像加入输入fingerprint，在conversion和报告中保存fallback_provenance；不向官方benchmark记录添加自造字段，不改旧无策略转换字节。
- **error**：会话状态为 expired/infra_aborted/aborted 时写 `"<state>: <reason>"`。
- 冻结清单中有、但没有会话记录的题：写 `predicted_answer=null, error="missing_run", trajectory=[]`。
- 输出前断言：每个 task_stem 文件中的 question_id 集合 = 清单在该维度子集恢复后的原生 ID 集合；不得有同维度重复。输出的 sample_id、question_id 和 task_scoped_question_id 维持原版 DORA 语义；转换记录与项目报告保留内部唯一 task_id。

## 4. 官方评测包装（`eval/official.py`、`eval/gold_filter.py`）
1. **金标准过滤**：从 `data_full/tasks/*.json` 取出包含清单内任一题的**整个样本**（不在样本内删减 tasks，避免序号漂移），写入 `gold_root/<清单哈希前 12 位>/`。同一样本中清单外的 task 照常保留。
2. **调用**：`python third_party/DORA/scripts/evaluate.py --run <eval_root>/<run_id>/dora_<variant> --tasks-dir <filtered> --output <eval_root>/<run_id>/official_<variant>.json`。子进程环境设 `PYTHONUTF8=1`，保持默认容差。
3. **解析**：读 `full.<dim>.tasks[*]`，按 `(dim, sample_id, task_idx)` 映射回项目内部 task_id，**只保留清单内题**的 `task_score`、`field_scores`、`t_any`、`t_ord`、`t_em`、`par_acc`、`eff`。跨维度同原生题号分别保留；同维度重复仍报错，旧无前缀 ID 歧义报错。忽略维度均分与 DORA 总分。
4. **自检**：`evaluate.py --sanity --tasks-dir <filtered>` 全为 1.0；`ddagent eval selftest` 用 3 道开发题的金标准轨迹构造运行目录，逐题应为 1.0。
5. **N-P0-01 留档**：`tests/dora/test_official_metric_leniency.py` 用 00 附录 C 的用例调用 `dora.evaluation.metric_parameter_accuracy`，断言已知的宽松行为（classes [2]、GSD 0.5、另一原始路径、灾前/灾后对调都为 1.0；classes [1] 为 2/3）。`python -m ddagent eval np001` 把结果写入 `artifacts/n_p0_01_repro_log.txt`（解除阻塞项 B-01）。

## 5. 严格指标（`eval/strict.py`、`eval/roles.py`）
### 5.1 金标准步骤
展开金标准 `trajectory`：跳过 `tool.loop`/`tool.reduce` 包装（与 DORA `_flatten_trajectory` 相同），工具名用 DORA 规则规范化为点号名。

### 5.2 对齐
- 预测序列：`resolved` 变体取 `executed_or_cached` 为真的 DORA 调用；`raw` 变体取所有 DORA 工具调用（含 REJECTED，不含 REPLAYED）。
- 用工具名做 LCS。回溯偏好：`resolved` 取**最晚**的匹配（反映修正后的最终调用）；`raw` 取**最早**的匹配（反映首次尝试）。实现：标准 DP；"最晚"从表尾回溯、遇到匹配即取；"最早"在反转序列上做同样处理。
- 得到 `align: gold_idx -> pred_idx`。

### 5.3 参数比较（逐个金标准参数）
| 参数类型（按 contract kind 优先，其次按金标准值类型） | 严格匹配条件 |
| :--- | :--- |
| `classes`，或整数列表 | 集合相等（忽略顺序与重复） |
| `gsd`、`distance_m`，或 float | pred > 0（gsd/distance）且 \|p−g\| ≤ 0.01·\|g\|（g = 0 时 \|p\| ≤ 1e-9） |
| int（非 classes） | 相等 |
| bool | 相等 |
| 路径 | 角色相等（§5.4） |
| 金标准占位符 `<x> from trajectory[N].obs` | 预测值与"对齐到金标准第 N 步的预测调用"输出中键 x 的值相等（数值相对误差 ≤1e-6）；N 未对齐则不匹配 |
| 其他字符串 | 按 DORA `normalize_string` 规范化后相等（复制函数并做一致性测试） |
| list / dict | 按上述规则递归 |

### 5.4 路径角色
- 金标准值：等于样本某个输入 `rel_path`（先比完整字符串，再比 basename）→ `("in", keypath)`；等于更早某个金标准步骤 obs 中某键的路径 → `("out", gold_step, key)`；否则 `("unknown", value)`。
- 预测值：输入句柄或输入路径 → `("in", keypath)`；产物句柄或产物路径 → `("out", align⁻¹(producer_step), output_key)`；产出步骤未对齐时为 `("out", None, key)`。
- 相等条件：两者都不是 unknown，没有 None，且完全相同。

### 5.5 指标定义
| 指标 | 定义 | 汇总 |
| :--- | :--- | :--- |
| Strict-ParAcc | 对每个金标准步骤：已对齐则取严格匹配的参数占比，否则为 0（无参数的步骤已对齐即为 1）；按步骤取平均 | 每题一个值，再对题取平均；raw 与 resolved 两版 |
| Exact-Class-Acc | 已对齐、且金标准含 `classes` 的步骤中，classes 严格匹配的比例 | 微平均（全部步骤） |
| Strict-GSD-Acc | 已对齐、且金标准含 `pixel_size_m` 的步骤中，GSD 严格匹配的比例 | 微平均 |
| Upstream-Wiring-Acc | 已对齐步骤中，金标准角色为 `("out", …)` 的路径参数里，角色相等的比例 | 微平均 |
| Evidence-Validity | 非 null 数值字段中，evidence 能解析到 SUCCEEDED 调用的值、且与提交值一致（≤0.1%）的比例 | 微平均 + 每题 |
| 证据完成率 | 非 null 数值字段中，同时满足 Evidence-Validity 与 A2 链路规则的比例（复用 `guards.answer` 的纯函数） | 微平均 |
| 无依据断言率 | 非 null 数值字段中，满足任一条的比例：evidence 链上有 FAILED/空信封调用；或既无有效 evidence、会话中也找不到数值相等的 SUCCEEDED stat 输出 | 微平均 |
| 可回答题误拒率 | DORA 原题中，以 null + reason 提交的答案字段数 / 答案字段总数 | 微平均 |
| 完成率 | 有被接受或 fallback 提交、且会话未 expired/infra_aborted 的题 / 全部清单题 | 每组 |

v2 scalar_flow 的来源和终端字段检查与在线共用 has_answer_chain；eval strict 使用 --contracts 指定实际契约并匹配关闭会话的环境回执，不能用默认 8 工具表解释扩展调用。详见 [17](17_scalar_provenance.md)。

另报 shadow 违规统计：按组、按检查编号统计 `shadow_events` 数量（例如 "G1 中 P6 违规 37 次"）。这是 G2 收益的机制证据。

## 6. R-gold 答案的值溯源映射（`pipelines/rgold.py`）
对每个答案字段，在金标准轨迹各步的 obs 中查找等于金标准 final_answer 值的位置（数值相对误差 ≤1e-9；dict 逐键；字符串完全相等）：
- 唯一命中 → 记为 `(gold_step, key_path)`，R-gold 答案取本次回放对应步骤的同一位置；
- 多处命中 → 取最后一步；
- 无命中 → 该字段为 null，记 `unmapped`（报告中列出数量）。

映射只在评测端计算、只用于 R-gold，**不得**进入任何 G 组的上下文。

## 7. 误差归因（只针对官方分 <1.0 的题，按顺序取第一个命中）
1. `infra`：最终 attempt 为 infra_aborted，或有 error。
2. `timeout`：会话 expired，或没有任何提交。
3. `fake_success`：存在"无依据断言"字段。
4. `perception`：逐字段看，提交值与 R-gold 答案按 DORA 官方容差判定一致，且 R-gold 本身未得满分。
5. `planning`：金标准工具集合不是预测已执行工具集合的子集。
6. `parameter`：存在已对齐步骤的 classes/GSD/接线严格不匹配。
7. `other`。

## 8. 统计（`eval/stats.py`）
- `score(g, r, t)`：组 g、第 r 次重复、题 t 的官方 task_score；`solved = score == 1.0`。
- `stable(g, t) = Σ_r solved ≥ 2`（共 3 次重复）；`pass^3(g)` = 3 次都解决的题占比。
- 翻转数 `F(g)` = 三对重复（1-2、1-3、2-3）中 solved 状态不同的题数，取平均。只作参考。
- 净增 `Δ(g_a, g_b) = #{t: stable_a ∧ ¬stable_b} − #{t: stable_b ∧ ¬stable_a}`。
- McNemar 精确检验：b、c 为上式两项，`scipy.stats.binomtest(b, b+c, 0.5).pvalue`（双侧）；b + c = 0 时 p = 1。
- 按事件聚类的配对 Bootstrap：以留出事件为单位有放回重抽（每次抽的事件数等于原事件数），统计量 = 重抽题集上"各题 3 次重复均分之差"的平均；10,000 次；种子取预登记中的 `bootstrap_seed`；报 2.5%/97.5% 分位数。
- 比较对：G2−G1（核心）、G3−G2、G0−G2、AA-G3−G3（平台对照，用 AA 的 1 次与本地 G3 第 1 次重复配对，另报与本地 3 次均值的差）。

## 9. 报表（`eval/report.py` → `artifacts/benchmark_<exp>.md` 与 `.json`）
固定章节：
1. 运行概况：版本快照、预登记哈希、题数/事件数、日期、机器。
2. 主结果：组 × {官方分均值（3 次极差）、稳定解决数、pass^3、F、完成率、infra_aborted 次数}。
3. 严格指标：raw / resolved 两张表。
4. 配对比较：净增、McNemar p、Bootstrap 95% 区间。
5. 继续/止损自动判定：逐条对照 00 §9.6 输出 PASS/FAIL 及依据（每条后留"人工签字"一栏）。
6. 误差归因：分类计数，及与 R-gold 的对照。
7. 关键错误与 shadow 违规：按检查编号分组统计。
8. 成本与耗时：token、费用、墙钟（冷启动/热运行/缓存命中分列）。
9. AgentArts 平台对照：逐题分差、fallback 提交率、超时率、工具调用数差异。
10. R-ref 对照（官方 runner）。
11. 故障注入集（标题注明"合成，不计入基准分"）。
12. 附录：清单哈希、未映射字段、infra 重跑记录、环境差异。

所有表都同时写入 JSON，便于复核；报表中的数字只从 JSON 生成，不手填。

## 10. AgentArts Trace（可选）
若成员 C 能导出 Trace JSON，`eval/agentarts_trace.py` 只做一致性核对：网关记录中该会话的每次调用都应出现在 Trace 中（按工具名与时间顺序）。不一致只报告，不修正评测数据。
