现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T14 轨迹转换、严格指标、误差归因、R-ref 适配

遵守 `AGENTS.md`。本包在评测端，可以读 gold，但**不得**被网关侧导入（T11 的测试会检查）。

## 先读
- `docs/04_eval_spec.md` §2、§3、§5、§7
- `docs/02_contracts.md` §5.3、§6
- DORA 源码（只读）：`dora/evaluation.py`（`_flatten_trajectory`、`_build_trajectory_output_map`、`_match_path_arg`、`metric_parameter_accuracy`）、`dora/agent/runner.py`（`_write_result`、`extract_trajectory` 的输出格式）

## 要做的事
1. `eval/steps.py`：`Step` 数据类（04 §2）；`steps_from_gateway(session_dir)`（读 calls.jsonl 与 ledger）；`steps_from_dora_run(run_dir, question_id)`（R-ref：读 benchmark.jsonl 的 trajectory，工具名用 DORA 规则规范化，路径即真实路径）。
2. `eval/to_dora.py`：按 04 §3 生成 `dora_raw` 与 `dora_resolved` 两个变体；冻结清单中没有会话记录的题写 `missing_run`；输出前做断言。CLI `eval convert --run-id <id> --split <s>`。
3. `eval/roles.py`：04 §5.4 的路径角色。
4. `eval/strict.py`：04 §5.1–§5.5，包括：
   - 两种 LCS 回溯偏好（resolved 取最晚匹配，raw 取最早匹配）；
   - 参数比较表；
   - 全部指标（Strict-ParAcc（raw/resolved）、Exact-Class-Acc、Strict-GSD-Acc、Upstream-Wiring-Acc、Evidence-Validity、证据完成率、无依据断言率、可回答题误拒率、完成率），以及按组、按检查编号的 shadow 违规统计。
   - Evidence 相关的判定直接调用 `guards.answer` 的纯函数（评测端导入网关逻辑是允许的，反过来不行）。
   - CLI `eval strict --run-id <id>` → `eval_root/<run_id>/strict.json`（逐题明细 + 汇总）。
5. `eval/taxonomy.py`：04 §7 的误差归因（需要 R-gold 的答案与官方逐字段分数）。
6. CLI `eval official --run-id <id> --variant raw|resolved`：先确保金标准已过滤（T04），再调用 T04 的包装。

## 测试（新增）
- `tests/unit/test_to_dora.py`：合成会话记录 → 两个变体的记录结构；网关工具被剔除；REPLAYED 被剔除；REJECTED 保留；文件句柄答案被解析为路径；missing_run；重复 ID 断言。
- `tests/unit/test_strict_metrics.py`：
  - N-P0-01 的全部用例（classes [2]/[4]、GSD 0.5/1.36、另一原始路径、灾前/灾后对调、三项全错）：严格指标为 0（或相应参数不匹配）；
  - LCS 两种偏好在"同一工具调用两次，第一次错、第二次对"时分别对齐到首次与末次；
  - 角色判定：错接上游 → Upstream-Wiring 不匹配；
  - 占位符参数；Evidence-Validity 与无依据断言率；
  - 完全正确的轨迹全部为 1.0。
- `tests/dora/test_to_dora_official.py`（`dora` marker）：转换结果能被真实 evaluate.py 读取；金标准构造的轨迹逐题官方分为 1.0。
- `tests/unit/test_taxonomy.py`：每个分类各一个用例，并验证优先顺序。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m pytest -m dora
```

## 完成后
写 `docs/codex_reports/T14.md`。
