现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T01 数据契约、ID、句柄语法、JSON Schema 导出

遵守 `AGENTS.md`。本任务把 `docs/02_contracts.md` 完整实现为代码，它是后续所有任务的公共接口。

## 先读
- `docs/02_contracts.md`（全文）
- `docs/01_architecture.md` §5.1、§10

## 要做的事
1. `src/ddagent/ids.py`：
   - 生成：`new_session_token()`、`call_id(step_idx)`、`session_dir_id(run_id, task_id, attempt_id)`、`next_attempt_id(existing)`。
   - 校验：`validate_run_id`、`validate_attempt_id`、`validate_task_id`（`<sample_id>_task<i>`）。
   - 句柄：`parse_handle(s) -> InputHandle | OutputHandle`，`format_input_handle(keypath)`，`format_output_handle(step, key)`，`parse_value_ref(s)`，`is_reason_ref(s)`；语法严格按 02 §2.1，非法时抛 `HandleError`（带原因）。
   - `looks_like_raw_path(s) -> bool`：按 02 §2.1 的判定规则，覆盖 Windows 路径（`C:\a\b.tif`、`\\server\share`）、POSIX 路径、相对路径、带扩展名的裸文件名、`~`、`http(s)://`。
2. `src/ddagent/schemas/`：按 02 §3–§6 实现全部模型（`PublicTask`、`InputRef`、`Session`、`InputRecord`、`Artifact`、`GuardEvent`、`ErrorObject`、`ToolCallRecord`、`Observation`、`SubmitRecord`、`ReplayRecord`、`EnvSnapshot`、`RunIndexLine`）及 02 §7 的错误码表：
   - 写盘记录用 `ConfigDict(extra="forbid")`；`metadata`、`raw_output`、`detail` 等自由字段用 `dict[str, Any]`。
   - 枚举用 `Literal` 或 `StrEnum`，值与 02 完全一致。
   - `schemas/errors.py` 提供 `ERROR_CODES: dict[str, ErrorSpec]`（名称、默认 retryable、默认 source）与 `make_error(code, message, **kw) -> ErrorObject`。
   - `schemas/common.py`：时间字段校验（必须以 `Z` 结尾）、sha256 字段校验（64 位小写十六进制）。
   - 模型序列化统一用 `model.model_dump(mode="json")` 加 `ddagent.hashing.canonical_json`，写在 `schemas/__init__.py` 的 `to_json_line(model)` 中。
3. CLI `schemas export <dir>`：把每个顶层模型导出为 `<dir>/<ModelName>.schema.json`（Draft 2020-12，`$id` 写成 `ddagent/<ModelName>/1.0`），文件内容按键排序，保证可重复生成；然后把 `docs/schemas/` 的导出结果提交。

## 测试（新增）
- `tests/unit/test_ids.py`：02 §2 表中的每个示例都能通过校验；句柄解析的正反例各 ≥10 个（含 `@in.osm.hospitals.path`、`@in.temporal_images.0.image_path`、`@s12.vector_path`、`@s3.polygons.0.area_m2`、`@s-1.x`、`@in.`、`@sX.y`、`reason:no SAR layer`）；`looks_like_raw_path` 的 Windows/POSIX 用例。
- `tests/unit/test_schemas.py`：02 中的每段 JSON 示例都能被对应模型解析；多余字段报错；错误码表完整（E-01 至 E-17 齐全，且没有多余项）；`to_json_line` 输出稳定。
- `tests/unit/test_schema_export.py`：导出两次结果逐字节相同。

## 验收命令（W）
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\codex\python.exe -m ruff check src tests
D:\anaconda3\envs\ict\python.exe -m ddagent schemas export docs/schemas
```

## 不要做
- 不要修改 02 的字段。发现 02 的问题，写进 OPEN_QUESTIONS 并在报告中说明，代码仍按 02 实现。

## 完成后
写 `docs/codex_reports/T01.md`。
