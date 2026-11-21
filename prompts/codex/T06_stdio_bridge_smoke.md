现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T06 DORA stdio Bridge、资源监控、感知冒烟、batch 补丁

遵守 `AGENTS.md`。D2 当天要用本任务的成果在 W（8 GB）和 L（T4）上做真实感知压测，所以 `smoke` 命令必须可靠。

## 先读
- `docs/03_gateway_spec.md` §8
- `docs/00_final_integrated.md` §2 R-2/R-3、§10 阶段 1 门槛
- DORA 源码（只读）：`dora/agent/mcp_tools.py`（`server_specs` 的环境变量）、`dora/tools/_common.py`（`.session` 机制）、`dora/tools/perception.py`（stub 与 OOM 文本）、`dora/tools/segmentation/inference.py`（L55、L71 的 `batch_size`）
- 已安装 mcp SDK 的 stdio 客户端源码（确认 `stdio_client`、`ClientSession`、`StdioServerParameters` 的实际签名）

## 要做的事
1. `src/ddagent/dora_bridge/stdio_bridge.py`：实现 `Bridge` 协议（T05），按 03 §8：
   - `mode="persistent"`：为每个服务（`perception`、`analysis`、`calculate`，可配置）保持一个长期 MCP 会话；`mode="per_call"`：每次调用新开会话。
   - 启动命令：`[sys.executable, "-m", f"dora.tools.{server}", "--temp_dir", str(bridge_tmp)]`；环境变量照 03 §8 设置（`DORA_DATA` 必须是 `data_public`）。
   - 工具到服务的路由来自 contracts（T02）。
   - `call()`：在**全局 asyncio 锁**内写 `bridge_tmp/.session`（内容为 `session_dir_id`）→ 带超时调用 → 解析结果（先取 structured content，否则取第一个 text 块做 `json.loads`，失败时 `parsed=None` 并保留 `raw_text`）。超时或服务退出时：重启该服务，并返回带 `transport_error` 的结果。
   - 锁的持有：Bridge 提供 `async with bridge.locked():` 上下文。executor（T07/T08）在锁内完成"调用 + 移出产物"；`call()` 本身要求调用方已持锁（断言）。
   - `cold_start`：perception 服务进程内，某模型首次被调用（或从另一模型切换过来）时为 true。按工具名记录上次调用的模型即可。
   - `stop()` 必须可靠结束子进程（Windows 上先正常关闭，超时后 kill）。
2. `src/ddagent/gateway/monitor.py`：`ResourceSampler(gpu_index, pid)`，上下文管理器：100 ms 采样 NVML 整卡已用显存与 psutil 进程树 RSS；输出 `{peak_vram_mb, vram_baseline_mb, peak_rss_mb, samples}`。NVML 或 psutil 不可用时相应字段为 null，不报错。
3. `src/ddagent/dora_bridge/patch_status.py`，CLI `dora patch-status`：
   - 根据 `third_party/DORA/dora/tools/segmentation/inference.py` 的 sha256 判定 `none`（与固定 commit 原文件一致）/ `batch1`（已应用补丁）/ `unknown`。两个哈希常量在本任务中用原文件计算后写入代码。
   - 用 `difflib.unified_diff` 生成 `patches/dora_batch1.patch`：只把 L55、L71 两处 `batch_size: int = 2` 改成 `1`，diff 路径相对于子模块根。**只生成补丁文件，不要应用。** 在 patches/README.md 中写明应用与撤销命令（`git -C third_party/DORA apply ../../patches/dora_batch1.patch`；`git -C third_party/DORA checkout -- dora/tools/segmentation/inference.py`），并注明是否应用由人决定（R-2）。
4. `src/ddagent/pipelines/smoke.py`，CLI `smoke perception --task-id <dev 题> --runs 5 [--mode persistent|per_call] [--out artifacts/day1_report.json]`：
   - 只允许 `event_split.json` 中 dev 的题（读 split 文件校验）；通过 `ddagent.data.gold` 读取该题的金标准轨迹。
   - 取第一个 `seg.building_damage*` 步骤的参数，把相对路径解析为 `data_public/images/...` 的绝对路径。
   - 重复 N 次（每次用不同的 session_dir_id）：在 `ResourceSampler` 下调用；判断 stub（解析 error 文本是否 OOM）；校验掩膜（`raster.validate`：尺寸 = 灾前影像、uint8、值域 ⊆ {0,1,2,3}）；把掩膜复制到 `artifacts/smoke/<run>/` 并计算 sha256。
   - 在第一次成功的掩膜上，按金标准后续步骤执行**简单链**（只支持 `ras.area`、`ras.vectorize`、`vec.connected_components`；掩膜路径换成本次产物；遇到其他工具就停止并在报告中注明）。
   - 用 04 §6 的值溯源规则把输出映射到答案字段，计算与金标准答案的绝对/相对误差，并用 T04 复制的 DORA 容差判定官方单字段是否通过。
   - 报告 `artifacts/day1_report.json`：每次运行的 `{peak_vram_mb, vram_baseline_mb, peak_rss_mb, runtime_s, cold_start, mask_sha256, stub, oom, error}`；汇总 `{all_ok, hashes_identical, max_runtime_s, warm_runtime_s_median, cold_runtime_s}`；`numbers` 按字段给出 `{pred, gold, abs_err, rel_err, official_pass}`；`env`（EnvSnapshot 的可得部分，含 `dora_inference_patch`）；以及阶段 1 门槛 1–3 的自动判定（00 §10）。
5. `tests/realdata/test_perception_smoke.py`（`gpu`、`realdata` marker）：对配置中的一道 dev 题跑 2 次 smoke，断言无 stub、尺寸与值域合法。

## 测试（新增，离线）
- `tests/integration/test_stdio_bridge.py`：用 T05 的 `tests/helpers/fake_dora_server.py` 测试：persistent 与 per_call 两种模式；`.session` 决定写入子目录；未持锁调用时断言失败；超时后服务被重启，且下一次调用正常；崩溃后返回 transport_error 并能恢复；`stop()` 后没有残留进程。
- `tests/unit/test_monitor.py`：没有 NVML 时字段为 null；psutil 采到当前进程。
- `tests/unit/test_patch_status.py`：用临时副本测试三种状态；补丁文件只改了两行。
- `tests/unit/test_smoke_logic.py`：用 FakeBridge 与迷你数据根测试报告结构、门槛判定、OOM 识别（FakeBridge 的 stub 故障钩子）。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe -m pytest                                               # W
D:\anaconda3\envs\ict\python.exe -m ddagent dora patch-status                            # W、L
D:\anaconda3\envs\ict\python.exe -m ddagent smoke perception --task-id <dev 题> --runs 5  # 由人执行：W 上 2 小时试跑（R-3），L 上正式压测
```

## 不要做
- 不要应用补丁，也不要修改子模块。
- smoke 不得接受测试集题号。

## 完成后
写 `docs/codex_reports/T06.md`。如果你在 W 或 L 上实际跑了 smoke，附上 `day1_report.json` 的汇总部分。
