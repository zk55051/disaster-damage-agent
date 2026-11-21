现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T04 官方评测包装、金标准过滤、N-P0-01 留档

遵守 `AGENTS.md`。本任务只做"如何正确调用官方 evaluator"，严格指标留给 T14。

## 先读
- `docs/04_eval_spec.md` §3、§4
- `docs/00_final_integrated.md` §8、附录 C
- DORA 源码（只读）：`scripts/evaluate.py`、`dora/evaluation.py` 中的 `load_predictions`、`evaluate_dimension`、`run_evaluation`、`metric_parameter_accuracy`、`normalize_string`、`score_scalar`

## 要做的事
1. `src/ddagent/eval/dora_compat.py`：带出处地复制 `normalize_string`、`normalize_tool_name`、`_flatten_trajectory` 的逻辑，以及 `TAU_R=0.2`、`TAU_A=1.0` 常数；`tests/dora/test_eval_dora_compat.py` 与真实函数逐一比对。
2. `src/ddagent/eval/gold_filter.py`：`filter_gold(data_full_tasks_dir, task_ids, out_root) -> Path`。实现 04 §4 第 1 条：只按**整样本**过滤，输出到 `out_root/<清单 sha256 前 12 位>/`，文件名与 DORA 的 `TASKS` 一致；没有题的维度不写文件。同时写 `filter_manifest.json`（清单、样本数、每维度题数、源文件 sha256）。
3. `src/ddagent/eval/official.py`：
   - `run_official(run_dir, tasks_dir, out_json, sanity=False)`：用子进程调用 `python third_party/DORA/scripts/evaluate.py`（环境 `PYTHONUTF8=1`，默认容差），返回解析结果。
   - `parse_official(out_json, task_ids) -> dict[task_id, TaskScore]`：按 04 §4 第 3 条解析。`question_id` 由 `<sample_id>_task<task_idx>` 拼回；清单内的题在结果中缺失时抛错。
   - 写一个可复用的 benchmark.jsonl 记录构造函数 `make_record(question_meta, predicted_answer, trajectory, error, elapsed)`（字段见 04 §3），供 T06/T14 使用。
4. CLI：
   - `eval np001`：调用 `dora.evaluation.metric_parameter_accuracy`，跑 00 附录 C 的全部用例（单步 7 个用例 + 灾前/灾后对调的两步用例），把用例、返回值、预期、是否一致、DORA commit 写入 `artifacts/n_p0_01_repro_log.txt`（需全量环境）。
   - `eval selftest --task-ids <3 道开发题>`：对过滤后的金标准跑 `--sanity`；再用金标准轨迹与答案构造一个运行目录并评测，逐题应为 1.0（需真实数据，由人执行）。

## 测试（新增）
- `tests/unit/test_gold_filter.py`：合成金标准上整样本过滤、清单外的 task 保留在样本中、哈希目录名、manifest 内容。
- `tests/unit/test_official_parse.py`：用手工构造的 eval.json（结构照 `run_evaluation` 的返回值加 `summary_table`）测试解析、缺题报错、只取清单内题。
- `tests/dora/test_official_metric_leniency.py`（`dora` marker）：断言已知的宽松行为——classes [2]/[4]、GSD 0.5/1.36、另一原始路径、三项全错、灾前/灾后对调的 ParAcc 都为 1.0；classes [1] 为 2/3。测试 docstring 写明"这是对上游已知行为的回归测试，不是我们的期望"。
- `tests/dora/test_official_run.py`（`dora` marker）：在合成金标准上真实调用 evaluate.py：`--sanity` 全为 1.0；构造的运行目录逐题 1.0。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest              # W，轻量
D:\anaconda3\envs\ict\python.exe -m pytest -m dora      # W 或 L，全量环境
D:\anaconda3\envs\ict\python.exe -m ddagent eval np001  # 全量环境；把日志提交
```

## 不要做
- 不要用 DORA 的维度均分或 DORA 总分作为结果。
- 不要在样本内部删减 tasks。

## 完成后
写 `docs/codex_reports/T04.md`，附上 `artifacts/n_p0_01_repro_log.txt` 的摘要（这能解除阻塞项 B-01）。
