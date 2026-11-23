# ddagent：可复核的灾后建筑损毁核查智能体

面向历史灾害影像的**建筑损毁核查辅助智能体（L2 辅助角色）**。基于 [DORA v1.1](https://github.com/Junjue-Wang/DORA)（commit `0463254`）的感知与地理分析工具，在其外层增加一层"类型化证据账本 + 三道检查"的 MCP 网关；在华为云 AgentArts 上编排与演示；并用 G0–G3 公平对照检验这层机制的价值。

> 口径：数量为**损毁连通区域数**（不是精确建筑栋数），面积为按像元估算的面积。结果仅用于历史灾害影像辅助核查，需人工复核。非商业研究与竞赛用途。

## 目录导航
| 想了解 | 看这里 |
| :--- | :--- |
| 红线、定位、实验设计 | `docs/00_final_integrated.md` |
| 实现级框架 | `docs/01_architecture.md` |
| 数据契约（字段） | `docs/02_contracts.md` |
| 网关、工具面与检查规则 | `docs/03_gateway_spec.md` |
| 评测与统计 | `docs/04_eval_spec.md` |
| 实验运行 | `docs/05_experiments.md` |
| 环境与部署 | `docs/06_environment_deploy.md` |
| 项目结构、命令、任务计划 | `docs/07_structure_and_tasks.md` |
| D2–D7 命令、部署诊断、恢复与人工验收 | [docs/08_runbook.md](docs/08_runbook.md) |
| 给 Codex 的规则 | `AGENTS.md`（以及 `src/ddagent/gateway/AGENTS.md`、`tests/AGENTS.md`） |
| 给 Codex 的任务提示词 | `prompts/codex/`（先读 `00_how_to_use.md`） |
| 运行时提示词（实验协议） | `prompts/runtime/` |

## 快速开始（W：既有 ICT conda 环境）
```text
git submodule update --init --recursive
D:\anaconda3\envs\ict\python.exe --version
D:\anaconda3\envs\ict\python.exe -m pip install -e ".[dev]"
D:\anaconda3\envs\codex\python.exe -m pip install ruff
D:\anaconda3\envs\ict\python.exe -m pytest
D:\anaconda3\envs\codex\python.exe -m ruff check src tests
D:\anaconda3\envs\ict\python.exe -m ddagent doctor --json
```
保留既有 Python 3.11 环境，不创建 `.venv`；项目依赖与测试使用 ict，辅助工具使用 codex。
全量安装（含 DORA、torch、GPU）与数据下载见 `docs/06_environment_deploy.md`。

T00–T18 已有离线工程实现与合成验证，范围与证据见 [T18 报告](docs/codex_reports/T18.md)。T16 的 `probe-message`、`run agentarts`/batch 和 Trace 适配仍待真实 API 样例；Q008 的正式 test R-ref 重试公平性规则仍待用户裁定。真实 HTTPS/AgentArts、LLM、GPU、Linux 部署、正式实验/冻结与 T18 第 7 项 L 实地演练尚未执行，不能据离线通过宣称生产接入完成。

## 许可与署名
- 本项目代码：许可待团队确定。
- 依赖的 DORA 代码为 Apache-2.0；DORA 标注为 CC BY-NC-SA 4.0（非商业）；建筑损毁权重适用 DINOv3 License（Built with DINOv3）；OSM 图层为 ODbL 1.0（© OpenStreetMap contributors）。详见 `docs/00_final_integrated.md` §13。
