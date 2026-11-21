现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- **项目环境 `D:\anaconda3\envs\ict`**：安装 DORA、torch、ddagent 及其依赖；所有项目命令（`pytest`、`python -m ddagent ...`、`pip install` 项目依赖、生成测试数据）都用 `D:\anaconda3\envs\ict\python.exe` 执行。
- **工具环境 `D:\anaconda3\envs\codex`**：只放你自己的辅助工具（如 ruff、临时分析脚本），用 `D:\anaconda3\envs\codex\python.exe` 执行；不要把项目依赖装进这里，也不要用它跑测试。
- 不要创建 `.venv`，不要用系统 PATH 上的 `python`，命令一律写完整解释器路径；不要修改或删除这两个环境本身。
- 开始前先确认 `ict` 是 Python 3.11（`D:\anaconda3\envs\ict\python.exe --version`），不是就停下来问我。
- 文档里写的 `.venv` 与 `python -m ...`，在本机一律换成上面的解释器；标注"在 L 上执行"的命令属于华为云 Linux，按 `docs/06_environment_deploy.md` §4 的环境执行，不要在本机运行。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。

---

# T02 DORA 工具契约：AST 静态提取 + overrides 合并

遵守 `AGENTS.md`。目标是不运行 DORA、也不导入 torch，从源码中精确拿到 108 个工具的名称、参数与出处行号，再与人工维护的语义契约合并。

## 先读
- `docs/03_gateway_spec.md` §3、§4、§5
- `configs/tool_contracts.overrides.yaml`（人工初稿，含首版候选工具）

## 要做的事
1. `src/ddagent/contracts/extract.py`：
   - 用 `ast` 解析 `third_party/DORA/dora/tools/{analysis,calculate,perception,vis,model,poi}.py`（只读）。
   - 识别被 `@mcp.tool(name=<str>, description=<str>)` 装饰的函数（同一函数可能还叠有 `@_tool_guard(...)` 等装饰器）。提取：点号名、description 原文、函数名、参数（名称、`ast.unparse` 得到的注解文本、默认值（`ast.literal_eval`，失败时记为源码文本）、是否必填）、所在文件、行号范围（从第一个装饰器到函数结束）。
   - server 名取模块名：`analysis`、`calculate`、`perception`、`vis`、`model`、`poi`。
   - 别名规则与 DORA 相同：`.` 换成 `_`。检测别名冲突。
   - 断言总数恰好为 108，否则报错并列出各模块计数。
   - 输出 `configs/dora_tools_schema.json`：`{"dora_commit": ..., "tools": {dotted: {...}}}`，键排序。每个工具额外写 `signature_sha256`，等于其参数签名的规范化 JSON 的 sha256（用于缓存键，03 §7）。
2. `src/ddagent/contracts/merge.py`：
   - 读取 overrides YAML（结构以初稿文件为准；把它的结构写成 pydantic 模型）。
   - 白名单：`configs/tool_whitelist.json`（`{"tools": [dotted...], "source": str, "approved_by": str|null, "generated_at": str}`）；不存在时用 overrides 中的 `initial_whitelist`，并在输出中标注 `whitelist_source: "initial"`。
   - 校验（任一失败就报错退出）：overrides 中出现的工具与参数必须存在于静态提取结果；白名单中每个工具都要有 overrides 条目；所有路径类参数（静态签名中参数名以 `_path` 结尾，或注解含 `path`）都必须声明 kind；`gsd` 的 `bind_from`、`classes` 的 `schema_from` 必须指向同一工具中 kind 为 `raster_in`/`vector_in`/`image_in` 的参数；白名单工具总数加 4 个网关工具不得超过 15。
   - 输出 `configs/tool_contracts.json`（只含白名单工具；把静态签名与 overrides 合并），附 `contracts_sha256`。
3. `src/ddagent/contracts/loader.py`：`load_contracts(path) -> Contracts`（pydantic），提供：`alias_to_dotted`、`dotted_to_alias`、`param_kind(tool, param)`、`path_params(tool)`、`outputs(tool)`、`category(tool)`、`empty_notes(tool)`（工具级在前，然后全局）、`is_cacheable(tool)`。
4. CLI `contracts export [--whitelist PATH]`：依次运行提取与合并，打印摘要（工具数、白名单、警告）。

## 测试（新增）
- `tests/unit/test_contracts_extract.py`：在 `tests/fixtures/fake_dora_tools/` 下放一个仿 DORA 写法的小 `.py` 文件（含叠加装饰器、默认值、`Annotated` 注解），验证提取结果与行号。
- `tests/unit/test_contracts_merge.py`：overrides 中写了不存在的参数、路径参数缺 kind、bind_from 指向错误、超过 15 个工具，都必须报错。
- `tests/unit/test_contracts_real.py`（子模块不存在时 skip，**不需要** `dora` marker，因为只读源码）：对真实子模块提取，断言共 108 个，并核对以下签名：
  - `seg.building_damage(pre_image_path, post_image_path)`、`seg.building_damage_opt_sar(pre_image_path, post_image_path)`
  - `ras.area(mask_path, pixel_size_m, classes=None)`、`ras.vectorize(mask_path, classes, pixel_size_m=None)`
  - `vec.connected_components(vector_path)`、`vec.intersect(vector_a_path, vector_b_path, pixel_size_m=None)`、`vec.buffer(vector_path, meter)`、`calc.div(a, b)`
  - 两个建筑工具的 description 中都包含 `Spatial resolution: 0.8m`（这是 P6 要防的误导来源，变化时测试应提醒）。
- 用真实子模块跑一次 `contracts export`，把生成的 `configs/dora_tools_schema.json` 与 `configs/tool_contracts.json` 提交。

## 验收命令（W）
```text
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\ict\python.exe -m ddagent contracts export
```

## 不要做
- 不要 `import dora`，也不要启动 DORA 服务。
- overrides 初稿里的语义（kind、modality、outputs）如果与源码不符，不要直接改：在报告与 OPEN_QUESTIONS 中列出差异，由人确认后再改。

## 完成后
写 `docs/codex_reports/T02.md`，附上各模块的工具计数与白名单摘要。
