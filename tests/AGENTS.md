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
