现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T00 仓库初始化、配置加载、CLI 骨架、doctor

先遵守根目录 `AGENTS.md`。本任务只搭骨架与基础设施，不实现后续任务的业务逻辑。

## 先读
- `docs/01_architecture.md` §2、§3、§8
- `docs/07_structure_and_tasks.md` §1（目录结构）、§2（命令清单）
- `configs/*.example.yaml`、`pyproject.toml`

## 要做的事
1. **DORA 子模块**（需联网；沙箱不允许时，把命令列给我执行）：
   ```text
   git submodule add https://github.com/Junjue-Wang/DORA.git third_party/DORA
   git -C third_party/DORA checkout 0463254facde24302fa4fef360975f6d1f195eee
   ```
   提交 `.gitmodules` 与子模块指针。之后不得修改子模块内的任何文件。
2. **包骨架**：按 07 §1 创建 `src/ddagent/` 下全部子包与模块文件。每个模块只写一行模块 docstring 说明职责（照抄 01 §3 的表），不写业务代码。`tests/` 下建 `unit/`、`integration/`、`dora/`、`realdata/`、`fixtures/`、`helpers/`、`snapshots/`（放 `.gitkeep`）。另建 `docs/codex_reports/`、`artifacts/`、`patches/`（`.gitkeep`）。
3. **基础模块**：
   - `ddagent/__init__.py`：`__version__ = "0.1.0"`。
   - `ddagent/__main__.py`：调用 `cli.main()`。
   - `ddagent/hashing.py`：`canonical_json(obj) -> str`（02 §1：sort_keys、紧凑分隔符、ensure_ascii=False；遇到 NaN/Infinity 抛 ValueError）、`sha256_bytes`、`sha256_text`、`sha256_file(path)`（按 `(resolved_path, size, mtime_ns)` 做进程内缓存，分块读取）。
   - `ddagent/timeutil.py`：`utc_now_iso()`（毫秒精度，带 `Z`）、`parse_iso()`。
   - `ddagent/logging_setup.py`：`setup_logging(level, log_dir=None)`，控制台 + 可选文件。
   - `ddagent/config.py`：读取 YAML，并展开 `${VAR}` / `${VAR:-default}` 环境变量；为 `paths`、`gateway`、`llm`、`agentarts`、`exp_plan` 五类配置定义 pydantic 模型（字段以 `configs/*.example.yaml` 为准，`extra="forbid"`）；提供 `load_paths(path)`、`load_gateway(path)` 等函数。缺少必需的环境变量时报清晰的错误（只报变量名，不打印值）。
4. **CLI**（`ddagent/cli.py`，argparse）：注册 07 §2 中的**全部**命令组与子命令。尚未实现的命令打印 `not implemented yet (Txx)` 并以退出码 2 结束，其中 Txx 是 07 §3 中负责实现它的任务号。
5. **`doctor` 命令**（`--json` 时只输出 JSON）。检查项：
   - Python 版本、平台；ddagent 版本、git commit、工作区是否干净（调用 `git`，不可用时返回 null）；
   - 关键包版本（pydantic、starlette、uvicorn、mcp、openai、httpx、numpy、rasterio、shapely、geopandas、pyproj、pillow、jinja2、psutil），并与 `third_party/DORA/requirements.txt` 中的锁定版本比对，列出不一致项；
   - `third_party/DORA` 是否存在、HEAD 是否等于固定 commit；`dora` 能否导入；
   - torch 是否安装、版本、`cuda.is_available()`、`get_arch_list()`、GPU 名称（未安装 torch 时跳过，不报错）；NVML 是否可用；
   - `configs/paths.yaml` 若存在：各数据根是否存在，`data_public` 下是否**没有** `tasks/`；
   - 输出 `{"ok": bool, "checks": [...], "warnings": [...]}`；以下情况 `ok=false`：DORA commit 不符、锁定版本不一致、`data_public` 下有 `tasks/`。退出码始终为 0（便于在新环境里先看报告）。
6. **测试**：
   - `tests/unit/test_hashing.py`：规范化 JSON 稳定（键顺序不同、输出相同）；NaN 抛错；文件哈希缓存在文件改动后失效。
   - `tests/unit/test_config.py`：环境变量展开、默认值、缺变量报错、多余字段报错；能加载全部 `*.example.yaml`（缺少的环境变量用 monkeypatch 设置）。
   - `tests/unit/test_cli_smoke.py`：`D:\anaconda3\envs\ict\python.exe -m ddagent --help` 返回 0；`doctor --json` 输出可解析 JSON；未实现命令返回 2。

## 验收命令（W；有条件再在 L 上跑一遍）
```text
D:\anaconda3\envs\ict\python.exe -m pip install -e ".[dev]"
D:\anaconda3\envs\codex\python.exe -m pip install ruff
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\codex\python.exe -m ruff check src tests
D:\anaconda3\envs\ict\python.exe -m ddagent doctor --json
```

## 不要做
- 不实现后续任务的逻辑；不改 `docs/`、`prompts/runtime/`、`configs/*.example.yaml` 的语义（发现错误写进 OPEN_QUESTIONS）。
- 不在 `pyproject.toml` 中改动与 DORA 重叠的版本号。

## 完成后
写 `docs/codex_reports/T00.md`，并在其中附上 `doctor --json` 的输出（去掉个人路径）。
