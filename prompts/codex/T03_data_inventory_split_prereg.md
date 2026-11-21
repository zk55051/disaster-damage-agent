现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T03 数据盘点、事件切分、公开清单、数据根、预登记

遵守 `AGENTS.md`，尤其是规则 3：你只能在 `tests/fixtures` 的合成数据上开发和测试。针对真实数据的命令由人执行（或经用户明确允许后，你在开发集上执行）；所有输出**不含题目原文与答案**。

## 先读
- `docs/05_experiments.md` §2、§6
- `docs/02_contracts.md` §3（PublicTask 与禁止字段）
- `docs/01_architecture.md` §8（数据根与隔离）
- DORA 源码（只读）：`third_party/DORA/dora/benchmark.py`（`TASKS`、`PATH_SUFFIXES`、`normalize_classes_for_tools`、`sample_context`、`load_questions`）、`dora/agent/mcp_tools.py` 中的 `required_tool_names`

## 要做的事
1. `src/ddagent/data/dora_compat.py`：带出处注释地复制 `TASKS`、`PATH_SUFFIXES`、`normalize_classes_for_tools`，以及"遍历轨迹含 `tool.loop` 内嵌 `args.calls`"的逻辑。在 `tests/dora/test_data_dora_compat.py` 中与真实 DORA 函数逐一比对（`dora` marker）。
2. `src/ddagent/data/events.py`：`event_id_from_sample(sample_id, overrides)`，规则见 05 §2；`configs/event_map.overrides.json` 可选。
3. `src/ddagent/data/inventory.py`，CLI `data inventory`：
   - 读取 `paths.data_full/tasks/*.json`，对每个 `(sample, task)` 输出一行：`question_id, sample_id, event_id, task_stem, task_category, task_category_code, n_steps（展开后、不含包装）, tools（点号名，按出现顺序，用 | 连接）, pre_modality, post_modality, has_vector_layer, pre_format, post_format, pre_has_crs, qualifying`。
   - 读影像头用 `ddagent.raster.inspect`（T05 实现；T05 还没合并时先写一个最小版本，并在报告中说明）。
   - 输出 `artifacts/inventory/inventory.csv` 与 `artifacts/inventory/summary.json`（各维度/模态/事件的计数、合格题数、工具频次、全部事件数及其与 45 的比对结果）。
   - **不写**题目原文、答案、eval_spec 内容。
   - 白名单草案：在合格题中，按工具频次贪心加入，直到 ≥95% 的合格题所用工具全部被覆盖；DORA 工具上限 11 个（另有 4 个网关工具，总数 ≤15）。写入 `configs/tool_whitelist.json`，`approved_by: null`，`source` 写明覆盖率。
4. `src/ddagent/data/split.py`，CLI `data split`：实现 05 §2 的事件级切分与留出抽样，输出 `configs/event_split.json`（字段见 05 §2）。同一种子必须得到同一结果。
5. `src/ddagent/data/public_manifest.py`，CLI `data public --split dev`：
   - 为每个题生成 `public_tasks/<split>/<task_id>.json`（PublicTask，02 §3）。
   - metadata = 样本中除 `tasks` 外的全部键；对所有以 `PATH_SUFFIXES` 结尾的字符串值做句柄替换（`@in.<keypath>`），并在 `input_handles` 中记录 `{keypath, rel_path, role}`。
   - `answer_fields` 来自该 task 的 `eval_spec`（去掉 `ignore`）；`answer_format` 原样保留。
   - 断言输出中递归地不含禁止键（02 §3），否则报错。
   - `--split test` 只能由 `prereg freeze --stage 1` 内部调用；直接在 CLI 上调用时报错。
6. `src/ddagent/data/roots.py`，CLI `data build-public-root`：从 `data_full` 把 `images/` 与 `checkpoints/` **逐文件硬链接**到 `data_public`（跨盘时退回复制，并给出警告），绝不处理 `tasks/`；写入标记文件 `data_public/.ddagent_public_root.json`（来源路径、manifest sha256、时间）。`verify_public_root(path)`：确认不存在 `tasks/`，且存在标记文件。
7. `src/ddagent/data/gold.py`（仅评测端使用）：`load_gold_samples(data_full, task_stem)`、`get_gold_task(task_id)`、`iter_gold_steps(task)`（展开包装）。模块 docstring 写明"网关侧禁止导入"。
8. `src/ddagent/prereg/freeze.py`、`verify.py`，CLI `prereg freeze --stage 1|2` 与 `prereg verify`：内容严格按 05 §6。
   - 阶段 1 会调用公开清单生成器生成 `public_tasks/test/`。
   - 阶段 2 要求 git 工作区干净。
   - `verify` 返回逐项比对结果；供 admin 建会话（03 §1.1）与 `exp run` 调用。

## 测试（新增，全部使用合成数据）
- 先在 `tests/fixtures/make_fixtures.py` 中补充一个迷你 DORA 数据根：2 个维度文件、6 个样本、4 个事件；含 `tool.loop` 包装；含光学/SAR；含 OSM 图层；含 1 个不规则 sample_id（配合 overrides）。若 T05 尚未提供基础栅格，本任务先生成所需的小栅格。
- `tests/unit/test_events.py`、`test_inventory.py`（计数、合格判定、白名单贪心、csv 不含题目原文）、`test_split.py`（确定性；开发事件至少 2 个；合格题不足时的报告）、`test_public_manifest.py`（句柄替换、input_handles、禁止键断言、test 分割被拒）、`test_roots.py`（硬链接或复制；绝不包含 tasks；verify）、`test_prereg.py`（两阶段；文件改动后 verify 失败；阶段 2 遇到脏工作区报错——用临时 git 仓库测试）。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest                       # W
D:\anaconda3\envs\ict\python.exe -m ddagent data build-public-root   # 由人执行（W 或 L）
D:\anaconda3\envs\ict\python.exe -m ddagent data inventory           # 由人执行，只查看 summary.json
D:\anaconda3\envs\ict\python.exe -m ddagent data split               # 由人执行
D:\anaconda3\envs\ict\python.exe -m ddagent data public --split dev  # 由人执行
```

## 不要做
- 不要打开或打印任何真实任务 JSON、`public_tasks/test/`、金标准。
- 不要根据真实数据调整规则：遇到不符合 05 §2 的情况，写进 OPEN_QUESTIONS。

## 完成后
写 `docs/codex_reports/T03.md`，列出"需要人执行的命令"以及人执行后需要检查的项（事件数是否为 45、合格题数、留出题数）。
