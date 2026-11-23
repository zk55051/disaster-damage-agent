# N02 接续：公网接入验证与工具扩展

用户明确要求核对 N02、更新文档、规划并执行下一步，并新开 GPT-6.1 Sol/xhigh 对话。你是新的唯一执行者，立即执行，不只复述计划或询问是否开始。具体交接提交以派发消息为准；实现基线 f453c57fa4699d54ccf25a8ee8c1ef9991bd3b7a，分支 task/N02-agentarts-real-chain-preparation，工作区 D:/OneDrive/桌面/比赛/ict，仓库其下 disaster-damage-agent。

先读 AGENTS、docs/00/01 和 docs/20_n02_status_and_continuation.md，再读相关 02/03/06/08、19、OPEN_QUESTIONS、T16 报告。20 是最新状态入口，11 与旧 N02 提示词保留为历史；用户后续授权优先。核当前提交/改动，保留其他人的新增，不 reset、不创建 worktree、不 merge/push；原意停用，不再创建对话或子代理。

2026-11-23 接续更新：20 §3 的回环和临时 HTTPS 合成入口已实际验证、全部关闭，详见 docs/22_windows_public_entry.md。首组 ras.sample_point/vec.pixel_to_world 已实现为独立 coordinate_v2=20 工具，名称齐备覆盖仍57/239，见21；旧五份契约和13 Schema保持。最新测试/提交身份见 docs/codex_reports/N02_public_entry_and_coordinates.md，勿把下段18工具/1856项交接快照当当前实现验收。先处理平台重新登录后的接入，账号等待时继续余七个analysis工具；不要反复重做相同便携下载和已通过的入口探测。

结论：N02 尚未全部完成。现有离线工具/身份修复已验收；默认 8，独立 spatial_stats_v2 18 工具，名称齐备覆盖 57/239，目标保留全部 239 与95%，至少49工具，全部需求62。E1剩九个analysis工具。最新 W 完整离线/DORA CPU 回归1856 passed、2 deselected、103 warnings；12参测文件哈希、五份契约导出与13 Schema已复核。没有实现变化时不重复整套回归或GPU预览。

立即按20 §3先推进回环代理的实际验证，再在条件具备时做可撤销的单服务HTTPS接入测试和原AgentArts草稿配置。用户已授权本机公网映射/搭建，无需重问是否开始，也不要把95%工具目标当成合成入口测试的必需条件。保持原鉴权、admin外侧403、未知路由404、回源仅回环、限制请求资源并有明确关停；不转发数据库、共享、RDP或网段。官方便携程序如有必要，只存私有prep并核来源，不动conda环境/系统服务/全局PATH。缺账号/真实条件时只停相关步骤，同时继续19所列分析工具，不能停在计划。

独立安全对话01a209a4-1987-7a41-bdc4-fd5f6adc5d9e早前被平台机制中止，后已接受常规只读任务并正常完成。私有prep/N02_security_audit_20261123/STATUS_CHECKLIST.md：防火墙三档开启，20:05Z两个项目端口无监听，实时防护/系统更新仍有未知。不能把状态检查写成公网验收或绝对安全，也不要以旧中止为由拒绝一切常规防护检查。仅做必要项目运维，不扩大整机漏洞研究，不提权绕过限制。

用户有域名、可登录阿里云/万网，精确值见prep/N02_chart_v2_20261123/domain_readiness.json；已有邮箱转发，保留现有NS/MX/TXT/CNAME和SPF/DKIM/DMARC，独立项目子域先核记录，不迁移整区。腾讯云账号暂不能登录，计算资源未知；Cloudflare/ngrok账号未知，不推断免费套餐/自定义域名权益。Google AI Pro未核个人资格，不当长期公网服务器。当前没有代理/隧道程序，Caddy模板未实际运行；项目MCP未安装、DNS未改。现有平台草稿“灾损核查-接入验证”、合成工作流和另一Echo服务分别记账，用户允许保留标签页；浏览器操作按skill并重新观察。

项目命令/测试固定D:/anaconda3/envs/ict/python.exe，Ruff固定D:/anaconda3/envs/codex/python.exe；设置PYTHONDONTWRITEBYTECODE=1、PYTHONUTF8=1，pytest/cache/TEMP/TMP使用新的工作区绝对路径。不新增.ps1/.sh，不用&&。外部接口以已安装源码/真实脱敏样例为准；不要运行仍占位的agentarts probe-message/run agentarts采其自身所需样例。

固定DORA 0463254facde24302fa4fef360975f6d1f195eee只读。运行时金标准隔离严格保留；优先复用私有规划汇总，不为工具或入口验证重读真实题正文，不读正式test/旧答案。真实dev未批准，事件候选309/未定27，直接输入缺330/评分多边形18；不自行split/freeze或将独立预览冒充dev。不改旧契约、13 Schema/Observation、runtime prompts/profiles/budgets、旧登记；Q008正式test R-ref gate不解除。必要新工具采用独立版本化契约，按19逐参数与原版一致性验收。

私有索引：prep/N02_20261123T094031Z/readiness.json；最新实施证据prep/N02_spatial_stats_20261123/；完成复核prep/N02_completion_review_20261123/；20有完整状态矩阵。报告使用独立N02后续文件，保留历史。仅按改动范围测试，保存真实失败和修复，不把合成测试/名称覆盖当实际业务成功。持续推进可自主完成工作，缺必要输入时一次给用户当前最有价值的具体问题。
