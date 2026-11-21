现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T13 G0 固定工作流、R-gold 金标准回放、缓存预热

遵守 `AGENTS.md`。G0 回答"写几个模板是否就够"；R-gold 用于区分感知误差与 Agent 误差，同时预热感知缓存，也是 Pre-Guard 上线门槛（开发集 0 违规）的检验工具。

## 先读
- `docs/05_experiments.md` §4、§5.1
- `docs/04_eval_spec.md` §6
- `docs/01_architecture.md` §5.6、§6
- `prompts/runtime/g0_slot_extraction.md`

## 要做的事
### G0
1. `pipelines/g0_templates.py`：`G0Slots` 模型（05 §4 的 JSON 结构，与 `prompts/runtime/g0_slot_extraction.md` 中写给模型的格式一致）：
   - `template` 取值 `count`/`area`/`ratio`/`facility_overlap`；
   - `count`/`area` 需要 `classes`（非空整数列表）；
   - `ratio` 需要 `numerator` 与 `denominator`，各为 `{"template": "count"|"area", "classes": [...]}`；
   - `facility_overlap` 需要 `layer`（一个 `@in.*` 矢量句柄）与 `classes`；
   - `unsupported` 列出无法套用模板的字段；每个答案字段必须恰好出现在 `fields` 或 `unsupported` 中的一处。
   另外实现各模板的确定性执行器。
2. `pipelines/g0_fixed.py`：`run_g0_one(task_id, run_id, split, llm, gw, admin)`：
   - admin 建会话（group G0）；
   - 一次槽位抽取（用 `g0_slot_extraction.md`，渲染时复用 `agent/prompts.py` 的字面替换函数，该模板只有 `{{QUESTION}}`、`{{CONTEXT}}`、`{{ANSWER_FIELDS}}` 三个占位符；同一主 LLM 与温度；输出必须是 JSON，校验失败时用同一提示词重试 1 次，仍失败则全部字段 null，reason 为 `slot_extraction_failed`）；
   - 按 05 §4 的规则经 `GatewayMCP` 调工具：感知工具按 post 模态选择；`pixel_size_m` 取掩膜源影像的 `declared.pixel_size_m`（通过 `meta_inspect_scene` 获得）；同一 mask + classes 的统计只调一次；
   - `task_submit_answer`（evidence 指向对应输出）→ 回填 llm_usage → close。
3. CLI `run g0 --split --run-id [--limit] [--task-ids]`。

### R-gold（评测端）
4. `pipelines/rgold.py`：`run_rgold(split, run_id, warm_cache)`：
   - 读金标准（`ddagent.data.gold`），用**进程内** executor（profile replay；与网关同一套代码，但单独实例化：自己的 runs 目录，共享 `cache_root`，bridge 用 `data_public`）。
   - 逐步回放（05 §5.1）：原始路径 → 输入句柄；引用更早步骤输出的路径 → 对应产物句柄；占位符 `<x> from trajectory[N].obs` → 第 N 步结果中键 x 的值。
   - **先核实 N 的计数方式**：写一个只在 dev 上运行的诊断命令 `run rgold --diagnose-placeholders`，统计"按含包装计数"与"按展开后计数"两种解释下，各占位符能否解析到存在的键，结果写入 `artifacts/rgold_placeholder_diagnosis.json`。实现时采用能全部解析的那种解释；两种都不能全部解析时停下来，写进 OPEN_QUESTIONS。
   - 答案：04 §6 的值溯源映射；经 admin `fallback_submit` 提交（client=rgold）；未映射字段为 null，并在 `artifacts/rgold_<run_id>_unmapped.json` 中列出。
   - `--warm-cache`：感知结果写入共享缓存（缓存逻辑在 executor 中已经实现，这里确认它生效，并统计新写入条数）。运行结束写 `artifacts/rgold_<run_id>_summary.json`（题数、成功数、缓存新写入与命中条数、未映射字段数；不含任何答案或轨迹内容），供 T15 的编排器检查预热是否完成。
   - dev 上额外输出 `artifacts/rgold_dev_shadow_report.json`：按检查编号统计 shadow 事件。上线门槛要求全部为 0（01 §6）。
5. CLI `run rgold --split dev|test --run-id <id> [--warm-cache] [--diagnose-placeholders]`。`--split test` 需要预登记阶段 1（只读金标准，不生成任何给 Agent 看的内容）。

## 测试（新增，合成数据）
- `tests/integration/test_g0.py`：ScriptedLLM 返回槽位 → count/area/ratio 三种模板都得到正确数值与 evidence；槽位 JSON 非法时重试一次；两次都失败时字段为 null 并带 reason；SAR 灾后图选用 opt_sar 工具。
- `tests/integration/test_rgold.py`：迷你金标准（含 `tool.loop` 包装与占位符）回放成功；值溯源得到正确答案；有未映射字段时记录；shadow 事件为 0；缓存条目被写入。
- `tests/realdata/test_rgold_dev.py`（`realdata`、`gpu` marker）：在 2 道 dev 题上运行。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
python -m ddagent run rgold --split dev --run-id dev-RGOLD-1 --diagnose-placeholders   # 由人在 L 上执行
python -m ddagent run rgold --split dev --run-id dev-RGOLD-1 --warm-cache              # 由人在 L 上执行；检查 shadow 报告全为 0
D:\anaconda3\envs\ict\python.exe -m ddagent run g0 --split dev --limit 3 --run-id dev-G0-try1                     # 由人执行
```

## 不要做
- G0 模板只能依据开发集题型扩展（05 §4 第 4 条），不得为测试集题型定制。
- R-gold 的值溯源映射只用于 R-gold，不得进入任何 G 组的上下文或提示词。

## 完成后
写 `docs/codex_reports/T13.md`，列出占位符计数方式的结论，以及（若已在 dev 上运行）shadow 报告摘要。
