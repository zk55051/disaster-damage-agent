现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T09 Pre-Guard（S0、P1–P8）、profiles、shadow 模式

遵守 `AGENTS.md` 与 `src/ddagent/gateway/AGENTS.md`。这是核心机制（参数绑定）的实现，每条规则都必须与 03 §5 逐字一致。

## 先读
- `docs/03_gateway_spec.md` §5.1–§5.9
- `docs/01_architecture.md` §6（profile 矩阵与上线门槛）
- `docs/02_contracts.md` §5.2、§5.5、§7
- `configs/gateway.example.yaml`（profiles、group_profiles）

## 要做的事
1. `guards/events.py`：`GuardEvent` 的构造函数，按 02 §7 的错误码填默认 retryable 与 source；`enforced` 由 profile 决定。
2. `guards/profiles.py`：从 gateway 配置得到 `Profile(pre_enforce: set, pre_shadow: set, answer: "enforce"|"shadow"|"off", allow_raw_paths: bool)`。S0、P1、Q1–Q5 恒为 enforce（replay profile 下 S0 允许内部原始路径）。
3. `guards/scope.py`：S0（03 §5.1）。
4. `guards/pre.py`：P1–P8，每条规则一个纯函数：
   `check_Px(ctx: PreContext) -> list[GuardEvent | Rewrite]`
   其中 `PreContext` 含 tool 契约、规范化参数、已解析的句柄对象（InputRecord/Artifact）、会话元数据。然后由 `run_pre_guard(ctx, profile)` 统一处置：
   - enforce：遇到 reject 立即返回 rejected Observation（`hint` 按 03 规定填，例如 class_schema、按模态可用的工具、本会话可用句柄）；rewrite 修改 resolved_args 并写入 `bindings`；warn/info 只记事件。
   - shadow：所有事件 `enforced=false`，写入 `shadow_events`，绝不影响 resolved_args 与 Observation。
   - 规则执行顺序固定为 P1→S0→P2→P3→P4→P5→P6→P7→P8；enforce 模式下遇到第一个 reject 即停止，shadow 模式下全部规则都执行完。
5. 坐标框架推导（03 §5.8）放在 `ledger/ledger.py` 或 `guards/frames.py`，Artifact 登记时写入 `frame`。
6. P6 的细节（逐条实现并写测试）：来源影像的回溯路径（raster_in、vector_in 沿 frame_from 链、image_in）；三级优先级；可选参数无来源时不传并记 warn；①②不一致超过 1% 时 warn；`vec.intersect` 世界框架下保留原值并记 info；改写事件的 detail 为 `{arg, llm_value, bound_value, source}`。
7. enforce profile 的 Observation `notes`：每个 rewrite/warn 生成一条简短英文说明（例如 `pixel_size_m rewritten 0.8 -> 0.3 (input_data.pre_image.pixel_size_m)`）；base profile 恒为空列表。
8. 集成到 executor 的第 5–7 步。

## 测试（新增）
- `tests/unit/test_pre_guard_rules.py`：表驱动，每条规则至少 3 个正例与 3 个反例，并分别在 enforce 与 shadow 下运行：
  - P2：光学工具配 SAR 灾后图；灾前/灾后尺寸不同（`post_opt_48.tif`）；
  - P3：pre/post 对调；时间戳倒置；缺时间戳时记 info；
  - P4：`ras_area.mask_path` 传 `@in.*`；传 vector 产物；
  - P5：空列表；越界 [4]；重复 [3,3] 被改写为 [3]；
  - P6：0.8 被改写为 0.3；缺失时补上；≤0 时改写；无来源的必填参数 → E-04；可选参数无来源 → warn；GeoTIFF 与声明值不一致 → warn；`vec.intersect` 世界框架下保留原值；
  - P7：像素框架对世界框架 → E-04；不同网格的两个像素框架 → E-04；两个世界框架 CRS 不同 → warn；unknown → warn；
  - P8：`calc_div(b=0)`；`vec_buffer(meter=0)`。
- `tests/unit/test_shadow_isolation.py`：同一调用在 base 与 bind 下得到的 shadow_events 与 guard_events 一一对应（检查编号与 code 相同），而 base 的 Observation 中没有任何 notes，resolved_args 未被改写。
- `tests/integration/test_gold_zero_violation.py`：用迷你数据根中合成的"金标准轨迹"（全部正确调用），经 replay profile 跑一遍，断言 shadow 事件为 0。这是 01 §6 上线门槛在合成数据上的版本；真实开发集上的版本在 T13 中由 R-gold 完成。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
```

## 不要做
- 不判断类别语义（"受损"是否包括 2 类）。
- 不读取任何金标准；规则只依据契约、输入元数据与账本。

## 完成后
写 `docs/codex_reports/T09.md`，附一张"规则 × 测试用例"对照表。
