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
| T00–T18 离线工程验收 | [T00–T18 验收汇总](docs/codex_reports/T00_T18_acceptance.md) |
| 下一步工作与对话内操作引导 | [docs/09_next_steps.md](docs/09_next_steps.md) |
| N02 最新完成状态与接续执行 | [docs/20_n02_status_and_continuation.md](docs/20_n02_status_and_continuation.md) |
| 完整品交付范围、顺序与验收 | [docs/23_complete_product_delivery.md](docs/23_complete_product_delivery.md) |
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

T00–T18 已授权离线工程的初始验收见 [汇总](docs/codex_reports/T00_T18_acceptance.md)。当前默认8个DORA工具，独立[条件矢量开发契约](docs/24_vector_analysis_tools.md)23个；既有契约和13 Schema保持。正式网页的24工具、四工具和单工具配置均出现插件参数校验错误，减数量未解决故障。当前部署为 single_open_mcp_20261124，绑定 task_open，原24工具资产、统计工作流和历史版本保留。网页每日额度0、租户内范围保留，[临时HTTPS入口](docs/22_windows_public_entry.md)已关闭；详见[最新报告](docs/codex_reports/N02_minimal_mcp_and_real_local.md)。

**完整品尚未交付。** 用户已批准 Santa Rosa 事件用于自定义开发演示，本地原生影像链五次均 accepted、掩膜一致；灾前/灾后、叠加、中文结论和下载已在独立证据页副本核验。另五次补采整卡显存峰值最高3378 MiB，旧NVML空值保持，原16GiB资源门槛仍未完成。平台真实链、API/Trace、49→62工具、完整事件/正式切分、公平实验与运行包仍按[23交付计划](docs/23_complete_product_delivery.md)分别验收。当前工具名称齐备覆盖69/239，不是业务成功率。Q008正式test R-ref gate保留。下一执行提示为 [N02_complete_product](prompts/codex/N02_complete_product.md)。

## 许可与署名
- 本项目代码：许可待团队确定。
- 依赖的 DORA 代码为 Apache-2.0；DORA 标注为 CC BY-NC-SA 4.0（非商业）；建筑损毁权重适用 DINOv3 License（Built with DINOv3）；OSM 图层为 ODbL 1.0（© OpenStreetMap contributors）。详见 `docs/00_final_integrated.md` §13。
