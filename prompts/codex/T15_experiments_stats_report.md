现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T15 实验编排、R-ref 运行、统计、报表

遵守 `AGENTS.md`。本任务把前面的部件串成可一键执行、可中断恢复、结果可审计的实验流程。

## 先读
- `docs/05_experiments.md`（全文）
- `docs/04_eval_spec.md` §8、§9
- `docs/01_architecture.md` §11
- `configs/exp_plan_1126.example.yaml`

## 要做的事
1. `experiments/plan.py`：实验计划模型（字段以 example 为准，`extra="forbid"`），以及 `expand_plan(plan, task_ids) -> list[RunUnit]`：
   - `RunUnit = (rep, order_idx, task_id, group, run_id)`；
   - 每次重复按 `order_seed + rep` 打乱题目顺序，每题内的组顺序用同一 RNG 打乱（05 §3）；
   - 结果完全确定，可用测试复现。
2. `experiments/orchestrator.py`，CLI `exp run --plan <yaml> [--dry-run] [--resume] [--only-groups G1,G2]`：
   - 启动前：`prereg verify`（split 为 test 时必须通过）；检查网关 `/healthz`；检查 R-gold 缓存预热是否完成（计划要求时；只读取 R-gold 写出的摘要文件 `artifacts/rgold_<run_id>_summary.json`，不读金标准）；
   - `--dry-run`：打印并保存 `artifacts/exp_plan_expanded.json`（全部 RunUnit、预估调用数、预登记哈希），不执行任何运行；
   - 执行：按 RunUnit 顺序调用 G0（T13）或 Runner（T12）；并发数取计划中的值（>1 时检查 05 §3 的三个条件）；
   - `--resume`：跳过 index.jsonl 中已 closed 的 `(run_id, task_id)`；把残留的 open 会话标为 `infra_aborted`；
   - infra 重跑（01 §11）：每个 `(run_id, task_id)` 最多以 a2 重跑一次，写入 `artifacts/infra_reruns.jsonl`；
   - 进度与错误写入 `logs/exp-<exp_id>.log`。
3. `experiments/rref.py`，CLI `run rref --split test`：按 05 §5.2 生成 DORA 模型配置并运行官方 runner（子进程；`DORA_DATA=data_full`；`DORA_SUMMARIZE_*` 指向同一主 LLM；`--workers 1`；输出到 `runs_root/<exp>-RREF`）。完成后用 T14 的 R-ref 适配器生成严格指标。
4. `eval/stats.py`：04 §8 的全部统计量（solved、stable、pass^3、F、净增、McNemar 精确检验、按事件聚类的配对 Bootstrap，种子取自预登记）。
5. `eval/report.py`，CLI `exp report --exp exp1126`：
   - 收集各 run 的官方分（raw 与 resolved 两个变体）、严格指标、R-gold、R-ref、AA-G3（若有）、故障集（若有）；
   - 按 04 §9 的固定章节生成 `artifacts/benchmark_exp1126.json`，再从 JSON 渲染 `artifacts/benchmark_exp1126.md`（md 中的数字只能来自 JSON）；
   - 第 5 节按 00 §9.6 自动判定，逐条给出 PASS/FAIL 与依据，并留"人工签字"栏。
6. 预登记阶段 2 需要计划文件的哈希：确保 `prereg freeze --stage 2` 把 `configs/exp_plan_1126.yaml` 纳入（如 T03 未包含，在此补上）。

## 测试（新增）
- `tests/unit/test_plan.py`：展开结果确定；不同 rep 的顺序不同；每题内各组都出现一次。
- `tests/integration/test_orchestrator.py`（ScriptedLLM + FakeBridge 网关 + 迷你 dev 集）：dry-run 不产生会话；正常运行；中途"杀掉"后 `--resume` 能补齐；模拟一次 infra 故障后以 a2 重跑并被记录；test split 在没有预登记时被拒。
- `tests/unit/test_stats.py`：McNemar 与 `scipy.stats.binomtest` 的手算结果一致；b+c=0 时 p=1；Bootstrap 在相同种子下可复现，且区间包含真实差值（合成数据）；pass^3 与 F 的小例子。
- `tests/unit/test_report.py`：用合成结果 JSON 生成报告，章节标题齐全（快照）；判定逻辑的 PASS/FAIL 用例。
- `tests/unit/test_rref_config.py`：生成的 DORA 模型配置字段正确（与 DORA `configs/models/*.json` 的格式一致；`question_timeout_s=720`）。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
python -m ddagent exp run --plan configs/exp_plan_1126.yaml --dry-run       # 由人在 L 上执行
```

## 完成后
写 `docs/codex_reports/T15.md`，附 dry-run 的摘要（若已执行）。
