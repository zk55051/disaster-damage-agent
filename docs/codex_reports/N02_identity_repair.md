# N02 身份修复与真实事件映射整理

执行日期：2026-11-23，W，ict Python 3.11.18；Ruff 为 codex 环境。起点 `34a4583389af73bdc6782fd5cba927c99ae6271d`，分支保持 task/N02-agentarts-real-chain-preparation。用户已明确批准 N02 §7.4 的来源作用域身份方案，并继续授权本轮数据侧读取；没有创建子代理、worktree 或其他对话，不 merge/push。

## 实现

- 新增纯函数 task_identity 层：固定 TASKS 来源代码、内部 ID 构造、在明确 sample/source 下恢复原生 ID、历史无前缀 ID 唯一性选择。别名歧义和同一题双重选择均拒绝。
- gold 迭代仅拒绝同来源内重复；inventory、PublicTask 新生成带 tN 前缀的 ID。历史清单指定旧 ID 时仅在无歧义情况下兼容，不改保存的身份字节。
- R-gold、smoke、整样本金标准过滤、selftest、strict/taxonomy、官方 benchmark 转换及官方分数解析统一接入来源作用域。官方 JSONL 仍使用原生 ID 和原 sample_id，项目评分/报告按内部唯一 ID 返回。
- R-ref 按来源分别传原题号，使用原版 resume 扩展同一 run；收据记录 source_question_ids，续跑核对映射，Q008 的真实正式 test 启动拒绝保持。
- 单题轨迹读取支持明确的内部 ID；转换/评测的整批读取仍拒绝未请求的多余记录，不因单题读取而削弱清单精确性。

实际五份已核任务 JSON 复查：515 个内部 ID 唯一，类别均与来源文件相符，文件名检查和 515 个会话目录身份检查通过；原始五份 JSON 的 SHA 均未变化。真实核验只检查身份/公开 metadata，不把真实题或答案复制到 fixture。

字段和现有 JSON Schema 结构、Observation、错误码、runtime prompts、profiles/budgets 均未修改。用户批准的语义变化已写回 00/01/02/04/05；没有修改固定 DORA 或旧登记/结果。旧阶段 1 若含歧义原题号，不能通过只换阶段 2 迁移身份，须另建新实验身份并保留审计关系。

## 事件映射与文件查找

用户答无官方表，并要求再查文件。已核本地工作区旧准备文档、原版 README、数据 manifest、项目文档和公开来源 metadata；未找到真实完整对照表。论文网页只有汇总数，未将它当作固定数据的逐样本映射。

已整理 336 个不同 sample_id 的复核账本：309 条候选归属、40 个候选分组，27 条未定；保留来源、位置、输入和理由。未向正式配置发布候选，不改种子或生成 dev/test。详细类别、文件索引和后续步骤见 [14](../14_real_data_identity_and_events.md)。原始任务文件、输入与历史输出未被修改；旧准备文档含历史单题参考材料，本次读取范围已单独记录，不用于实现逻辑/测试。

只读资格审计还发现 59 道题的轨迹形状不能被当前 data 解析器接收，因此 228 合格题只是可解析部分的下界；没有丢弃这些题或把部分资格审计称为全量 inventory。Q010 的真实事件分组、59 个轨迹形状、缺失影像头、原始评分文件及预览暴露处理仍阻塞正式数据准备。这些不妨碍本轮身份修复的合成与固定 DORA CPU 验证。

## 检查与失败记录

新增有意义的合成回归覆盖跨来源同名 gold/manifest/过滤、内部到原生可逆映射、旧 ID 歧义、同一题两种 ID 重复选择、两个维度分数分别保留、单题轨迹定位和 Runner 按来源过滤。新增固定 DORA CPU 用例使用真实未改 evaluate.py 对跨维度相同原题号分别打 1/0 分，证明没有相互覆盖；没有联网/GPU 或真实答案作为单测输入。

定向检查实际通过：核心首轮 113 项；新增身份/Runner/固定 DORA 用例 9 项；来源命名夹具修正后的 replay/CLI/生命周期定向 27 项；单题读取更新后 3 项。上述含重复检查，不相加冒称新增测试总数。

首次完整回归发现旧 synthetic/fabricated.json 任务来源名不属于固定 TASKS；保留严格来源检查，把合成夹具改为固定任务文件名并同步其调用方，所有业务断言保留。首轮在已复现失败后终止，日志保留，不是通过证据。第二轮又发现调用方仍引用旧夹具名，已补齐；实际最终完整回归结果以私有 full*.xml、final_checks.json 及本报告后续结果为准，不把未结束的运行记为通过。

随后定向管线检查为 44 通过、1 失败：strict 的手写 R-ref 记录缺官方类别字段，已补齐。补查 provenance 时另一个手写 R-ref 仍将内部 ID 当作原生 ID、且缺类别；已改为从公开合成清单恢复原生 ID/sample/category，保留来源字节变动必须拒绝的断言。第二轮完整运行按精确 PID/创建时间/独立 basetemp 确认为本轮进程后终止，子进程均退出；`full2_interruption.json` 保留证据。修正后重新启动独立 `full3`，没有并跑两套完整回归。

私有证据：工作区 `prep/N02_identity_20261123/`。全套命令使用 `-m 'not gpu and not realdata and not network'`，包含默认与 DORA CPU 测试；basetemp/TEMP/TMP/cache 使用该目录下独立绝对路径。没有降低断言、把失败标 skip 或更改依赖锁。

最终完整回归在 W 实际完成：**1686 passed、2 deselected、100 warnings，1143.21 秒，退出 0**。包含全部默认离线测试与固定 DORA CPU 测试；GPU/realdata/network 不在本轮执行范围。JUnit 为私有 `full3.xml`，完整日志为 `full3.log`。100 条告警保留在日志，含 anyio/pytest 弃用、合成栅格无地理参考与 CRS 不一致等；未把告警当作测试失败或隐藏它们。没有在 L 上运行本轮测试。

Ruff、git diff --check、修改文件 UTF-8/LF/本地链接及敏感模式扫描通过；固定 DORA clean 且仍为 0463254，契约/Schema/runtime prompts/profiles/budgets 无差异。五份原始任务 JSON 的最终 SHA 再次全部匹配固定 manifest。最终机器可读验收为私有 `final_checks.json`；源数据、候选映射、运行产物与真实配置不提交。

当前无需用户重做已完成核验。后续真实步骤仍是 Q010 的事件/多事件归属、Q011 的轨迹存储形状适配、实际输入缺件与暴露处理；完整盘点通过后才能恢复 dev 发布。没有新 GPU/LLM/平台任务、下载、收费资源、真实切分或冻结，不把本轮修复当作真实平台链完成。
