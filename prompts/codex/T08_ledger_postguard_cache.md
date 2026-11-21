现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T08 账本、Post-Guard、原子提交、幂等、感知缓存

遵守 `AGENTS.md` 与 `src/ddagent/gateway/AGENTS.md`。本任务把 T07 的简化提交替换为完整实现，并补全 01 §5.2 的第 8、9、11、12 步。

## 先读
- `docs/03_gateway_spec.md` §5.10–§5.12、§7
- `docs/02_contracts.md` §5.1、§5.3、§7
- `configs/tool_contracts.overrides.yaml`（`empty_notes`、`warn_keys`、`outputs`）

## 要做的事
1. `ledger/handles.py`：句柄注册表（会话内唯一），根据句柄查询 InputRecord 或 Artifact。
2. `ledger/store.py`：会话目录布局（01 §10）；`commit_outputs(call_id, files) -> list[Path]`：对每个文件 `os.replace` 到 `artifacts/<call_id>/`，遇 PermissionError 重试 3 次（每次间隔 0.2 s）；任一失败就回滚已移动的文件并抛 `CommitError`；提交后计算 sha256。
3. `ledger/ledger.py`：`Ledger`（每会话一个）：登记 Artifact（02 §5.1，含 grid_source、frame、class_schema、gsd 来源等推导）；提供 `upstream(handle)` 回溯（A2 与 P6 会用）；可以持久化成 `ledger.json`，以便评测端重建。
4. `guards/post.py`：严格按 03 §5.10–§5.12 实现 Q1–Q5。
   - empty_notes 的匹配为"包含子串"，工具级优先于全局。
   - `empty_input` 的有效空判定要回溯输入产物的 `valid_empty` 与 `feature_count`。
   - mtime 容差取 `bridge.mtime_tolerance_s`。
   - 缓存命中时，Q2 改为校验 sha256。
   - 返回 `PostResult(status, events, artifacts, error)`。
5. `gateway/idempotency.py`：键 = `sha256(canonical({session, tool, resolved_args}))`；命中时返回原 Observation，本次记录 `status=REPLAYED`、`idempotent_of`；被拒的调用不入表。
6. `gateway/cache.py`：按 03 §7 实现：
   - 缓存键所需的权重 sha256 从 `data_public/checkpoints/<文件>` 计算（按 contracts 中该工具的 checkpoint 文件名；把 DORA `MODEL_ZOO` 的文件名映射写进 overrides 的 `checkpoint` 字段，T02 合并时带上）；`inference_patch` 取 `patch_status`。
   - 写入：临时目录 + `os.replace`；已存在则不覆盖。
   - 命中：硬链接到会话的 `artifacts/<call_id>/`（失败则复制）。
   - 启动时加载索引。
7. 集成到 `executor`：第 8 步幂等 → 第 9 步缓存 → 第 10 步执行（持锁）→ 第 11 步 Q1–Q4 → 第 12 步 Q5 提交与登记（仍在锁内）→ 释放锁 → 第 13 步记录与返回。失败的调用不登记产物、不写缓存。Observation 中 `artifacts` 列出新句柄与 `valid_empty`。

## 测试（新增；FakeBridge 故障钩子驱动）
- `tests/unit/test_post_guard.py`：
  - stub → E-06，含 "out of memory" 时 subcode 为 oom；error 键 → E-06；
  - missing_input 信封 → E-14；empty_input：上游为空时有效，否则 E-14；
  - 缺输出键 → E-16；文件在会话目录之外 → E-16；mtime 过旧（stale_file 钩子）→ E-16；
  - 尺寸不符、dtype 不对、值域含 7 → E-16；全零掩膜 → valid_empty 与 E-07；
  - raster 模式带 `vector_error` → E-08 告警且结果保留。
- `tests/unit/test_store.py`：提交与回滚；模拟两次 PermissionError 后成功。
- `tests/integration/test_idempotency_cache.py`：同一会话重复同一调用 → REPLAYED，且 DORA 只被调用一次；两个会话相同输入 → 第二个缓存命中（`executed=false`、`cache_hit=true`、sha256 相同）；权重文件内容变化后缓存键改变；缓存命中的产物仍经过 Q2（篡改缓存文件后应被拦截）。
- `tests/integration/test_gateway_roundtrip.py`：补充断言 ToolCallRecord 的 metrics、outputs 与 observation 字段。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
```

## 不要做
- 不实现 Pre-Guard（T09）与 Answer-Guard（T10）。
- 不改 Observation 格式。

## 完成后
写 `docs/codex_reports/T08.md`。
