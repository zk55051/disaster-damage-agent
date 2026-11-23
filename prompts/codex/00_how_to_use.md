# 如何把这些提示词交给 Codex

> 当前接续（2026-11-22）：T00–T18授权离线流程已验收收尾，下一对话使用 [N01_real_environment_readiness.md](N01_real_environment_readiness.md) 和 [09计划](../../docs/09_next_steps.md)。用户要求固定6.1-sol/xhigh；从最新已验收提交及文档交接提交新建本地任务分支，保留旧分支，不merge/push。以下为原始从零执行说明；其中“主分支/合并/真实代执行”不覆盖本次会话约定，真实操作先采用对话内人工指导。

## 准备（一次）
1. 新建 git 仓库（如 `disaster-damage-agent`），把本工作包的全部内容放到仓库根目录并提交：`AGENTS.md`、`docs/`、`prompts/`、`configs/`、`deploy/`、`tests/AGENTS.md`、`src/ddagent/gateway/AGENTS.md`、`pyproject.toml`、`.gitignore`、`.gitattributes`、`README.md`。
2. 在 W（本地 Windows）与 L（华为云 Linux）上都克隆这个仓库。W 上不建 `.venv`：项目依赖装进已有的 `D:\anaconda3\envs\ict`（`D:\anaconda3\envs\ict\python.exe -m pip install -e ".[dev]"`），ruff 装进 `D:\anaconda3\envs\codex`；全量安装（torch、DORA）可在 T00 之后进行。L 上按 06 §4。
3. Codex（CLI 或桌面端）打开仓库根目录。Codex 会自动读取根目录及子目录中的 `AGENTS.md`。

## 每个任务怎么跑
1. 从最新主分支切出任务分支：`git checkout -b txx-<短名>`。
2. 在 Codex 中**新开一个对话**，把 `prompts/codex/Txx_*.md` 的全文粘贴进去（每份开头已带项目说明与环境约定，不用另加）。
3. Codex 完成后，人工按 `docs/07_structure_and_tasks.md` §5 的清单审查：测试、改动范围、报告。
4. 在提示词指定的机器上运行"验收命令"，确认通过后合并分支。
5. Codex 在 `docs/OPEN_QUESTIONS.md` 中提出的问题，由人回答（直接写在该文件里），下一个任务开始前处理。

## 顺序与机器
| 日期 | 任务（括号内为执行机器） |
| :--- | :--- |
| D1 11/21 | T00(W) → T01(W) → T02(W)、T04(W)、T05(W) 可并行 → T03(W；真实数据盘点由人在 W 或 L 上运行) |
| D2 11/22 | T06(W 写代码与单测 → W 本地 8 GB 冒烟 → L 真实冒烟) → T07(W → L 部署，AgentArts 联调) |
| D3 11/23 | T08(W) → T09(W)；人：预登记阶段 1 |
| D4 11/24 | T09(W) → T10(W) → T11(W 与 L)；T12(W)、T14(W) |
| D5 11/25 | T13(W → L)、T15(W → L)、T16(W → L，需 API 样例)、T17(W → L)、T18(L)；人：预登记阶段 2 |
| D6–D7 | 正式运行与报表（命令见 `docs/05_experiments.md`，可让 Codex 在 L 上代为执行与排障） |

## 与 Codex 协作的注意事项
- **一个对话只做一个任务。** 任务太大时，Codex 可以先提交可编译的部分并在报告中列出剩余项；下一轮新开对话，粘贴同一个提示词，并附上"继续完成报告中列出的剩余项"。
- **联网**：T00 需要拉取 DORA 子模块。如果 Codex 的沙箱禁止联网，让它把命令列出来由你执行。
- **真实数据**：Codex 不得查看测试集题目或金标准（AGENTS.md 规则 3）。需要真实数据的命令，提示词里都标注了"由人执行"或"只在 dev 上运行"。
- **出错时**：把完整报错粘贴给同一个对话。如果涉及规格歧义，让 Codex 写进 OPEN_QUESTIONS，由你决定。
- **协议文件**：`prompts/runtime/`、`configs/tool_contracts*`、gateway 的 profiles/budgets 属于实验协议。除非任务要求，Codex 不应修改；预登记阶段 2 之后一律不改。
