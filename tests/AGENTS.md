# AGENTS.md — tests/

1. **默认测试必须离线、无 GPU、无真实数据**，在 W（Windows）与 L（Linux）上都能通过。
2. **合成数据**：全部由 `tests/fixtures/make_fixtures.py` 生成（固定随机种子），生成结果提交到仓库，每个文件 <200 KB。不要从 DORA 数据集复制任何真实影像、任务或答案。
   - 任务 JSON 仿照 DORA README 示例的结构（`sample_id`、`input_data`、`classes`、`tasks[].{question, tools, trajectory, final_answer, eval_spec, answer_format, task_category, task_category_code}`），内容全部虚构。
   - 栅格：64×64 的 GeoTIFF（EPSG:32628，像元 0.3 m）、同尺寸 PNG、3 波段"SAR"、尺寸不同的影像（用于 E-13）、掩膜（值 0–3）、全零掩膜（用于有效空）。
   - 矢量：小型 OSM 风格 GeoJSON（EPSG:4326）。
3. **FakeBridge** 必须逐字复刻 DORA 的输出格式（stub 信封、`_tool_guard` 空结果信封、MD5 前 6 位命名、写入 `<temp_dir>/<session_dir_id>/`），否则 Post-Guard 的测试没有意义。`tests/dora/test_fake_matches_real.py` 用真实 DORA 的 calculate/analysis 工具（CPU、合成栅格）核对格式。
4. **marker**：`dora`（需安装 DORA）、`gpu`（需 CUDA 与权重）、`realdata`（需 HF 数据）、`network`（需外网或外部 API）。不要给默认测试加任何 marker 来"绕过"失败。
5. **异步**：用 `@pytest.mark.anyio`；进程内起网关时用随机端口，测试结束必须关闭服务与子进程（Windows 上残留子进程会锁住文件）。
6. **快照**：Observation、错误码等协议输出用 JSON 快照（`tests/snapshots/`）。快照变更必须在任务报告中说明理由。
7. **先读经验规则**：涉及测试环境与验收时读 [27 §3](../docs/27_lessons_and_execution_rules.md#3-测试与验收证据)，事务、隔离与故障注入另读对应章节。项目测试使用 `D:\anaconda3\envs\ict\python.exe`；Ruff 和文档辅助工具使用 codex 环境。
8. **临时目录**：本工作站的 TEMP/TMP、basetemp、pytest cache、JUnit/日志使用非同步磁盘 `D:\dda\pytest_tmp` 下已创建的绝对路径，每轮新目录。相对 cache_dir 曾在测试开始前触发 containment 拒绝；不得把未收集、未完成或被中断的运行记为通过。
9. **测试前提须真实**：新 example 同步登记 `test_config.EXAMPLES` 并保留精确集合断言；新测试文件避免跨目录同名导致收集冲突。签名 secret、checkpoint、公开清单/来源类别和进程环境按被测契约准备，不能通过放宽产品检查补救缺前提的测试。
10. **最终版本与平台**：测试期间不修改被测源码；若发生修改，明确旧全量覆盖范围并按要求补验最终版本。定向集与全量子集不累加；W 结果不冒充 L。PNG 平台字节差异先定位，不能重生成 fixture 或改快照掩盖。
11. **进程与隔离**：启动真实网关的 selfcheck 用干净子进程，不能删除 `sys.modules` 绕过已导入 eval/gold 的检查。断连测试等待“已受理”再断开，验证 shield 完成事务、锁释放和子进程回收；不能预设必须取消。
12. **故障必须到达目标层**：文件缺失在工具读取边界注入，避免提前被 S0 截获；Q1/OOM 与 Q2/旧产物分别取证。prefilled 未回答不能用脚本合成 agent 答案；同类错误按语义判断，评分缺失保持 null，故障题不并入主基准。
