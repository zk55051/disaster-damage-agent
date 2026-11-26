# AGENTS.md — ddagent（可复核的灾后建筑损毁核查智能体）

## 用户偏好（2026-11-19）
- 原意已停用。除非用户明确要求重新启用，不使用原意插件、MCP 或自动分流；任务由 Codex 直接处理。

本仓库为一个竞赛项目实现执行与审计层：把 DORA v1.1（`third_party/DORA`，commit `0463254facde24302fa4fef360975f6d1f195eee`）的建筑损毁工具包成一个带"类型化证据账本 + 三道检查"的 MCP 网关，供本地 Agent Runner 与华为云 AgentArts 调用，并对 G0–G3 做公平对照评测。

## 动手前先读
1. `docs/00_final_integrated.md`：红线、定位、实验设计（不可违背）
2. `docs/01_architecture.md`：实现级框架；§12 列出相对 00 的增补
3. 与任务相关的规格：`02_contracts`（字段）、`03_gateway_spec`（网关与检查）、`04_eval_spec`（评测）、`05_experiments`（实验）、`06_environment_deploy`（环境）、`07_structure_and_tasks`（结构与任务）
4. 当前任务的提示词及其引用文件：`prompts/codex/Txx_*.md` 或 `prompts/codex/Nxx_*.md`
5. [已踩坑与执行规则](docs/27_lessons_and_execution_rules.md)：先读索引，再完整阅读本轮涉及的章节；接续任务先核最新用户决定与报告末节，不沿用历史时点的待办。
6. 改动 `src/ddagent/{gateway,guards,ledger,dora_bridge}/` 时，同时阅读 [网关局部规则](src/ddagent/gateway/AGENTS.md)；改动测试时阅读 [测试局部规则](tests/AGENTS.md)。

规格与代码冲突时以规格为准；规格本身有实质歧义或错误时，写进 `docs/OPEN_QUESTIONS.md`，**仅暂停依赖该决定的步骤，其余已获授权工作继续**，不要自行猜测。已有明确用户决定直接落实；普通“继续”不代替尚未作出的研究协议决定。

## 已踩坑的高频规则

- 实际 Git 根是本目录 `disaster-damage-agent`，不是父目录 `ict`。先核工作目录、分支、HEAD 和已有改动；搜索限定仓库或本轮证据目录，不无界递归整个 `prep`。PowerShell 中用 `rg -g 'N*.md' docs/codex_reports`，不把未展开的路径通配符交给 `rg`。
- **凭据必须有持续 owner**：浏览器/REPL 重置会丢失唯一内存副本，平台脱敏回填不能恢复 token。获批的当日复用流程中，先验证可控制的 owner 及子服务重启通道；阶段关服务不提前 finalize。当天最后关窗后才清理；轮换按既有授权同步 MCP 资产和发布绑定，不能猜值或反复要求重交。
- **先脱敏再输出**：鉴权控件打开时不截图或全量提取 DOM；下载链接的相对、绝对 URL 都要清除签名 query。Authorization/Proxy-Authorization 清除完整头值，不能只处理 Bearer 或 Digest 第一个逗号前的片段。保留布尔、数值和 null 类型。
- **发布后核新链接**：工具面变动要重启网关、刷新工具、逐名核勾选、提交/部署并同步网页；额度、版本、分享范围变化后都重新生成链接，单独确认 URL 已变，再从控制台打开。草稿、发现成功和正式网页执行分别验收。
- **正式发送前核时效**：执行当前配置的 `check-public`、公网 `probe-runtime --pool 1`，确认控制台最近一分钟 `tools/list=200` 且无 401；按 N04 流程以 55 秒作发送保护，检查与 Enter 必须在同一次工具调用中完成。过期就刷新预检，不继续发送；具体流程见 [27 §10](docs/27_lessons_and_execution_rules.md#10-agentarts-发布与正式发送)。
- **成功按层验收**：HTTP 200、MCP isError=false、Observation.status=ok、answer verdict=accepted、证据页/下载 SHA 是不同证据。数量与算法解释核固定 DORA 源码；vector 模式 `vec.connected_components` 是要素数，不能说成拓扑合并或精确建筑栋数。提交 evidence 用实际步骤的平铺字符串引用。
- **不重复索取已有授权**：最新时限和用户决定优先；只询问真正缺少的决定或具体审批阻塞。网络、鉴权或平台发布故障先看实际追踪，不据此租 GPU、开收费服务、改模型或实验预算。工具超时先观察已产生的结果，避免重复提交或下载。
- **验收必须绑定最终字节**：测试期间改过源码，旧全量不能代表最终版本；中断不算通过，重叠定向测试不相加。源码未变且哈希相符可以引用历史验收，但必须写明本轮未重跑。具体测试和文档检查要求见下文及 [27 §3](docs/27_lessons_and_execution_rules.md#3-测试与验收证据)。

## 运行环境
- **W**：本地 Windows（PowerShell，RTX 4060 8 GB）；**L**：华为云 Linux（bash，T4 16 GB）。代码与测试必须在两边都能运行。
- **W 上使用两个已建好的 conda 环境，不创建 `.venv`：**
  - 项目环境 `D:\anaconda3\envs\ict`（Python 3.11）：DORA、torch、ddagent 及全部项目依赖；所有项目命令用 `D:\anaconda3\envs\ict\python.exe`。
  - 工具环境 `D:\anaconda3\envs\codex`：只放 Codex 的辅助工具（ruff 等），用 `D:\anaconda3\envs\codex\python.exe`；不装项目依赖、不跑测试。
  - 命令写完整解释器路径，不依赖 PATH；不得修改或删除这两个环境。
- L 上的环境按 `docs/06_environment_deploy.md` §4。
- 不要新增 `.sh`/`.ps1` 脚本；不要用 `&&` 串联命令（Windows PowerShell 5.1 不支持）。
- 安装（W）：轻量 `D:\anaconda3\envs\ict\python.exe -m pip install -e ".[dev]"`；全量按 06 §2 的顺序，把其中的 `python` 换成 `D:\anaconda3\envs\ict\python.exe`；ruff 装在工具环境：`D:\anaconda3\envs\codex\python.exe -m pip install ruff`。

## 常用命令（W）
```text
D:\anaconda3\envs\ict\python.exe -m pytest                     # 默认跳过 dora / gpu / realdata / network 标记
D:\anaconda3\envs\ict\python.exe -m pytest -m dora             # 需已安装 DORA（全量环境）
D:\anaconda3\envs\codex\python.exe -m ruff check src tests
D:\anaconda3\envs\ict\python.exe -m ddagent doctor
```

## 硬性规则（违反即视为任务失败）
1. **不修改 `third_party/DORA/` 下任何文件。** 需要复用的 DORA 函数，以"带出处注释（文件、行号、Apache-2.0）的复制"放进 `src/ddagent/**/dora_compat.py` 或 `normalize.py`，并配一个 `dora` 标记的一致性测试。改 DORA 行为只能通过 `patches/` 下的补丁文件，且是否应用由人决定。
2. **金标准隔离**：`src/ddagent/{gateway,guards,ledger,dora_bridge,agent,agentarts,faults}/`、`src/ddagent/pipelines/g0_*.py`、`src/ddagent/experiments/{plan,orchestrator}.py` 不得导入 `ddagent.eval`、`ddagent.data.gold`，也不得读取 `data_full`、`gold_root` 下的任何文件。允许读取金标准的只有：`ddagent.eval`、`ddagent.data.{gold,inventory,split,public_manifest}`、`ddagent.prereg`、`ddagent.pipelines.{rgold,smoke}`、`ddagent.experiments.rref`。
3. **你（Codex）不得打开、读取或打印** `public_tasks/test/`、`gold_root/`、`data_full/tasks/` 下的文件，也不得运行会把这些内容输出到终端的命令。开发与测试只用 `tests/fixtures/` 的合成数据；需要真实数据的步骤只写命令，由人执行，或只在开发集（dev）上运行。
4. **不针对具体题号、事件或答案写规则、分支或提示词**；不把金标准轨迹或答案写进代码、提示词或配置。
5. **不为通过测试而放宽断言、跳过测试或吞掉异常。** 测试失败就修代码；确认是规格问题时写进 OPEN_QUESTIONS 并在报告中说明。
6. 单元/集成测试不得联网、不得要求 GPU 或真实数据；需要的放进 `tests/dora`、`tests/realdata`，或打上对应 marker。
7. **依赖**：`pyproject.toml` 中与 DORA 重叠的包版本必须与 `third_party/DORA/requirements.txt` 完全一致。不得引入 FastAPI（用已锁定的 starlette）。新增依赖须在任务报告中说明理由。
8. **外部接口不得凭记忆编写**：mcp、openai、starlette 等的具体函数签名，以已安装版本的源码为准（先用 `python -c "import mcp, inspect; print(mcp.__file__)"` 找到源码再读）；AgentArts API 以 `docs/agentarts_api_sample/` 中的真实样例为准，没有样例就只写可配置接口与假实现，并记入 OPEN_QUESTIONS。
9. 路径一律用 `pathlib`；文件编码 UTF-8、换行 LF；Windows 下先关闭文件句柄再移动或删除；移动用 `os.replace`，遇 `PermissionError` 重试。
10. 机密只从环境变量读取，不得写进代码、配置、日志或测试快照。
11. 时间一律用 UTC ISO 8601；记录一律写 JSON/JSONL（UTF-8）。
12. **实验协议文件**（`prompts/runtime/**`、`configs/tool_contracts*.{json,yaml}`、`configs/gateway*.yaml` 中的 `profiles`/`group_profiles`/`budgets`、Observation 格式）：只有任务明确要求时才可修改；`configs/preregistration.json` 含阶段 2 之后一律不得修改。

## 代码约定
- 包位于 `src/ddagent/`；pydantic v2 模型放 `schemas/`；公共函数写类型注解；库代码不用 `print`，用 `logging.getLogger(__name__)`。
- 错误码与检查编号只能使用 `docs/02_contracts.md` §7（E-01…E-17；S0、P1–P8、Q1–Q5、A1–A3），不得自造。
- 异步：网关与 bridge 用 asyncio/anyio；读栅格、算 sha256 等 CPU 重活用 `anyio.to_thread.run_sync`。
- CLI：`python -m ddagent <group> <cmd>`，用 argparse 实现，所有子命令在 `src/ddagent/cli.py` 注册（命令清单见 07 §2）。
- 规范化 JSON 与哈希统一用 `ddagent.hashing`（02 §1）。

## 测试约定
- 目录：`tests/unit`（纯函数）、`tests/integration`（进程内网关 + FakeBridge）、`tests/dora`（需 DORA）、`tests/realdata`（需真实数据或 GPU）。
- marker：`dora`、`gpu`、`realdata`、`network`（在 `pyproject.toml` 注册）。
- 合成数据由 `tests/fixtures/make_fixtures.py` 生成并提交（每个文件 <200 KB）。
- 异步测试用 anyio 的 pytest 插件（`@pytest.mark.anyio`），不引入 pytest-asyncio。

## 每个任务完成时
1. 代码、配置或测试变更须完成默认 `D:\anaconda3\envs\ict\python.exe -m pytest` 全绿和 `D:\anaconda3\envs\codex\python.exe -m ruff check src tests` 无错误，并完成任务要求的其他适用检查；明确默认套件和 DORA/GPU/realdata/network 的选择范围，报告注明 W/L、最终源码身份及实际结果。纯文档变更且未改变协议行为时，检查 UTF-8/LF、本地链接、敏感内容与 `git diff --check`，明确未重跑业务测试；不为文档重复启动模型、公网或耗时全量。任务明确要求全量时仍须执行。
2. 写 `docs/codex_reports/<任务号>.md`：做了什么、与规格的偏差、未决问题（同步追加到 `docs/OPEN_QUESTIONS.md`）、需要人在哪台机器上执行哪些命令。
3. 不提交 data、runs、cache、eval、logs 目录的内容，也不提交 `configs/*.yaml` 的真实副本（只提交 `*.example.yaml`）。
