现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T05 栅格工具、假 Bridge、测试数据

遵守 `AGENTS.md` 与 `tests/AGENTS.md`。本任务产出后续所有离线测试的基础：合成数据，以及一个逐字复刻 DORA 输出格式的 FakeBridge。

## 先读
- `docs/03_gateway_spec.md` §5.10–§5.12、§8
- `docs/02_contracts.md` §4.2、§5.1
- DORA 源码（只读）：`dora/tools/perception.py`（`_save_mask`、`_unique_name`、`_stub_result`、两个建筑工具）、`dora/tools/analysis.py`（`_tool_guard`、`ras.vectorize`、`vec.connected_components`、`vec.intersect`、`vec.buffer`、`_save_gdf`）、`dora/tools/calculate.py`（`ras.area`、`calc.div`）、`dora/tools/_common.py`（`SessionTempDir`）、`dora/agent/mcp_tools.py`（`normalize_tool_arguments`）

## 要做的事
1. `tests/fixtures/make_fixtures.py`（固定种子；生成后提交，每个文件 <200 KB）：
   - `rasters/pre_opt.tif`、`post_opt.tif`：64×64×3，uint8，EPSG:32628，像元 0.3 m；
   - `pre_opt.png`、`post_opt.png`（无 CRS）；`post_sar.tif`（3 波段）；`post_opt_48.tif`（48×48，用于尺寸不符）；
   - `mask_0123.tif`（值 0–3，含若干连通块）与对应的 PNG；`mask_zero.tif`（全零）；`mask_bad_values.tif`（含 7）；
   - `osm_hospitals.geojson`（EPSG:4326，3 个点或面）；
   - 一套迷你 DORA 数据根（与 T03 共用；T03 已建则复用）。
2. `src/ddagent/raster/inspect.py`：`inspect_raster(path) -> FileInfo`（格式、宽、高、波段、dtype、CRS 字符串、transform 六元组、`is_projected`、`linear_unit`）；PNG/JPEG 用 PIL 读尺寸；`inspect_vector(path)`（CRS，无 CRS 的 GeoJSON 记为 EPSG:4326，feature_count）。
3. `src/ddagent/raster/validate.py`：`mask_stats(path) -> {shape, dtype, value_set, nonzero}`（uint8 用 `np.bincount`，保证大图也快）；`validate_mask(path, expected_shape, allowed_values) -> list[str]`（问题列表）。
4. `src/ddagent/raster/overlay.py`：`render_overlay(pre_path, mask_path, out_png, max_side=2048, alpha=0.45)`；颜色 1 绿、2 橙、3 红；输出 PNG。
5. `src/ddagent/dora_bridge/normalize.py`：带出处地复制 `normalize_tool_arguments`；`tests/dora/test_normalize_compat.py` 与 DORA 原函数比对。
6. `src/ddagent/dora_bridge/base.py`：
   ```python
   class BridgeResult(BaseModel):
       tool: str; parsed: dict | None; raw_text: str | None
       started_at: str; ended_at: str; server: str; pid: int | None
       cold_start: bool; transport_error: str | None   # 进程崩溃、超时等传输层错误
   class Bridge(Protocol):
       async def start(self) -> None: ...
       async def stop(self) -> None: ...
       async def call(self, tool: str, args: dict, session_dir_id: str, timeout_s: float) -> BridgeResult: ...
       def alive(self) -> dict[str, bool]: ...
       temp_root: Path   # 即 bridge_tmp
   ```
7. `src/ddagent/dora_bridge/fake_bridge.py`：`FakeBridge(temp_root, fault=None)`：
   - 支持工具 `seg.building_damage`、`seg.building_damage_opt_sar`、`ras.area`、`ras.vectorize`、`vec.connected_components`、`vec.intersect`、`vec.buffer`、`calc.div`。
   - 输出格式、文件命名（前缀 + 输入路径 MD5 前 6 位）、写入目录（`temp_root/<session_dir_id>/`）、类别字典、GeoTIFF/PNG 的选择规则（opt_sar 恒为 PNG）都与 DORA **逐字一致**。
   - 掩膜内容：由输入影像确定性地生成（例如取 `mask_0123` 的样式）；灾前/灾后尺寸不同时返回与 DORA 相同的 stub。
   - `ras.vectorize` 的 count 用 `rasterio.features.shapes` 计算多边形数；`vec.intersect`/`vec.buffer` 用 geopandas。
   - 故障钩子 `fault`（字典或回调）：`stub`（可带 OOM 文本）、`error_key`、`missing_input_note`（照 `_tool_guard` 的格式）、`no_output_file`、`slow`（sleep）、`crash`（抛传输层错误）、`stale_file`（把旧文件留在目标路径，且本次不写文件）。
8. `tests/helpers/fake_dora_server.py`：用已安装的 mcp SDK（先读源码确认 API）写一个最小 stdio MCP 服务，接受 `--temp_dir`，读 `<temp_dir>/.session` 决定写入子目录（模仿 `SessionTempDir`），提供 `echo_write`（写文件、返回路径）、`sleep`（睡指定秒数）、`crash`（进程退出）三个工具。供 T06 测试 StdioBridge 使用。

## 测试（新增）
- `tests/unit/test_raster_inspect.py`、`test_raster_validate.py`、`test_overlay.py`。
- `tests/unit/test_fake_bridge.py`：逐个工具的输出键与格式；文件命名与位置；每种故障钩子。
- `tests/dora/test_fake_matches_real.py`（`dora` marker）：在 CPU 上直接调用真实 DORA 的 `ras.area`、`ras.vectorize`、`vec.connected_components`、`calc.div` 的 Python 函数（只导入 calculate/analysis 模块，不导入 perception），与 FakeBridge 在同一组合成输入上比较输出**键集合**与数值（count、area 允许 1e-6 相对误差）。注意两点：
  - 这些模块在导入时会解析命令行里的 `--temp_dir`（默认 `out/tmp`）并创建目录，所以导入前要 `monkeypatch.chdir(tmp_path)`，并把 `sys.argv` 设为 `["x", "--temp_dir", str(tmp_path / "t")]`；
  - 被 `@mcp.tool` 装饰后得到的对象未必能直接调用。先读已安装的 fastmcp 源码，确认如何拿到原函数（例如 `.fn` 属性），不要猜。

## 验收命令
```text
D:\anaconda3\envs\ict\python.exe tests/fixtures/make_fixtures.py
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m pytest -m dora     # 全量环境
```

## 完成后
写 `docs/codex_reports/T05.md`，列出 FakeBridge 与真实 DORA 不一致的地方（如有）。
