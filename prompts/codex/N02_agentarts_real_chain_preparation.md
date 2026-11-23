# N02 真实影像接入准备与平台联调

> 2026-11-23接续说明：这是最初N02任务卡。用户后续已授权本机公网搭建、扩展工具面，并再次要求新开GPT-6.1 Sol/xhigh；当前使用 [N02_continuation.md](N02_continuation.md) 与 [docs/20](../../docs/20_n02_status_and_continuation.md)。以下旧资源/授权范围与不再新开约定不覆盖最新用户指令；旧测试数与素材步骤也不作为当前待办重复执行。

用户要求更新文档、规划并执行下一步，必要时指导用户操作；指定新对话 `gpt-6.1-sol` / `xhigh`，不清楚就问。你是下一阶段唯一执行者，不要只复述计划或询问是否开始。

工作区 `D:/OneDrive/桌面/比赛/ict`，真实仓库 `disaster-damage-agent`。从派发消息中的 clean 文档提交接手；核状态后可建 `task/N02-agentarts-real-chain-preparation`，不建新 worktree、不 merge/push、不覆盖别人的改动。原意停用，不创建子代理。

先读项目 AGENTS、docs/00 红线、01、相关 02/03/06/08、09/10、OPEN_QUESTIONS、T16 报告及 `docs/11_agentarts_real_chain_handoff.md`；后者是此次执行顺序和资产索引。特定子目录的 AGENTS 仍适用。

立即按 11 §2 执行：

1. 核交接提交与固定 DORA clean，不重跑已完成的全量盘点/安装/下载/1681 项回归。项目命令、测试、fixture、复现一律 `D:/anaconda3/envs/ict/python.exe`（3.11.18）；Ruff 仅 `D:/anaconda3/envs/codex/python.exe`。设置 PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1。
2. 审计现有 RGBA 原图与网关三波段/模态/元数据契约的实际兼容性，形成有源码依据的准入清单；GSD、CRS、时相、dev 身份未知则保持未知。先复用已有原版真实预览，不能偷偷改契约或捏造字段。规格有歧义时给出具体位置、影响和选择，登记 OPEN_QUESTIONS 后只暂停相关动作。
3. 补取官方固定 revision 的完整许可文件并留来源证据，遵守正常访问限制；素材已齐，不让用户重新下载。能够在现有契约下进行的 W 回环项目网关演练可以继续，不能绕过项目检查另建临时服务。无新实现/环境变化不要再次运行相同 GPU 预览或全套测试。
4. 早期只问一个资源问题：是否有学校/队伍可借服务器及受信 HTTPS 域名，建议选项“已有可借资源 / 没有 / 不清楚”，允许文字补充，勿索要 IP/密码/key。用户无华为云服务器、已有 DeepSeek API、先看效果再决定报名、尽量不花钱均已确认，不重复询问。等待时继续独立工作。以后确需发布、付费或协议选择时，先把目标与影响做成可审阅结果再问。
5. 按资源结果和官方现行资料推进 11 §3。无公网资源时给可转交学校的具体需求和本地准备结果，不以买云主机或报名作为当前默认答案，不代发消息。若只有 HTTPS CPU 主机，可核原规格允许的缓存条件演示可行性，但须真实项目缓存/回执，不能把预计算 PNG 冒充平台实时推理。
6. 真实脱敏 request/response/notes 到齐才补 T16 probe/batch/resume/fallback，Trace 有样例才实现；缺样例不运行占位 CLI、不猜 API 字段。平台原生合成样例成功、本地原版感知成功与项目平台链成功分别记账。

Q005/Q006/Q007 不变；Q008 未定且只阻塞正式 test R-ref。固定 DORA、冻结 Schema/Observation/错误码/runtime prompts/profiles/budgets/旧预登记不改。禁止访问真实 data_full/tasks、gold_root、public_tasks/test 及正式真实历史结果；允许使用 11 指定的独立原图、来源元数据和本次预览结果。只保留隔离素材，不自行改 split；记录预览暴露范围。

用户已授权直接操作平台和下载素材/安装缺失 torch，这些授权不因换对话失效；它们不等于允许自费采购、公开暴露本机或修改实验协议。需要登录时请用户在本地完成，不索要秘密。使用 UI 先读 computer-use skill；若恢复已有 CUA 会话先 rewriteDocumentation，重新观察当前 Edge 状态。之前的原生窗口 URL 校验拦截不绕过，现在不再需要下载页。

创建 `docs/codex_reports/N02.md` 与独立 `../prep/N02_<UTC>/`，同步阶段文档。报告实际执行、未执行、阻塞范围、所需用户决定和下一步。持续推进直到本阶段可独立完成的工作结束或仅剩必要用户输入，不把全局工作标成完成。检查按改动范围执行；无新代码不重复 1681 项回归。不要新建其他对话或子代理，后续跟进留在本对话。
