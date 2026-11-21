现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T17 故障注入集

遵守 `AGENTS.md`。故障集只在**开发事件**的题目上运行，结果单独报告并标明"合成"，不计入基准分（00 §9.4、05 §7）。

## 先读
- `docs/05_experiments.md` §7
- `docs/02_contracts.md` §7
- `src/ddagent/agent/scripted.py`（T12）、FakeBridge 的故障钩子（T05）

## 要做的事
1. `faults/scenarios.py`：F01–F10 的定义（05 §7 表）：注入方式（bridge 模拟 / 文件系统 / 脚本化调用）、期望在各组被哪条检查拦截、期望的错误码。脚本化故障写成"基于一条正确调用序列的变换"（例如把 `pixel_size_m` 改成 0.8，把 pre/post 对调，把 mask 句柄换成 `@in.pre_image.image_path`），正确序列从开发题的公开上下文按 G0 的规则构造，**不读金标准**。
2. `faults/run_faults.py`，CLI `faults run --scenario F04 [--groups G1,G2,G3] [--mode scripted|prefilled] [--n 5] [--bridge real|fake]`：
   - **scripted**：ScriptedLLM 发出含 1 个故障调用的序列；再用去掉故障的同一序列跑一次，统计正常样本误拦。
   - **prefilled**：对话开头预置一次故障调用及网关对它的真实响应，然后交给真实 LLM 继续，统计自修复（最终官方分为 1.0 的比例；是否再次犯同一错误）。官方分需要金标准，由评测端在事后计算：本命令只记录 run_id，评分交给 `exp report`。
   - 文件系统故障（F02、F03）必须在 finally 中恢复原状，并在结束时校验已恢复。
   - 输出 `artifacts/faults/<scenario>.json`：每个实例的组、期望、实际事件、是否拦截、是否误拦、run_id。
3. 报表接入：T15 的 `report.py` 第 11 节读取 `artifacts/faults/*.json`，按 F × 组列出召回率、误拦率、自修复率，标题注明"合成，不计入基准分"。

## 测试（新增，FakeBridge + 迷你数据）
- `tests/integration/test_faults.py`：F01–F10 每个场景在 G1/G2/G3 下的期望行为（G1 只有 shadow 记录；G2/G3 被拦截或改写；F01–F03 所有组都被 Post-Guard 拦截）；干净序列 0 误拦；文件系统故障能被恢复。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m ddagent faults run --scenario F04 --groups G1,G2,G3 --mode scripted --bridge fake   # 任意机器
python -m ddagent faults run --scenario F01 --groups G1,G2,G3 --mode scripted --bridge real   # 由人在 L 上执行
```

## 完成后
写 `docs/codex_reports/T17.md`。
