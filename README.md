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
| N03 固定命名隧道、Schema检查与正式发布排查 | [docs/26_publish_bisect.md](docs/26_publish_bisect.md) · [执行报告](docs/codex_reports/N03.md) |
| N02 最新完成状态与接续执行 | [docs/20_n02_status_and_continuation.md](docs/20_n02_status_and_continuation.md) |
| 云端完整品实施与独立在线验收 | [docs/25_cloud_product_delivery.md](docs/25_cloud_product_delivery.md) |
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

**当前执行 N03（2026-11-25）：本机推理＋固定 Cloudflare 命名隧道。** 网关、DORA与证据暂留W，固定域名 `mcp.zk55051.xyz`；暂停49/62工具扩展，先定位正式渠道MCP参数错误。配置、Schema模式、热运行和开窗流程见 [N03手册](docs/26_publish_bisect.md)，实际验收状态见 [N03报告](docs/codex_reports/N03.md)。公网仅在用户批准的时间窗口运行。

此前的云端独立成品目标暂留后续规划。用户于 2026-11-24 明确拒绝 AutoDL；原计划要求研发电脑项目服务退出后线上仍可发起新任务。[云端实施方案](docs/25_cloud_product_delivery.md) · [逐项验收](docs/23_complete_product_delivery.md)

当前完整品尚未交付。默认 8 个 DORA 工具，独立 measurement_v2 为 25 个，名称齐备覆盖 75/239。历史 W 回归 1987 passed、2 deselected，三份既有未提交证据页修改待接手验证。获批 Santa Rosa 本机原生演示已多次通过，正式平台真实链、云端推理与持久化、API/Trace、全工具和研究验收仍待完成。[当前状态](docs/20_n02_status_and_continuation.md) · [最近实现报告](docs/codex_reports/N02_quick_tunnel_and_measurements.md)

正式应用最近核实为 single_open_mcp_20261124，绑定 task_open，网页限当前租户、每日额度 0。24 工具与四/单工具诊断均曾出现参数错误，后两轮地址离线，根因尚未定位。当前按 [N03提示词](prompts/codex/N03_named_tunnel_and_publish_fix.md)使用独立测试应用取证；原正式版本待用户确认结论后再改。

N03 正式步骤 1–3 已执行。公共 Echo 和项目单工具 compat 成功，strict 首次失败。网页限额 100、重新绑定并部署后，网关握手返回 200/202/200，随后的工具发现未到达。公网验收通过，测试入口已关闭。正式 Santa Rosa 闭环待平台异常明细。[执行报告](docs/codex_reports/N03.md)

## 许可与署名
- 本项目代码：许可待团队确定。
- 依赖的 DORA 代码为 Apache-2.0；DORA 标注为 CC BY-NC-SA 4.0（非商业）；建筑损毁权重适用 DINOv3 License（Built with DINOv3）；OSM 图层为 ODbL 1.0（© OpenStreetMap contributors）。详见 `docs/00_final_integrated.md` §13。
