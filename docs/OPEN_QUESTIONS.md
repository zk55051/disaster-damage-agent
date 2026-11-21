# OPEN_QUESTIONS：待人决定的问题

Codex 遇到规格歧义、规格错误或缺少外部信息时，在这里追加一条，然后停下等待回复。人直接在"决定"一栏作答。

| 编号 | 提出任务 | 日期 | 问题 | 影响 | 决定（人填写） |
| :-: | :-: | :-: | :--- | :--- | :--- |
| Q-001 | 规划 | 11/21 | 主 LLM 的具体模型与端点（必须是 OpenAI 兼容并支持 function calling，且 AgentArts 能用同一模型） | T12、T15、T16、AgentArts 配置 |  |
| Q-002 | 规划 | 11/21 | AgentArts 已发布 API 的请求与响应格式（见 `docs/agentarts_api_sample/`） | T16 |  |
| Q-003 | 规划 | 11/21 | 云端区域与域名方案（是否需要 ICP 备案） | T07 部署、AgentArts 联调 |  |
| Q-004 | 规划 | 11/21 | 金标准占位符 `trajectory[N]` 的计数方式（T13 用开发数据诊断后填写） | R-gold |  |

## T00 预检修正记录（2026-11-21）

以下为根据用户“先检查附件、查漏补缺”的请求完成的机械修正，不是对上表业务问题的代答：

- 提示词覆盖包缺少基础工程输入，已由同目录 `ddagent_codex_kit.zip` 补齐，并使用 ICT 版 AGENTS/T00–T18 覆盖旧版。
- `.gitignore` 的 `data/`、`eval/` 等规则误伤源码包，已限定为仓库根数据/产物目录。
- `dev` extra 包含 ruff 与 ICT 工具环境约定冲突，已移除；ruff 仍按 T00 装入 codex，所有 DORA 重叠依赖版本不变。
- 01 开头引用不存在的 `07_task_plan.md`，已修正为 `07_structure_and_tasks.md`，没有改变规格语义。

来源、检查范围、注意事项与执行方案见 `docs/codex_reports/T00_preflight.md`。Q-001–Q-004 保持待定；它们不阻塞 T00。

## T00 执行记录与非阻塞环境事项（2026-11-21）

- 用户追加的 `ddagent_codex_kit_v2.zip` 已通过 SHA-256/CRC 和逐文件核验。54 个输入文件与原合并输入一致，没有新增规格；没有重新覆盖工程。SHA-256：`85d45f9f0de28bf679cc54cf191655053374b29fa271cab830ee81cef8ef4e3f`。
- 将真实 YAML 配置的忽略规则扩展为 `/configs/*.yaml`，显式保留示例和人工维护的 `tool_contracts.overrides.yaml`，补上原规则遗漏的真实实验计划配置。源码 `data`、`eval` 包继续可提交。
- README 和 06 中 W 的环境安装示例机械替换为用户指定的 ict/codex 解释器；L 的环境约定、依赖锁、实验协议没有改变。
- T00 仅做轻量安装。DORA 子模块已锁定，但 DORA Python 包、torch、NVML 和真实 `paths.yaml` 尚未安装/配置；doctor 的 `ok=true` 只表示本任务的三类阻断条件未命中，不代表 GPU/感知环境就绪。
- `pip check` 返回 1：既有 `seaborn==0.13.2` 缺少 matplotlib。seaborn 不属于 ddagent 的直接依赖；本任务未删除既有包，也未为消除此提示提前安装完整 DORA。后续全量环境安装使用 DORA 锁定的 `matplotlib==3.10.8`，再运行 `pip check`。
- 83 项测试通过；保留了 anyio 4.13.0 与 pytest 9.2.0 的弃用告警，以及本机 `.pytest_cache` 的权限告警。默认临时目录的沙箱访问失败后，已通过标准审批在沙箱外完成同一套离线测试，未跳过或放宽断言。
- 没有新增阻塞 T00 的规格冲突；Q-001–Q-004 仍留待各自后续任务处理。实际命令、结果和脱敏 doctor JSON 见 `docs/codex_reports/T00.md`。
