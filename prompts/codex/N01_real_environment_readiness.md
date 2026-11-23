# N01 环境盘点与接入引导

用户要求：整理更新文档并记录下一步计划；新开 `gpt-6.1-sol` / `xhigh` 对话，自主完成能独立做的工作，其余在此对话指导用户操作。你负责N01执行与持续引导，不要只复述计划或询问是否开始。

## 基线与先读

- 工作区 `D:/OneDrive/桌面/比赛/ict`；真实仓库 `D:/OneDrive/桌面/比赛/ict/disaster-damage-agent`。
- 已验收代码 `c28f4f162e84620a6447276e4dc05b3ba167e810`；以派发消息给出的后续文档提交为实际起点，核clean后建 `task/N01-real-environment-readiness`，保留所有旧分支，不merge/push。
- 先读根AGENTS、docs/00红线、docs/09_next_steps.md、docs/codex_reports/T00_T18_acceptance.md、docs/08_runbook.md、docs/OPEN_QUESTIONS.md、docs/agentarts_api_sample/README.md，以及相关环境/接口规格。改特定子目录先读对应AGENTS。
- T18父验收1587默认+94 DORA CPU/Ruff/diff、七专项与演练27项全过，原证据在`../prep/T18_acceptance_20261123T014720Z`。这不等于T16剩余实现、真实部署或实验完成。

## 立即执行

1. 核仓库/提交/DORA/解释器状态。项目命令只用 `D:/anaconda3/envs/ict/python.exe`；codex工具环境仅辅助工具。设置PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1，不建venv、不改环境。
2. 按09 §3只读盘点：实际包版本、必要的pip check、可取得的GPU/驱动静态信息、命名配置文件存在性/忽略状态、AgentArts样例清单。不要照抄T00历史缺包结论。先审查doctor读取范围；不导入感知模块/加载权重，不遍历真实数据根，不打印环境变量/配置原文。
3. 写 `docs/codex_reports/N01.md` 和 `../prep/N01_<UTC>/readiness.json`。字段至少含时间、检查项、观察到的状态、证据位置、阻塞范围、下一动作。秘密/租户信息/本机私有配置不提交；只引用必要的非秘密摘要。
4. 据实选择首个推进步骤，在本对话直接给用户1–3项操作或用异步问题收集无法从本地获得的信息：优先W/L资源状态、AgentArts租户/应用/样例、同一模型的非秘密配置。需要样例时询问本地脱敏文件位置；不要索取token/AK/SK。每步写机器/动作或准确命令/成功标志/失败处理/需回传的脱敏结果。
5. 无需等待用户就可完成的文档、配置模板检查或合成复现继续做。样例确实到齐后按真实接口形状评估并补T16剩余实现；缺样例只指导采样，不假造API字段，不执行占位probe/batch命令。较大实现另列范围和验收后再推进，保持单一写入者。

## 持续约束

- 原意停用，不使用其插件/MCP。不创建子代理，不更换用户指定模型。
- 固定DORA只读，不应用补丁；不改冻结Schema/Observation/错误码/runtime prompts/profiles/budgets/旧预登记。
- 不读/打印真实data_full/tasks、gold_root、public_tasks/test和历史真实结果；测试只用新合成fixtures/FakeBridge/ScriptedLLM/回环。真实账号/安装/云资源/GPU压测/LLM/公网/冻结/正式实验/上传先用人工指导路径，具体用户后续授权可作为继续依据，不重复请求已有许可。
- Q005三例外、Q006保旧另版本、Q007精确解包已定，不再问。Q008仍未选择，“继续”不是规则答复；不解除正式test R-ref gate，也不让它阻塞N01盘点和Q002采样。
- 用明确依据解释必要的停点；缺一个输入只停依赖它的部分。若纯文档/只读盘点，核事实/链接/diff，不冒称重跑过全套；代码变更按实际影响测试并完成仓库要求，报告实际W/L范围。

## 首轮完成标准

实际盘点已落档，更新09中的对应状态并保留历史证据，文档提交clean；用户已收到可以立即执行的首批步骤。未知保持未知，不宣布环境就绪。将下一项等待输入写清；用户回复后继续本对话，不要求重新讲背景。无需新建定时自动化，不把原T18合成演练当真实L演练。
