# T00 附件检查与执行方案

检查日期：2026-11-21。状态：**输入已补齐，静态检查通过，可以开始 T00；尚未执行依赖安装、实现和验收。**

## 1. 来源与完整性

- 用户附件 `D:/下载/T00_repo_bootstrap.md` 与 `ddagent_prompts_ict.zip` 内同名提示词逐字节一致。
- 提示词压缩包共 21 个文件：根 AGENTS、使用说明、T00–T18。它是覆盖包，不是完整工程包；单独使用缺少规格、配置、打包元数据等必要输入。
- 在同一下载目录找到配套的 `ddagent_codex_kit.zip`，共 54 个文件。两个 ZIP 均通过 CRC、UTF-8、重复路径及路径安全检查。
- 按“基础工程包 → ICT 提示词覆盖包”合并，得到 54 个文件；随后进行本报告 §3 的小修正。八份规格文档、五类配置示例、运行时提示词、部署模板、各层 AGENTS 和 pyproject 均齐全。
- `docs/08_runbook.md`、`docs/schemas/`、工具契约 JSON、实现代码和测试是后续任务产物，不属于本次附件漏件。
- 原始包未改动。校验清单与覆盖差异保存在工作区 `prep/T00_preflight_20261121/attachment_audit.json`、`overlay_diff.txt`。清单中的文件哈希对应修正前合并状态。

## 2. 本机可执行条件

| 项目 | 实际结果 | 含义 |
| :--- | :--- | :--- |
| `D:/anaconda3/envs/ict/python.exe` | Python 3.11.18 | 满足项目环境版本要求 |
| `D:/anaconda3/envs/codex/python.exe` | Python 3.11.17 | 辅助工具环境可用 |
| ict 依赖 | 关键项目包及 pytest、torch、DORA 尚未安装 | T00 执行轻量安装；不把工具环境当作项目环境 |
| codex 依赖 | PyYAML 6.0.3 可用，ruff 尚未安装 | 单独安装 ruff |
| 现有 `ict/DORA` | HEAD 为 `0463254facde24302fa4fef360975f6d1f195eee`，origin 为官方仓库 | 只能作为只读参考；新工程仍须建立真正的子模块 |
| 项目依赖锁 | 21 个与 DORA 重叠的直接依赖全部一致 | 无需改锁定版本 |
| 配置语法 | 5 个示例 YAML 和 tool_contracts.overrides.yaml 均能解析为映射 | T00 再验证 Pydantic 模型与环境变量展开 |
| pyproject | TOML 解析成功 | 不代表依赖安装或项目运行已经通过 |

当前 `ict` 工作区不是 Git 仓库。工程已放在独立子目录 `disaster-damage-agent/`；T00 在此初始化仓库，保留原有 `DORA/`、`prep/`、`evidence/` 的位置。

网络、依赖解析、pip 安装和完整验收留待执行对话实际检查；不把静态检查结果写成运行成功。旧项目准备记录不作为新工程环境已经就绪的证据。

## 3. 已补齐和修正

1. 补入基础包中缺失的规格、配置、构建文件与局部 AGENTS，应用 ICT 环境覆盖版提示词。
2. 将 `.gitignore` 中数据、运行产物目录规则限定到仓库根目录（如 `/data/`、`/eval/`），避免 `src/ddagent/data/`、`src/ddagent/eval/` 被误忽略。Git 初始化后检查实际忽略结果。
3. 从 `pyproject.toml` 的 `dev` extra 移除 ruff，保留 pytest。理由：`pip install -e ".[dev]"` 不应把辅助工具装进 ict；ruff 单独装入 codex。未变更任何与 DORA 重叠的依赖版本。
4. 修正 `docs/01_architecture.md` 引用的旧文件名 `07_task_plan.md` 为现存的 `07_structure_and_tasks.md`，不改变规格语义。
5. 在根 AGENTS 保留用户“原意停用，由 Codex 直接处理”的偏好。

上述修正属于用户要求的查漏补缺。没有替用户回答模型选型、平台 API、云部署等业务问题，也没有改变运行时提示词、配置示例或实验协议。

## 4. 实现时需要明确处理的细节

- 环境优先采用 ICT 覆盖版 T00/AGENTS。README 和 06 中的本机 `.venv`/裸 `python` 示例须换成指定完整解释器路径，不创建新环境；Linux 命令按 06 §4，不在 Windows 执行。
- “不要修改环境本身”与明确要求安装依赖合并理解为：保留既有环境及 Python 版本，在相应环境内完成指定依赖安装，不重建或删除环境。
- 01 §3 是包级职责表，并非逐文件表。07 §1 是模块清单的权威来源；占位模块可采用所属包的职责说明，不能借骨架实现后续业务。T00 明确指定的基础模块是占位规则的例外。
- `envsnap.py` 仍按 07 建立占位文件；doctor 可使用 T00 自身的辅助代码，不能提前实现 T01 的 EnvSnapshot 数据契约。
- 配置加载应先安全解析 YAML，再遍历字符串展开 `${VAR}` / `${VAR:-default}`，避免环境变量值改变 YAML 结构。配置字段如 `api_key_env`、`agent_token_env` 保存的是变量名，不代表加载示例时必须提供真实凭据。
- 全部五类 example 必须可加载；AgentArts 示例仅需在测试中设置合成的 `DDA_AGENTARTS_TOKEN`。不需要真实 LLM、平台账号或外部请求。
- `extra="forbid"` 应覆盖有固定字段的嵌套配置；`headers`、`extra_body` 等明确开放的映射可以保留任意键。
- `doctor --json` 的 stdout 必须是单个 JSON；第三方导入诊断、警告及日志不得污染 stdout。缺少 GPU/torch 是新环境的正常情况。Git 不可用、可选探测失败须如实记录。
- doctor 退出码按 T00 始终为 0，因此验收须额外查看 JSON 的 `ok` 与 warnings；不能仅以退出码 0 宣称环境全量就绪。
- CLI 子进程测试使用当前测试解释器（`sys.executable`）可同时满足 W/L 要求；W 上 pytest 本身必须由 ict 解释器启动。
- 检查数据根时只查目录存在性与 `data_public/tasks` 是否存在，不读取真实任务、留出集、金标准或权重。

## 5. T00 执行顺序

1. 阅读根及局部 AGENTS、T00、00 的边界、01 §2/§3/§8、02 §1、07 §1–§3、全部配置示例和 pyproject；再次确认 Python 3.11。
2. 在 `disaster-damage-agent` 初始化 Git 和 T00 工作分支；检查本报告 §3 的修正；建立官方远程 URL 的 DORA 子模块并锁定指定 commit，提交 `.gitmodules` 与 gitlink。不移动旧 DORA，也不修改子模块源码。
3. 按 07 建齐包、模块、测试和产物目录；实现版本入口、哈希、UTC 时间、日志及五类配置加载。
4. 注册下表全部 31 个 CLI 叶命令；除 doctor 外统一返回对应 `not implemented yet (Txx)` 和退出码 2；实现 doctor 的完整探测。
5. 在 ict 安装项目和 pytest，在 codex 安装 ruff。执行 T00 单元/CLI 测试、ruff、帮助输出、doctor JSON，并检查 Git 忽略规则及子模块状态。测试离线且不需要 GPU、真实数据。
6. 写 `docs/codex_reports/T00.md`，附脱敏后的 doctor JSON、实跑命令、结果、依赖变更理由、与规格差异及剩余问题。仅完成 T00，不顺带开展 T01–T18。

### CLI 验收清单

| 任务 | 叶命令 |
| :--- | :--- |
| T00 | `doctor` |
| T01 | `schemas export` |
| T02 | `contracts export` |
| T03 | `data inventory`、`data split`、`data public`、`data build-public-root`、`prereg freeze`、`prereg verify` |
| T04 | `eval np001`、`eval selftest` |
| T06 | `smoke perception`、`dora patch-status` |
| T07 | `gateway serve` |
| T12 | `admin new-session`、`admin close`、`prompt render`、`run local` |
| T13 | `run g0`、`run rgold` |
| T14 | `eval convert`、`eval official`、`eval strict` |
| T15 | `run rref`、`exp run`、`exp report` |
| T16 | `agentarts probe-message`、`run agentarts` |
| T17 | `faults run` |
| T18 | `gateway check-public`、`runs pack` |

## 6. 后续阶段问题

现有 OPEN_QUESTIONS 的 Q-001–Q-004 分别影响 T12/T15/T16、T16、T07 部署、T13，不阻塞本次 T00 骨架。真实平台 API 样例目前仍未提供，不能用占位示例声称联调完成。全工程的业务一致性、GPU 性能、Linux 部署和实验有效性不属于本次静态附件检查已经通过的项目。

新的执行对话使用 `gpt-6.1-sol`，推理强度 `xhigh`。本报告是预检与实现检查表；用户请求、ICT 版 T00 和权威规格决定实际任务范围。
