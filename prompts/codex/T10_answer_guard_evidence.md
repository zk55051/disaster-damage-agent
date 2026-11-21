现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T10 Answer-Guard（A1–A3）、提交通道、证据包与查看页、demo task_open

遵守 `AGENTS.md` 与 `src/ddagent/gateway/AGENTS.md`。

## 先读
- `docs/03_gateway_spec.md` §1.1（fallback_submit、close）、§3.2、§6、§9
- `docs/02_contracts.md` §6
- `docs/01_architecture.md` §5.3–§5.5
- `prompts/runtime/rules_block.md`（Agent 被要求如何写 evidence）

## 要做的事
1. `guards/answer.py`：A1–A3 写成**纯函数**（评测端 T14 会复用）：
   `check_answer(answer, evidence, answer_fields, ledger, calls) -> AnswerCheck(violations, rewrites, events)`
   - A1：按 03 §6 处理数值类型；value_ref 只解析 SUCCEEDED 调用的 `raw_output`；`scalar_dict` 逐键处理。
   - A2：按工具 category 回溯（stat、vector_op/poi、calc.div）。calc.div 参数为字面数字时，按值反查本会话中相等的 stat 输出。
   - A3：判决逻辑与重试计数。
2. MCP 工具 `task_submit_answer(session, answer, evidence)`：
   - profile 为 full 时 enforce，否则 shadow（判决恒为 accepted，事件进 shadow_events）。
   - 写 `submits.jsonl`（SubmitRecord）；被接受后会话变为 submitted，之后的任何调用都返回 E-11（`session already submitted`）。
   - 返回 `{verdict, feedback, retries_left, evidence_url}`；feedback 为英文条目，指出字段、问题与修正建议。
3. Admin `fallback_submit`（03 §1.1）与 `llm_usage`（把 Runner 的 LLM 统计写入会话，用于 ReplayRecord.llm）。
4. `close`：生成 `replay_record.json`（02 §6.3），并写入 EnvSnapshot（新建 `src/ddagent/envsnap.py`，收集 02 §6.4 的字段；拿不到的写 null；结果在进程内缓存）。
5. `gateway/evidence.py`：
   - 会话被接受（含 accepted_unverified）时生成 `evidence/bundle.json` 与 `evidence/index.html`；模板放在 `gateway/templates/evidence.html.j2`，不引用外部 JS/CSS。
   - 叠加图用 `raster.overlay`，对 evidence 引用到的每个 raster_mask 各生成一张。
   - 页面必须包含：口径说明（数量为损毁连通区域数，非精确栋数；面积为像元估算；仅供历史影像辅助核查，需人工复核）；署名 `Built with DINOv3`；使用 OSM 图层时加 `© OpenStreetMap contributors`。
   - 签名 URL：`/evidence/{session}?exp=..&sig=..`，`/artifacts/{session}/{handle}?exp=..&sig=..`；签名算法见 03 §9；过期或签名不符返回 403；`/artifacts` 只提供本会话已登记的产物。
6. `task_open(task_id)`：只有 `demo.enabled` 且 task_id 在 `demo.task_ids` 中时才注册；以 group DEMO、`run_id = <demo.run_id_prefix>-<UTC 日期>` 建会话（split 取 dev），返回 session 与上下文（问题、句柄化 metadata、用 `agent/dora_compat.py` 生成的 answer_fields_hint——该模块若尚未由 T12 实现，先在本任务实现 `answer_fields_hint` 的带出处复制）。

## 测试（新增）
- `tests/unit/test_answer_guard.py`：缺 evidence、ref 无法解析、ref 指向失败调用、数值不一致被改写、null 带 reason、null 无 reason、dict 字段、stat 链路缺感知 → E-17、链路中 classes 缺失 → E-17、calc.div 字面数字反查成功与失败、重试计数与 accepted_unverified。
- `tests/integration/test_submit_flow.py`：G3 被拒 → 修正 → 接受；G1/G2 恒接受但有 shadow 事件；提交后再调用工具 → E-11；fallback_submit 在已有被接受的 agent 提交时被拒；close 生成的 ReplayRecord 能通过模型校验。
- `tests/integration/test_evidence.py`：页面渲染成功且包含口径与署名文本；签名过期、篡改都返回 403；不能下载他人会话的产物。
- `tests/integration/test_demo_open.py`：白名单内可以开会话，白名单外被拒，未启用 demo 时工具不存在。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
```

## 完成后
写 `docs/codex_reports/T10.md`，附一张证据页截图（用合成数据生成，存到 `artifacts/screenshots/`，不提交图片也可，在报告中描述即可）。
