# 已踩坑与执行规则

本文件把 T00–T18、N01–N04 报告中已经复现、修复或明确记录的执行问题整理成后续规则。入口是 [根 AGENTS](../AGENTS.md)；本文件属于开发和操作规则，不是 Agent 的运行时提示词。**不得把本文件复制进 `prompts/runtime/`，也不得据此自行修改冻结协议、金标准隔离、工具语义或预算。**

维护日期：2026-12-01（America/New_York）。历史执行日志使用 UTC；日期跨日不代表另一次用户授权。

## 1. 使用与维护

- 开工先核最新用户决定、实际工作区和相关报告的最新补记。报告前半段的“未完成”、缺依赖、工具数量或截止时间可能已被后续证据接续，不能直接当作当前状态。
- 先读下表涉及的整节；改动测试或网关相关模块还要读各自 `AGENTS.md`。规则中提到的源码行为，以固定 DORA 和本轮实际安装版本为依据。
- 已有明确授权直接执行，不反复询问同一项。缺实质决定时记录到 [OPEN_QUESTIONS](OPEN_QUESTIONS.md)，只暂停依赖部分；普通“继续”不等于裁定未决的研究公平性问题。审批拒绝不得绕过，说明被拒动作、具体原因与所需决定，其他工作继续。
- 新增经验写清“实际发生什么、以后必须怎么做、证据在哪”；假设保留假设身份。被新证据推翻时修改规则并保留原报告，不把历史失败删除。
- 本文件不保存真实 token、签名 query、有效会话能力、真实配置、题目答案或可复用分享链接；不写死历史测试总数、临时 PID、旧版本号、演示数值和步骤号。

| 工作内容 | 必读章节 |
| --- | --- |
| 所有接续任务 | §1、§2、§3、§14 |
| DORA/SDK/工具扩展 | §4、§7、§8 |
| 数据、切分、冻结、评测 | §5、§13 |
| 网关、Guard、账本、证据 | §6–§9、§11 |
| AgentArts、公网、浏览器 | §9–§12、§14 |

依据：[T00–T18 验收汇总](codex_reports/T00_T18_acceptance.md)、[N04](codex_reports/N04.md)、[OPEN_QUESTIONS](OPEN_QUESTIONS.md)。

## 2. 工作区、环境与命令

1. **先定位仓库。** Git 根是 `D:\OneDrive\桌面\比赛\ict\disaster-damage-agent`，父 `ict` 只作为工作区。先看分支、HEAD、status 和已有 diff，保留用户及其他任务的修改；不凭旧报告切回历史分支或重置工作区。
2. **两个解释器分工固定。** 项目 CLI、导出、fixture、测试、DORA 调用使用 `D:\anaconda3\envs\ict\python.exe`；Ruff、文档整理等辅助编排使用 `D:\anaconda3\envs\codex\python.exe`。命令写完整路径，不依赖 PATH，不在 codex 安装项目依赖，不创建 `.venv`、重建或删除现有环境，不新增 `.ps1`/`.sh`。
3. **核现状再处理依赖。** 旧报告“缺 torch/langgraph/某包”只描述当时环境。先核当前安装、固定 DORA 源码与锁，再按任务授权处理；不重复安装，不把 pip check、直接依赖版本一致或包可导入当作完整传递锁/GPU/权重/数据验收。比较锁时按运行平台解释 environment marker。
4. **限制检索范围和输出。** 先 `rg --files` 定位，再搜索仓库或本轮指定目录；不无界递归整个 `prep`、数据盘或下载目录。PowerShell 不替 `rg` 展开路径通配符，使用 `rg -n '关键词' -g 'N*.md' docs/codex_reports`。大报告分节读，工具输出截断不能算已完整阅读。
5. **按 PowerShell 语义执行。** 不用 PowerShell 5.1 不支持的 `&&`，不把 Bash 引用/重定向照搬过来。命令字符串不是数据容器；多行内容用文件或结构化参数传递，避免 `$()`、反引号和引号插值。UTF-8、LF；辅助变量不覆盖 HOME/CODEX_HOME 等系统变量。
6. **忽略规则不能吞源码。** data/runs/cache/eval/logs 等生成目录规则限定仓库根；用 `git check-ignore` 核允许提交的源码和样例，避免忽略 `src/ddagent/data` 或 `src/ddagent/eval`。用户级 ignore 的沙箱访问告警不等于仓库失败，也不是修改全局 Git 配置的理由。

依据：[T00 预检](codex_reports/T00_preflight.md)、[T00](codex_reports/T00.md)、[T16](codex_reports/T16.md)、[N04](codex_reports/N04.md)。

## 3. 测试与验收证据

1. **临时路径全部绝对化。** TEMP/TMP、`--basetemp`、pytest `cache_dir`、JUnit 和日志放工作区内已创建的独立目录，每轮换新目录。相对 cache_dir 曾触发 pytest containment 拒绝，系统临时目录曾 WinError 5；先纠正路径和前提，不能改断言、marker 或环境权限掩盖。
2. **一次全量对应一份源码。** 开始前记录实际源码/测试/配置身份，完成后复核。期间改过文件，旧结果只能代表旧版本；补验最终变更并按任务要求完成最终全量。不要并行跑两套同资源全量；setup/internal error、主动中断、尚未结束均不算通过。
3. **计数与范围如实。** 默认离线、固定 DORA CPU、GPU、realdata、network 分列；定向集与全量重叠不相加。W 不能代验 L，FakeBridge 不能代验真实模型。哈希匹配且源码未变时可引用既有验收，明确“本轮未重跑”，不能复制旧数字当新执行。
4. **纯文档检查匹配改动。** 未改变业务或协议行为的文档任务检查 UTF-8/LF、末尾换行、本地链接、敏感内容、diff 和改动范围；无需重新推理、开公网或跑耗时全量。任务明确要求的检查继续执行；根规则中的代码验收不能用此条豁免。
5. **先修测试前提。** 新 example 加进 `test_config.EXAMPLES`，保留精确文件集相等断言；跨目录新测试避免同名收集冲突。合成签名 secret、checkpoint、有效来源文件名/类别、临时父目录与实际 CLI 参数要齐备；测试不能假设不存在的 Schema 字段或错误信封形状。
6. **不改产物掩盖平台差异。** Windows/Linux 的 PNG 编码字节可能不同，先定位库/平台及实际像素；不能未经依据重生成 fixture、改快照或放宽断言。真实影像、答案和旧运行证据不复制进合成 fixture。
7. **启动隔离用新进程。** 全套 pytest 可能已导入 eval/gold，真实 app selfcheck 在干净子进程验证；不能清空 `sys.modules` 假造隔离。DORA CPU 对照只在测试子进程设置 checkout 的 PYTHONPATH、合成 DORA_DATA、禁写 bytecode，不改用户永久环境。
8. **先看机器可读判据。** doctor 退出 0、health HTTP 200、smoke CLI 成功均不等于所有门槛通过；读取 JSON 的真布尔 ok、warnings、gates、stage1_pass 和 null/unverified。未运行、缺采样、缺外部证据不能写 PASS。

9. **按各阶段原协议写受理条件和停测条件。** N14 的 B 初版判定程序误用了 A 的首次提交门槛。B 要求报告最终受理且七项正确，首次结果另列。以后逐阶段核对初次、终态与数据完整性的口径，用首拒后成功、无回执和回执缺字段回放。保留每次失败及后续独立题，鉴权或预算触发停测时按原控制条件收束。[N14 分阶段规则与七题调度回放](../../prep/N14/B/decision_replay.json)

依据：[测试规则](../tests/AGENTS.md)、[T00](codex_reports/T00.md)、[T06](codex_reports/T06.md)、[T10](codex_reports/T10.md)、[T18](codex_reports/T18.md)、[N02 CPU](codex_reports/N02_cpu_v2.md)、[N02 坐标接续](codex_reports/N02_public_entry_and_coordinates.md)、[N04](codex_reports/N04.md)。

## 4. 外部接口与工具扩展

1. **先读实际 API。** MCP、Starlette、OpenAI、httpx 等签名以已安装源码为准；平台 API 以真实脱敏 request/response/notes/Trace 为准。网页联调成功不能补出不存在的 IAM API 样例；缺样例时保留可配置/模拟能力并说明未完成，不能杜撰 batch/probe 已实现。
2. **参数位置决定语义。** SDK `base_url` 与 AgentArts 模型服务 URL 不是同一字段语义。N01 误填 API 根导致 404；平台字段曾要求完整 `/chat/completions`。修改前核字段说明和真实样例，不通过猜路径反复消耗调用。
3. **精确解包，不猜信封。** structuredContent 优先；Q007 仅对单字段 `result`、字符串且能解析为 JSON 对象的包装解包，保留 raw_text。额外键、非对象、坏 JSON 不扩大解包，也不回退冲突文本。FakeBridge 信封、空结果、MD5 命名和输出位置须与固定 DORA 对照。
4. **扩展用独立版本。** 沿已批准 v2 路线输出独立契约/白名单/样例；默认 v1、既有导出字节、运行时 Schema 和旧登记保持兼容。新字段必须参与对应身份哈希；不能只删工具数检查扩容，也不能直接套旧扩展示例而悄悄改变原工具 Schema。
5. **复制代码核完整语义。** 带固定源码/行号/Apache-2.0 出处，核 AST、helper 和原生 CPU 信封。文本替换曾误匹配源码行号前缀；修改复制函数后复核既有兼容函数均未变化。静态 AST 纯函数对照不能宣称完整 DORA runner 已运行。
6. **辅助工具不自动获得终端证据资格。** 图表、坐标、采样、输入回显和新 calc 的输出，不能仅凭字段名/数值相等通过 A2。标量来源、公开常量角色、字段路径及量纲按显式契约定义；不要从题目字符串随意挖数字、推单位或放行全部 calc。
7. **JSON 类型保持。** bool 不作 int/number，NaN/Infinity 不写裸 JSON；字符串 `"NaN"` 与非有限数不同。工具产生非有限结果应成为可持久化工具失败，不能因序列化异常伪报磁盘故障或无故终止整会话。

依据：[T02](codex_reports/T02.md)、[T06](codex_reports/T06.md)、[T12](codex_reports/T12.md)、[T16](codex_reports/T16.md)、[N01](codex_reports/N01.md)、[N02 CPU](codex_reports/N02_cpu_v2.md)、[标量来源](codex_reports/N02_scalar_provenance.md)、[图表](codex_reports/N02_chart_v2.md)。

**N15 开源数据实测。**

- 水城在 rasterio 1.4.4 注册 COG 读取器时，GDAL 以单参数调用 opener 检查文件大小，最初的回调强制要求第二个 mode 参数，触发 OpenerRegistrationError。以后按实际注册和读取签名实现默认读模式，并核 206、Content-Range、实际字节与 SHA。该修复在本轮 12 段 GLO-30 和最终 14 波段 GeoTIFF 完成验证。[读取器](../../prep/N15/scripts/stack_shuicheng.py) · [分块回执](../../prep/N15/B/input_manifest_dem.json) · [栈核验](../../prep/N15/B/stack_receipt.json)
- 固定 DORA 的 14 通道形状报错提示把坡度和 DEM 次序写反。以后以公开工具说明、训练作者波段表、固定函数统计量及实际读取器共同核对，记录所有 14 通道、产品基线和 DN 单位。已确认 B01–B12、第 13 坡度、第 14 高程，所选产品不需要偏移修正。[核对记录](../../prep/N15/source_notes.md) · [真实数据分位数](../../prep/N15/B/stack_receipt.json)

## 5. 数据身份、事件与冻结前置

1. **隔离边界始终有效。** 不打开/打印 `public_tasks/test`、`gold_root`、`data_full/tasks`；真实数据工作限当前明确授权的 dev/公开输入和受限审计机制，不把旧任务的数据侧授权泛化成运行时读取 gold 的权限。原始数据只读，预览暴露按既有机制登记。
2. **题号必须带来源作用域。** 原生 question_id 跨维度重复；内部使用已批准的 `tN__` 身份方案，官方导出恢复正确 sample/source 下的原 ID。单题别名歧义和同题双重选择拒绝；不能只改目录名或阶段 2 掩盖旧阶段 1 的歧义身份。
3. **事件归属不能靠猜。** 不按 sample_id 末尾数字推事件，不为凑论文事件数编映射；候选、未定、批准映射分别保存。来源冲突或多事件样本留待核实，不按聚合网页统计生成逐样本事实。
4. **路径按固定数据布局解析。** 保留原始 rel_path 拼写，按实际 DORA images 根解释；不存在、目录误作文件或缺件就明确记录。不能全盘扫描同名文件、剥前缀、按 basename 或错误首个输入补接。
5. **发布 dev 与重切分不可脱节。** 发布后重切/冻结前核完整文件集、内容、题号、事件、来源；stale、错事件、额外文件/目录拒绝。失败不删除或覆盖现有清单，不重采样凑覆盖，不用改种子处理已暴露事件。
6. **盘点、规划、执行分开。** loop/reduce 形状可解析、工具名齐备、需求优化得到覆盖，并不说明输入/权重齐备或真实链可回放。覆盖脚本按真实 tools 列表/分隔格式解析，交叉核旧批次计数；保留全部候选和已批准目标，不删难题改善比率。
7. **资源先盘点再动作。** 缺影像、评分多边形、许可或权重分别列出，不能伪造影像头、用源码许可代替权重许可或自动下载完整包。正式 dev/test、切分与阶段冻结仍要满足各自前置。

8. **开发事件与原始归档划分分别核定。** N09 有 45 个 tier1 开发瓦片，现有 xBD test/hold 归档只完整匹配其中 17 个。下载文件以 `.tar` 结尾，实际为 gzip；两个完整成员表均没有许可文件。先核归档字节、格式和完整成员名，再按同一瓦片的两期原图及灾后标签做精确匹配。缺失保留未知，展示案例可以只做掩膜回归。分开记录开发白名单、可提取清单及其 SHA。[N09 归档与范围](codex_reports/N09.md)

依据：[T03](codex_reports/T03.md)、[身份修复](codex_reports/N02_identity_repair.md)、[轨迹与扩展](codex_reports/N02_trajectory_and_expansion.md)、[事件复核](14_real_data_identity_and_events.md)、[N01](codex_reports/N01.md)、[OPEN_QUESTIONS](OPEN_QUESTIONS.md)。

**N15 开源数据实测。**

- 榕江在目标时窗内没有 Sentinel-1 影像，湖南华容灾前三次过境、灾后也缺景；公开目录中同次过境的两种存储格式会导致计数翻倍。今后在缺景和启用兜底时保留冻结 AOI，按时窗和唯一过境去重，用任务方完整目录、独立目录及放宽类型和时区边界的查询交叉核实；有效覆盖和配对缺失时留 null。[冻结 AOI](../../prep/N15/aoi.json) · [三方查询](../../prep/N15/C/flood_archives.json) · [华容](../../prep/N15/C/huarong_catalog.json) · [扩大检索](../../prep/N15/C/broad_gap_check.json)
- GVLM v1.0 作者表中石门等站的经纬度半球符号与行政位置冲突。今后同时核权威行政位置、旧站范围和新站两期栅格地理覆盖，对疑点保留保守界限，不能只按地名排除训练重叠。[原表与更正](../../prep/N15/D/source_audit.md) · [足迹核对](../../prep/N15/D/input_manifest.json)
- 公开点可以定位事件，但不足以直接定义面积阴性对照。水城只有权威点、面积和长度。以后在看到预测之前登记参考邻域和面积分母，明确邻域零分母的结果。登记录像外的真实边界时须注明来源及版本。[参考范围裁定](../../prep/N15/B/reference_decision.json) · [实际门槛](../../prep/N15/B/numbers.json)

**N15b 开源场景复测。**

- **滑坡模型先用自带样例校验输入尺度。** N15 的水城 14 波段输入通过形状和分位数检查，灾后最近预测仍距公开参考点 1,436 m。N15b 的两个模型自带样例均通过正对照；灾后有 9/12 个光谱波段的云外均值偏离参考均值超过一个参考标准差，按预定方法对齐后命中该点，全区预测面积却达文献面积的 8.55 倍。今后对上游归一化方式披露不全的模型，先读训练加载器，用模型自带样例做正对照，把实际输入逐带与训练分布比较；只能取得发行样例作代理时要注明来源与有效像元口径。只记录分位数不足以验收尺度，定位和面积须分别验证。[尺度与对照](../../prep/N15b/B/numbers.json) · [独立复核](../../prep/N15b/B/independent_check.json)
- **冻结 Sentinel-1 时间窗前，先查 AOI 实际过境。** 华容 N15 的 7 天灾后窗错过了相对轨道 113 的 7 月 16 日成像，放宽后与 7 月 4 日配成对；榕江连续 78 天在三个目录查无过境。以后灾后窗至少覆盖一个同轨重访周期（单星 12 天），冻结前核查实际采集记录，按卫星与绝对轨道去重，并核对相对轨道。CDSE 部分回执只有绝对轨道，须以卫星、绝对轨道同明确列出相对轨道的目录对应；名义重访不能代替该 AOI 的实际覆盖。[原始配对回执](../../prep/N15b/C/pairing.json) · [目录与掩膜复核](../../prep/N15b/C/catalogue_and_mask_audit.json)

## 6. 路径边界与公开访问

1. **检查必须早于遍历和写入。** Windows Python 3.11 的 junction 可能 `is_symlink()==False`，rglob 仍会进入；逐层核重解析点、解析后身份与预期目录，再枚举/创建/移动。只检查“仍在根内”不足以拒绝根内 alias 覆盖其他会话。
2. **拒绝路径歧义。** 依各入口契约拒绝穿越、绝对路径、URL、ADS、UNC/设备路径、保留设备名、祖先跳转及跨会话句柄；路径参数只走已登记句柄。不能只依字符串前缀或调用方回执校验，解析后仍要核 SHA 与实际文件身份。
3. **硬链接按用途处理。** 公开资源构建和缓存已有允许硬链接的明确机制；runpack 则拒绝硬链接源。不能用一条笼统禁令破坏前者，也不能把前者的许可套到归档/任意输出。公开根只发布 images/checkpoints，受限根保持隔离。
4. **文件句柄与替换按 Windows 规则。** GDAL/rasterio/PIL 等先关闭，再用 `os.replace` 的有界 PermissionError 重试；跨文件系统按对应契约处理，不无限重试或改用不具原子性的覆盖。递归移动/删除前核绝对目标在授权目录内，只清本轮拥有资源。
5. **服务身份可读才算输入可用。** 交互用户能读不证明网关服务用户能读，沙箱创建账户的校验通过也不证明可见窗口的 Windows 账户可读。N05 的新公开根及部分资源带有仅创建账户可读的 ACL，直到可见进程启动才暴露；接收凭据前须以实际运行账户完成整个公开根校验和网关就绪检查。遇权限问题核实际身份和逐层权限，保存原 ACL，仅给所需资源最小读取权限，不全盘放宽 ACL、防火墙或系统安全设置。公开根硬链接与原文件共享 ACL；需保留原文件权限时，将受限的公开链接原子替换为大小/SHA 相同的独立副本，再只授权副本，并复核原文件 ACL、身份与内容，不能直接递归修改全部原始资源权限。
6. **admin 与 TLS 真实核验。** admin 只信真实 ASGI peer，不信 Forwarded/X-Forwarded-For；agent/admin 凭据分开，关闭 proxy_headers。公网 admin 按当前已批准入口核 403（Caddy 模板）或匹配 404（N03/N04 ingress），不能拿回环 401 或公网 200 当隔离成功。TLS 系统 CA/hostname 验证失败即停，不关闭校验重试，不向重定向或其他 origin 转发凭据。

依据：[T03](codex_reports/T03.md)、[T04](codex_reports/T04.md)、[T05](codex_reports/T05.md)、[T07](codex_reports/T07.md)、[T11](codex_reports/T11.md)、[T18](codex_reports/T18.md)、[N03](codex_reports/N03.md)、[N04](codex_reports/N04.md)。

**案例登记要在实际运行账户下验收。** N10 在沙箱内用 CLI 登记成功，但桌面网关读取同一案例的 case.json 时得到 PermissionError。以服务账户从同一对原图另行登记、重核两个 SHA 和清单后，网关预检及三问均成功。登记会产生新案例编号，即使清单 SHA 相同也须把实际通过预检的编号传给后续问答和评测集。[N10 登记与预检](codex_reports/N10.md)

## 7. 锁、事务、缓存与进程恢复

1. **锁所有权属于当前 Task。** 看见锁已锁住不等于当前调用有权执行。DORA 全局锁覆盖 `.session`、RPC、文件移出、账本/调用持久化和相应缓存发布；不能在工具返回后提前放锁。SDK/AnyIO 会话及取消作用域由同一个 owner task 进入和退出，不跨任务关闭。
2. **成功必须已经落盘。** 文件、账本、ToolCallRecord、缓存发布或答案提交涉及多个文件时按各自事务提交；flush/fsync/replace/回执生成任一失败不能交付成功句柄、URL 或 replay。公开返回固定错误语义，内部原因留安全诊断，不泄漏路径。
3. **回滚失败也要可恢复。** 持久 pending 保存作用域、已提交前缀偏移/SHA 和事务归属；启动/close 验证后保留失败尾部、撤回未完成批次。不能恢复出虚假 SUCCEEDED，不能静默隔离含已提交证据的损坏会话再复用 attempt；更早有效记录保持。
4. **会话创建与索引也是事务。** 先在暂存目录持久输入/session 再发布；仅无提交证据的创建残片可按既有机制隔离。多会话 close 共享 run index 要保留其他会话记录，重复 close 不重复追加。重启按既有 infra_aborted/重试规则处理，不生成 a3 或覆盖旧 attempt。
5. **幂等发生在参数绑定之后。** 使用规范化 resolved args 及当前契约要求的显式来源身份；step 变化不破坏相同调用重放。仅 durable SUCCEEDED 可命中，返回原 Observation/原 step，并记录本次 REPLAYED、executed=false、原 call_id；失败/拒绝不能入表，改写源文件不能命中。
6. **缓存身份来自真实字节。** 输入、checkpoint、DORA/patch、Schema/契约等按现有缓存键计算；缺权重或未知 patch 就关闭缓存，不填假 hash。命中重新核文件、执行 Post-Guard，并基于当前输入重建 frame/GSD 和本会话句柄，不继承旧会话路径/声明。
7. **缓存回滚不能伤及别人。** 未完成发布不能被命中；按 publication_id 区分同内容键的不同发布，旧失败不能删除后来另一会话成功条目，也不能让遗留键永久阻塞无关会话。
8. **断连与停止按受理状态处理。** 已受理操作按 shield 完成原子事务；验证无 pending、锁释放且后续调用可继续，不能强断言断连必须取消。初始化失败、超时、崩溃、重复/跨任务 stop 都回收子进程树和采样线程；Windows fallback 等待要有界。
9. **usage 在关闭前补齐。** expired 但尚未首次 close 的会话沿既有规则回填已知用量；首次关闭后记录不可变。runner 文件写盘失败也尽力交付已知 usage 并按故障原因关闭，不把 state=closed 单独当成功，还要看 reason/退出码。

10. **切案初始化超时先对齐主机电源事件。** N13 从 Florence 切回 Santa Rosa 时需重启案例专属服务组。失败调用锁等待为零，Windows 的合盖待机覆盖了绝大部分请求时长。以后将 HTTP 起止、账本、`executed`、锁等待及系统待机出入时间对齐。采样在服务就绪后才开始，初始化失败时 RSS、显存和具体子服务可能缺证。比赛工作站执行和录制期间保持开盖接电。清醒主机上的锁、服务切换、握手和 RPC 共用工具预算，超时后核迟到结果及所属进程回收。[N14 取证与事件记录](../../prep/N14/A/e11_forensics.json) · [工作流验收协议](platform_eval/n14_protocol.md)

11. **换案后按当次分割账本判定冷启动，按网页记录判断交付。** N14 正式 Santa Rosa 复用同案服务，热分割 HTTP 耗时 4.922 秒，网页交付。随后切到 Florence，冷分割 HTTP 耗时 62.328 秒，网页报错。同窗控制台 Santa Rosa 冷分割 HTTP 耗时 63.031 秒，从分割请求开始到下一业务请求开始共 65.626 秒，控制台仍交付。N13 方案 A 也曾在两次 Florence 冷启动后正式交付。以后记录上个案例、`cold_start`、缓存命中、锁等待、工具及 HTTP 起止。测量两次请求之间的等待应从上次 HTTP 响应结束算到下次请求开始。判断网页无输出多久还需浏览器逐段接收时间或平台追踪，现有样本无法确定正式渠道的超时阈值。[N14 四次调用与 N13 对照](../../prep/N14/D/cold-start-review/route-comparison.json) · [正式网页历史时序](platform_eval/n13_session_timing.md)

12. **双案交替前，在同一个产品网关进程预热两个案例。** N14b 的双组实测中，模型在推理后留在主存，两个案例均已分割后，后续四次切案都复用了服务。以后先核 N15 已释放 GPU，再测整卡显存、系统可用主存及两组进程工作集；以真实 MCP 新会话、关闭结果缓存的六次交替调用验收热分割。网关上限设为 2，第三案进入时回收最久未使用的一组；进程重启后重新预热并核驻留。管理客户端在一次分割落盘后关闭会话时读超时；先核已有会话终态和所属进程，再决定是否重验，保留中断记录。未提交报告的预热会话经管理端主动收尾后，实测终态为 `aborted`、原因为 `done`。关闭请求使用新连接；若超时，只读核对归属本轮的会话及回放文件，再核成功分割和掩膜。Windows 上多个桌面进程会持有 WDDM 的 `C+G` 上下文，排查 N15 时需结合进程身份、任务、服务和监听表，身份未知的条目单列。采样频率、工具耗时、客户端往返与原始账本精度分别记录。[预热收尾和进程检查回放](../../prep/N14/D/n14b-window/offline-preopen-recheck.json) · [双组容量](../../prep/N14/D/n14b-local/capacity-20261202T015215Z/result.json) · [第一次收尾中断](../../prep/N14/D/n14b-local/verify-20261202T020238Z/result.json) · [独立六次交替](../../prep/N14/D/n14b-local/verify-20261202T020658Z/result.json)

依据：[网关规则](../src/ddagent/gateway/AGENTS.md)、[T06](codex_reports/T06.md)、[T07](codex_reports/T07.md)、[T08](codex_reports/T08.md)、[T10](codex_reports/T10.md)、[T11](codex_reports/T11.md)、[T12](codex_reports/T12.md)、[标量来源](codex_reports/N02_scalar_provenance.md)。

## 8. Guard、零值、尺度与工具解释

1. **成功信号逐层读。** HTTP 200 和 MCP isError=false 仍可能承载失败 Observation；Observation.status=ok 的提交仍要读 result.verdict。原版 stub、任何 error 键（含 null/空串/false/0）、缺输入 note、缺必需输出都按对应规则失败，不能靠 JSON 能解析就签成功。
2. **有效零不能与缺数据混用。** 真正全零掩膜/空 FeatureCollection 要有实际文件和相关输入链；null、缺 key、缺输入、原版回退 0 各有不同语义。Q005 的工具/字段/条件例外不能扩大，不能补 0、删除 value_outputs 或修改 DORA 让边界看起来正确。原版筛空产生 null 几何占位时按 Q2 拒绝，不能伪造有效空。
3. **shadow 保持对照公平。** enforce/shadow 共用规则和固定顺序，shadow 只记录事件，不改工作参数、bindings、notes、Observation、预算或结果。P1/S0 始终 enforce；测试要选真正可到达目标检查的 profile，不为保留旧断言放松前置规则。
4. **GSD 来自输入来源。** 按 grid_source/frame_from 的确定边追溯实际公开声明或受支持的米制投影，不搜索任意祖先，不抄工具文档的 0.8、不凭影像猜。声明来源与独立测量分开；必填 GSD 缺失由 P1 先拒，P6 不替它补缺。
5. **frame 来自真实来源。** PNG 无 CRS 合法，pixel 与 world 不混用；派生 GeoJSON 的默认 EPSG:4326 不能覆盖已知像素来源。原始 GeoJSON 的默认语义按现有契约处理。没有时间戳就记录未检查，不能虚构已验证灾前/灾后时序。
6. **数值和坐标严格核。** bool 不作数值/索引；像元轴、边界、真实栅格头、输入 SHA、affine/CRS 独立核验。定位/采样输出不能作损毁终端统计；原始矢量的 CRS/面积属性未经支持的来源验证，不直接开放给要求可信面积的工具。
7. **算法说明核固定源码。** `vec.connected_components` 的 vector 模式返回 `int(len(gdf))`，应解释为矢量要素/对应连通区域数；不能描述为拓扑合并算法或精确建筑栋数。accepted 只证明现有检查条件满足，不证明每句模型自然语言正确。
8. **错误归因保留因果层次。** Q1 先拒绝 OOM 时并未执行 Q2；旧文件没被提交可另取 Q2 companion 证据，不能把两种检查都算在同一次主调用。失败的工具输出不因落在磁盘上就成为可用账本证据。

依据：[T05](codex_reports/T05.md)、[T08](codex_reports/T08.md)、[T09](codex_reports/T09.md)、[T11](codex_reports/T11.md)、[T17](codex_reports/T17.md)、[空间统计](codex_reports/N02_spatial_stats_v2.md)、[坐标接续](codex_reports/N02_public_entry_and_coordinates.md)、[真实本机演示](codex_reports/N02_minimal_mcp_and_real_local.md)、[N04](codex_reports/N04.md)。

**面积换算先核字段单位。** N09 的灾后标签全部有浮点 GSD，归档格式核验只能证明字段存在。原论文同时说明了最终融合影像的物理尺度不确定。单位无出处时，按预登记保留参考尺度的缺失，另列像元误差及同声明尺度误差；重新取得字段字典后再评估是否登记新版本。[N09 面积结果](38_seg_accuracy_results.md)

**核首次提交须保留进入答案检查之前的拒绝。** N14 的一次本机报告中，可选文字摘要里的斜杠触发 S0，三次提交在该层被拒，七项数值与引用均与最终受理记录相同。统计首次受理时从调用账本定位首次提交请求，并与提交记录核对。诊断时可在离线副本中单独省略可选摘要或替换斜杠，逐次记录 S0 结果。工作流用原生七项和步骤提交，省略可选摘要。[逐步离线对照](../../prep/N14/A/row03_s0_replay.json) · [工作流配置](platform_eval/n13_workflow_checklist.md)

## 9. 凭据、持续 owner 与脱敏

1. **凭据不进可见载体。** agent/admin/signing/API key 只经获批受保护流程进入进程环境；不进命令行、真实值配置、文件、日志、截图、DOM 导出或聊天。鉴权编辑控件展开时只做最小必要交互，不截图/全 DOM 采集。
2. **先建立可持续控制，再接收凭据。** 浏览器 JS、一次性 REPL 和短命工具会话不能作为唯一副本；闲置重置后平台只回填脱敏值，无法恢复原 token。持续 owner 保有环境并能重启子服务，保留控制会话 ID/PID/所有权和不含秘密的交接记录；接续先验证控制通道。
3. **阶段关停与最终清理分开。** 沿已批准的同日固定 token 流程时，切工具面/诊断阶段只停子服务，不能提前 finalize 唯一 owner。先证明后续获批阶段仍可复用，再交接；当天最后关窗才清理。需要轮换时按既有授权同步资产鉴权、重发布绑定和正式运行时验证，不因浏览器重置自行轮换。
4. **丢失先查无秘密状态。** 核端口、进程创建时间/所有权、deadline、owner 是否可用及现有同步记录；不读取/打印进程环境，不猜 token，不从控制台掩码反推。确实需恢复性替换且授权不足时一次说明原因与影响，不能反复重演同一丢失流程。
5. **脱敏覆盖完整传播链。** runner 文件、工具参数/fallback 出站、submits、证据 JSON/HTML、异常和库日志都纳入；只清 runner 子目录不够。Authorization/Proxy-Authorization 覆盖 Basic/Digest 等，移除完整物理行头值，防逗号/引号后的 nonce/response 残留；后续 traceback 保留。
6. **相对 URL 也是能力。** `/artifacts/...?...&sig=...` 与绝对签名 URL 同样敏感；先对 DOM/下载观察结果的所有相关字符串清 query，再输出或落盘。不能只匹配 `https://`；同时处理 URL userinfo、Referer、自定义鉴权头与异常文本，不能让内部链接前缀豁免不可信文本。
7. **脱敏不改变数据类型。** 逐字符串处理，布尔/数值/null 保持原类型；token 用量数字不能误判为密钥。版本串不能因通用路径启发式被错误删掉；安全诊断只使用允许的字段，不靠全量转字符串再替换。
8. **浏览器超时不等于操作没发生。** 下载、提交、发布或页面观察超时后先恢复既有标签并核结果，再决定重试；不要盲目重复 Enter、下载、推理或轮换。专用工具审批拒绝按已观察目标和明确授权解决，不能换隐蔽接口绕过。

9. **MaaS 首次拒绝按单次请求定位。** N14 的首个模型请求收到 403，业务工具调用为零，用户随后确认当时预置服务尚未开通。原客户端没有保存厂商细分码，控制台当日统计混合了多个来源。以后在收取 Key 前先核对同区、同型号的预置服务状态。发生拒绝时只留本次 HTTP 状态与已知官方细分码，无法精确对应时保留未知。中断后逐题核对原回执，在独立目录结转未结算的费用预留，再继续尚未完成的题。恢复入口应防止重复派发。[首个请求与费用](../../prep/N14/B/first_request_incident.json) · [同一请求的安全诊断验证](../../prep/N14/B/maas_diagnostics_synthetic.json) · [恢复与费用回放](../../prep/N14/B/recovery-replay.json)

依据：[T10](codex_reports/T10.md)、[T12](codex_reports/T12.md)、[T16](codex_reports/T16.md)、[T18](codex_reports/T18.md)、[N03](codex_reports/N03.md)、[N04](codex_reports/N04.md)。

**控制台鉴权用保存后的请求验证。** N14 的网关将临时凭据送到 Windows 系统剪贴板，浏览器自动化的独立剪贴板却为空。操作者在遮盖框手工粘贴并保存后，两次控制台工具发现均返回 200，列表显示五个工具。以后先核资产、鉴权 Header 名和目标遮盖框，保存后用该时段的网关状态和控制台工具名验证。交接时在旧进程退出前验证原凭据和监听归属，新进程重新预热并沿用已批准的绝对截止时刻。[N14 鉴权记录](../../prep/N14/D/window/asset-auth-update.json) · [网关交接回执](../../prep/N14/D/window-retest/handover-verified.json)

**凭据交接前须由浏览器工具确认目标地址。** N14 接续窗中，本机及公网探针通过，控制台点「更新工具」时网关仍在 initialize 返回 401。准备在遮盖框更新鉴权时，Windows 浏览器工具无法可靠识别当前地址，停止了当回合的计算机操作。遇到此情况先保留请求时间、方法和 HTTP 状态，暂停隧道、从外侧核查健康请求并保留同窗 owner。恢复操作须先核准可识别的控制台来源和资产，再按本节的遮盖框流程更新并验证。此次恢复后，操作者在已核明的专用资产页面填入当窗凭据，网关记录了两次成功的工具发现。[同窗凭据交接与发现记录](../../prep/N14/D/area-retest/n14-user-handoff.json) · [工具同步记录](../../prep/N14/D/area-retest/asset-sync-attempt.json) · [暂停后的外侧与回环探针](../../prep/N14/D/area-retest/pause-independent-probe.json)

## 10. AgentArts 发布与正式发送

1. **成功阶段分别记。** 文字回复、草稿、版本提交、部署、控制台发现、正式网页发现/调用和真实 accepted 各自取证。网页/API/Trace 的完成也分开；不能用草稿或平台内部统计工作流替代项目 MCP 正式链。
2. **工具面变化完整同步。** 停网关 → 换本轮独立配置 → 重启并核精确 tools/list → 刷新已有 MCP 资产 → 逐名核实际表格/选择器与勾选 → 提交版本 → 部署到获批既有运行时 → 同步网页 → 重新生成链接。控制台旧数量标题和“暂无数据”不能证明当前数量或底层没有 Schema。

   N14 复制的 MCP 节点需重新核异常设置。初版十个工具都出现异常端口时，仍有支路未接好。以后保存并重新打开草稿，逐节点回读工具、超时、重试和异常模式。沿异常连线核对阶段出口及其到结束的边，再核结束正文绑定和每项统计引用的共同截止时刻。代码节点在本机跑通后，还须对照托管 Python 3.9 沙箱的模块、内置函数和属性限制，按最终粘贴内容做静态检查及同案回放。首版本机回放曾使用托管环境禁止的类型查询和 URL 库；改用保持布尔隔离的数值校验及固定来源的链接校验后，两案回放通过。N14 将空回执送入独立「解析分割」节点时，调试面板标题显示「成功」，实际 `isSuccess=false` 并含预期分割阶段异常。改用合成成功回执则返回掩膜、类别与毫秒截止时刻。以后先核 `isSuccess`、错误码和输出值，再据官方语义核异常出口抛出的信息与指向结束的连线，最后核网页实收正文。十个在线节点代码中，有九个各少一个文件末尾的换行。逐节点比对编辑器行数、原始文件 SHA、仅去掉一个末尾换行后的候选 SHA 和语法树，分别记录字节和逻辑是否一致。[租户源码复核](../../prep/N14/C/tenant_graph_audit_extended.json) · [本轮云端节点调试](../../prep/N14/C/tenant_node_debug.json) · [官方异常节点](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0082.html) · [重载画布逐项读回](../../prep/N14/C/tenant_draft_readback.json) · [N14 工作流记录](codex_reports/N14.md) · [官方沙箱说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0067.html) · [最终节点静态核验](../../prep/N14/C/canvas/sandbox_check.json)
   N14 专用资产的「工具调试」弹窗遮住了下方操作栏。选择器能找到「更新工具」，网关却没有收到新的工具发现请求。关闭调试弹窗、点击当前可见操作栏后，网关记录 tools/list 返回 200。以后以当前窗口发出的真实发现请求复核预检时间和结果。[弹窗遮挡时的预检](../../prep/N14/D/area-retest/gate-FLdebug214fc541.json) · [关闭弹窗后的发现回执](../../prep/N14/D/area-retest/gate-FLconsoleaa42777d.json)
   N14b 编辑两份 MCP 资产时，「编辑」文字中心均被右侧浮层 `modules-right-sidebar-top` 遮住，同一控件的铅笔左缘命中 `IMG`。遇到相同遮挡，点击铅笔露出的部分，再核对表单里的资产全名和 Authorization 遮盖输入框。[两份资产的编辑表单交接](../../prep/N14/D/n14b-window/asset-edit-handoff.json)

3. **新链接必须单独确认。** 额度、版本或分享范围变化后重新生成链接，单独读取确认 URL 已改变，再经控制台“立即访问”打开。旧零额度链接曾在网关零请求时返回 `AgentArts.11010304`；这种结果不能归因 Schema 或传输。记录实际渠道版本与链接关系，不用目标版本冒充实际访问版本。
4. **每次发送前做当前预检。** 当前配置 `check-public`（TLS、鉴权、admin、GET405/Allow、精确工具集）和公网 `probe-runtime --pool 1` 通过；控制台最近一分钟实际 tools/list=200，相关预检时段无401。控制台成功不证明已发布绑定的凭据相同，正式运行时仍需单独验证。
5. **检查与 Enter 同一次工具调用。** 先填内容，再以最新追踪时间计算预检年龄；N04 用55秒保护，超出就刷新。检查和发送分成两次调用曾被排程拖至75秒；不能用准备时的时钟证明发送有效。预检只刷新必要步骤，不擅自重复业务发送。
6. **控制变量，保留无效实验。** strict/compat 若实际 Schema 相同，不能称其对照证明 nullable/Any/pattern 差异。工具数变化时保存精确集合、Schema/描述身份及原工具兼容性；按当前批准流程的条件执行后续分支，首次有效失败要求停窗时立即停。旧链接/过期预检/中断另标有效性，失败原记录保留。
7. **不凭界面报错猜根因。** 查看是否到达网关、HTTP/RPC、401、list/call 及时间段。发布快照保留旧 token 在N04曾是推测，不能写成确定根因；无 MCP 的正式版本也失败过，不能把笼统插件错误全部归咎工具数或嵌套 Schema。
8. **配额与资源使用当前证据。** MCP 服务数与工具数配额不同；N04已验证20工具发现，不证明20个工具均完成业务调用。24工具/S6原计划默认不测，后续扩大须核当前官方能力与用户范围；不把旧限制写成永久平台事实。不因发布/网络故障租GPU、建实例、换模型或启用收费观测。
9. **使用获批应用与载荷。** 保持独立测试应用、当前租户和现有体验额度，实际次数按本轮授权。已有应用/额度/演示授权不重复询问；审批确需具体对象/额度/载荷时说明被拒来源并一次补齐。未经用户授权不发工单、消息或联系其他对话/观察者。

10. **共享控制台域名与产品身份须一并核对。** N08 的产品版本已显示部署成功，网页渠道仍单独标记「有新版本」。接续时浏览器因共用控制台域名未获访问许可而停止。交接中应分别保留应用、资产、实例部署状态、网页实际版本和额度。若域名授权被拒，暂停对外隧道，记录外侧健康状态及本机凭据 owner，再请用户确认该域名内的具体操作范围。[N08 平台记录](codex_reports/N08.md#阶段-d-平台部署与正式渠道)

11. **比较地址本身，分清业务链接的三处来源。** N08 调整额度后，链接单元格的「已过期」提示改变，实际地址却仍相同。换发前后只在内存提取并比较完整渠道地址，经控制台打开后再核对实际页面。正式答复给出的本机报告链接要与本次提交的原始链接按完整字节核对，展示证据只保留指纹。重新签发一个可用报告链接不能证明用户当时收到了正确的链接。[两例正式验证](codex_reports/N08.md#两个正式案例均已完成)

**网页渠道设置图标受页面宽度挤压时，先临时加宽浏览器视口。** N14c 路线二发布时，操作者加宽视口后通过正常控件完成渠道配置。以后遇到相同现象，调整视口、打开设置，操作后恢复原尺寸，再独立读回实际网页版本、租户范围和每日限额，并核对换发前后的地址。[本次渠道配置与换发](codex_reports/N14.md#n14c--路线二发布到既有实例) · [既有限额控件处理记录](26_publish_bisect.md)

**核配额要看同一租户的实际用量和单位。** N10 的体验版介绍列 10 次免费评测实验，同一租户「套餐用量」却显示 0 / 0 次，资源与订阅仍有 20 CU。读数分别记录；网页渠道每日上限、平台评测任务次数及裁判消耗的 CU 分别核验。试运行 token 还要核是否覆盖正式应用所用的模型供应商。[N10 现场核对](40_platform_eval_results.md)

依据：[N01](codex_reports/N01.md)、[N02 草稿联调](codex_reports/N02_agentarts_synthetic_integration.md)、[N02 正式发布](codex_reports/N02_agentarts_published_validation.md)、[N03](codex_reports/N03.md)、[N04](codex_reports/N04.md)、[发布排查手册](26_publish_bisect.md)。

**知识库与套餐用量。** N10 比赛租户的套餐介绍列 10 次，实际用量显示免费评测 0/0；网页每日调用上限是另一项设置。留存同一张截图中可见的名称与数值。六篇文档分两批上传，检索前等待解析返回；排名与页面分数分别记录，并在预期文档核到支撑段。加载占位符不能当作解析失败。草稿重新打开后编辑器会去掉提示词末尾的换行，保留上传源和读回指纹。[N10 实查](40_platform_eval_results.md)

**网页报错后先核本次会话。** N10 两次 Santa Rosa 正式提问都曾出现网关已受理、网页只显示系统错误。按发送时段、案例和账本会话创建时间绑定结果，分别登记用户可见答复和后台报告。提交文件的修改时间可能晚于下一题发送，不能单独据此认定缺少提交。知识类原答中的文档名可核引用；同次切片须另有面板或追踪证据。报告的 TSV 表头、英文步骤和中文合计项同义词也可能触发固定核对器漏识别，须保留原判和逐项人工说明。[本轮实测及逐维配对](40_platform_eval_results.md)

N14 两个控制台案例均首次受理并交付。正式网页两题均见进度，首题 Santa Rosa 的数字和链接正确，整段正文与同会话记录重建的工作流输出指纹不同。第二题 Florence 先显示系统错误，8.866 秒后 `submits.jsonl.at` 记受理，9.707 秒后 `calls.jsonl` 提交行的 `metrics.ended_at` 记调用结束。以后分别保存网页进度、终态、原链接、后台受理时刻及工具结束时刻。正文逐字核对须用同一会话重建，实际路由须有平台节点追踪。按冻结协议在首次失败处停测、回退并核最终渠道。[两案调试与正式网页结果](codex_reports/N14.md#正式网页五连测) · [第一题正文对照](../../prep/N14/D/area-retest/verbatim-R01a.json) · [第二题时间字段](../../prep/N14/D/area-retest/formal-R02a-receipt-timing.json) · [回退与关窗](../../prep/N14/D/area-retest/rollback-and-channel-closed.json)

**核实工作流是否原样提交，要比较网关收到的答案内容。** N14 四次运行的十个工具顺序、影像句柄、统计类别及证据引用一致。控制台两次提交均为冻结汇总代码输出的七个原始统计值。正式两次各只有一笔提交，除七项外均带非空 `model_summary`，面积值按两位小数提交。这排除了这两笔答案由冻结汇总代码原样传入提交工具。以后同时核查提交字段、原始数值、网页显示的七项数值及本次原链接，并单独比对网页整段措辞。模型生成或网页展示环节都可能影响措辞，归属具体环节须取得同会话节点追踪。连接数和工具顺序只能作旁证。[四次提交与路由对照](../../prep/N14/D/cold-start-review/route-comparison.json) · [首题网页原文指纹、七项与链接](../../prep/N14/D/area-retest/verbatim-R01a.json)

**挂载技能后须用同次调用链和提交载荷确认正式路径。** 上窗发布并挂载了工作流，工作流控制台直接调试两案均按冻结逻辑提交；正式网页两案却都出现了汇总代码没有生成的字段。以后先在单智能体应用预览中查一次该技能的调用，再逐题查正式会话可归属的调用链，按同次统计回执核七个原值与后台原始字段。分享页没有可配对调用链时将路径登记为未知，仍可独立核网页数字、步骤和本次链接。[发布及挂载回执](../../prep/N14/D/area-retest/workflow-published-skill-and-model.json) · [旧窗四次载荷回放](../../prep/N14/D/n14b-evaluation/archived-payload-replay.json) · [应用调试与正式观测入口](codex_reports/N14.md#n14b--工作流调用链取证)

**应用预检分别核对技能选择、受理和用户交付。** N14b 的预览模型确实只调用目标技能且案例编号正确，平台标记成功，结果栏却为空。网关未开案，网页只有一行工具调用提示。以后分别核同次函数名与输入、技能输出、后台实际受理的七项及网页原链接。遇到同期初始化 401 时保留实际时刻和状态，仅凭时间重叠无法确认发起资产、凭据或失败节点。[预览技能与空输出](../../prep/N14/D/n14b-window/trace-previewR02.json) · [终态及网关时序](../../prep/N14/D/n14b-window/previewR02-post-send-http-0401.json)

**工作流结束时，分别核对展示文本、技能返回值和异常出口。** N14b 应用预览选中了报告技能，父应用的结果栏为空；N14c 检查草稿时看到结束节点已有指定回复，输出参数尚未配置。以后分别核对指定回复模板引用的输入变量、供调用方读取的输出字段及其上游类型，保存后重载验证，再用同次调用比对技能输出与网页终态。官方说明直接绑定工作流的智能体会总结输出参数形成的 JSON。异常节点会抛错并中断当前分支，即便连到结束也不产生成功路径的正文；要确认阶段失败文案到达用户，须核对实际走过的异常分支、调用方收到的结果和页面文案。[草稿重载记录](../../prep/N14/D/n14c-offline/draft-end-output.json) · [预览调用详情](../../prep/N14/D/n14b-window/trace-previewR02.json) · [结束节点](https://support.huaweicloud.com/lowcode-agentarts/end_node.html) · [异常节点](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0082.html)

**聚合节点的显示名与引用名要分别读回。** N14c 草稿把开案、分割、统计、提交和返回五个抛错出口换成五个阶段文案节点。变量聚合面板显示 `Group1 String`，结束节点引用的字段实际是小写 `group1`。以后从引用选择器读取实际字段，硬刷新后核对成功正文与五个失败正文这六个来源，再分别核对结束输入、结构化返回字段与指定回复模板。沿端口清点每条异常连线，逐条比对其源节点、阶段出口和方向，检查失败后是否还会触发提交。本次图中 28 个节点、47 条边，其中 20 条异常连线归入五个阶段。[硬刷新后的节点、边和引用](../../prep/N14/D/n14c-offline/terminal-tenant-readback.json) · [六路聚合面板](../../prep/N14/D/n14c-offline/six-source-group.jpg) · [结束节点面板](../../prep/N14/D/n14c-offline/six-source-end.jpg)

**画布返回的阶段文案须继续核到技能调用方。** N14c 的分割节点超时后，错误分支、变量聚合、结束节点均有非空文案，画布的展示输出和字符串返回相同。该草稿按前置门槛止于画布，尚无新版技能的父应用回执。以后逐层记录同次执行的失败节点、两个结束输出、父应用技能结果和用户收到的正文。资产发现成功且与握手失败时间接近时，只有可归属同次运行的版本与请求才能验证凭据快照机制。[画布结束输出](../../prep/N14/D/n14c-window/canvasR02-end-details.json) · [前窗父应用结果](../../prep/N14/D/n14b-window/trace-previewR02.json)

## 11. MCP 传输与诊断证据

1. **保留已验证默认值。** `get_stream=false`、stateful；鉴权通过后 GET405 且 Allow 非空，无 token GET仍401。可选stateless必须 `session_idle_timeout_s=null`，不能为页面错误随意改默认状态或关闭鉴权。
2. **单连接池验证不能省。** 独立GET200 SSE长流在本地pool1已复现后续tools/list PoolTimeout；默认GET405消除此复现。AgentArts内部连接池/调度机制仍不可见，不能把本地机理推为已证实的平台内部实现。
3. **追踪覆盖拒绝和异常。** 置于Auth外层，涵盖401、请求预读异常、断连和取消；只记批准的HTTP/RPC方法、状态、耗时、User-Agent等元数据，传输session ID仅hash。不记录Authorization、参数、请求/响应正文或有效会话能力。
4. **客户端来源按证据划分。** 本机探针、控制台预检、正式运行时分文件/时段保存；相同User-Agent不能独立归属，SDK本地显示的UA也不能当平台证据。平台list可早于GET，保留实测顺序，不能套固定时序重写日志。
5. **发现验证三项分别核。** 工具数、精确名字集合、Schema/描述哈希都要对；多、少、重复、分页遗漏分别失败。旧“应为1工具”断言曾把实际发现成功误报失败，调整探针应基于明确配置，不能临时放松产品判断。
6. **诊断配置与生产配置分开。** 用本轮独立副本比较传输/工具面，记录来源和哈希；不为验证覆盖真实配置、冻结Schema或实验预算。工具发现成功只证明传输/发现，不证明task_open、感知、提交或证据下载业务成功。

依据：[T07](codex_reports/T07.md)、[T18](codex_reports/T18.md)、[N03](codex_reports/N03.md)、[N04](codex_reports/N04.md)、[发布排查手册](26_publish_bisect.md)。

**核对变量类型时要看网关实际接收的 JSON。** N14 的 Florence 草稿中，来源变量显示 Number，首个矢量化节点却发送字符串，P1 拒绝并返回 E-01。以后联合核对节点来源、资产导入类型和同次调用账本，离线分别回放数值、字符串和省略字段。独立资产将该字段列为可选 number，重建节点后同案实跑确认三个请求均传来数值 GSD。[首次调试](../../prep/N14/D/window/debug-florence-01.json) · [原会话回放](../../prep/N14/D/window/florence-gsd-replay.json) · [独立资产读回](../../prep/N14/D/window-retest/asset-discovery.json)

**分类统计须逐项核对类别参数和原始回执步骤。** N14 的四个面积节点均在画布绑定了分类，网关实际收到的请求却全部遗漏分类键。首次执行成功，其余三次按 §7.5 重放，控制台七个统计工具的错误标记均为 false，汇总代码仍拒绝重复步骤。以后逐项核查节点绑定、原始请求键及值类型、`executed`、重放来源和回执步骤。云端只显示通用异常时，用当次原始回执在未超时的条件下重放，保留原因尚未确定的平台行为。调试未受理时按发布条件停止，分别记录正式发送数和关闭后的实际版本。[云端复测](../../prep/N14/D/window-retest/debug-florence-02.json) · [离线复核与指纹](../../prep/N14/D/window-retest/aggregate-replay.json) · [关窗读回](../../prep/N14/D/window-retest/channel-closed.json)

**工作流 MCP 节点可能无法正确传递「具体类型或 null」的可选字段。** N14 的可选数值被传为字符串，独立资产改报纯 number 并重建节点后，同案三次收到数值。声明为整数数组的矢量化分类正常到达，声明为「整数数组或 null」的面积分类四次均缺键。面积描述改为可选整数数组并重建节点后，同一 Florence 案的四次调用均收到各自整数数组，回执指向四个独立步骤。Santa Rosa 也复现了该结果。工作流专用工具描述应保留字段可省略的约定，只列具体类型。同步后重新打开节点核实资产、字段类型和全部绑定，再逐次比对网关实收的参数类型、类别值与回执步骤。[原始五工具描述](../../prep/N14/D/window-retest/tool-definitions.json) · [独立资产字段读回](../../prep/N14/D/window-retest/asset-discovery.json) · [此前的 Florence 调试](codex_reports/N14.md#d--正式网页) · [本轮 Florence 实收类别与回执](../../prep/N14/D/area-retest/debug-florence-verification.json) · [Santa Rosa 复核](../../prep/N14/D/area-retest/debug-santa-rosa-verification.json)

## 12. 正式业务、证据页与性能口径

1. **提交引用来自真实步骤。** 文件句柄与标量value_ref不同；没有标量artifact不代表没有统计引用。当前 `task_submit_answer` 的 evidence 使用平铺字符串：

   ```text
   evidence[实际数量字段] = "@s<实际计数步骤>.count"
   evidence[实际面积字段] = "@s<实际面积步骤>.area_m2"
   ```

   此处为契约写法示意，非固定步骤的JSON载荷。内嵌 `{value_ref: ...}` 已被A1拒绝；发送前核实际Schema/契约，不把本次演示字段、结果或步骤硬编码成通用策略。
2. **被拒按反馈修正。** 查实际字段/引用、成功调用与A2必要链，不造ref、不改Guard、不重开会话绕修订/补算预算。保留完整submits，最终accepted不能覆盖被拒历史；fallback不能替换已接受agent答案，也不能在prefilled无回答时拿脚本值合成提交。
3. **验收包含真实产物。** 核本轮新文件、时间、shape/dtype/值域、grid/frame、输入SHA、持久调用/账本和最终verdict；证据页查看实际三图层加载/切换及明细，下载派生产物SHA与回执逐一核对。HTTP200本身不证明业务成功，传输call数与账本不一致时如实保留未知。
4. **展示副本不改审计原件。** RGB重建/叠加用于展示，分析输入独立标识；从副本生成展示，不修改原calls/submits/replay/原图和既有哈希。签名下载只允许登记产物/派生展示，复核路径身份、SHA、有效期、完整path和重复query；页面文字不得伪装内部下载入口。
5. **预热只证明实际覆盖。** 合成光学warmup仅加载对应模型，不是R-gold感知缓存预热，不证明SAR、真实新影像或所有服务已热。恢复`.session`原字节与mtime，原来不存在就仅清本次指针，固定点文件不能误用普通safe_leaf阻断恢复。
6. **耗时口径分开。** 初始化、RPC（含模型加载）、整会话、发送到accepted和网页观察上界分别记录；没有精确完成事件就不能把首次观察时刻称精确生成耗时。冷/热、执行/缓存分列；任一热工具超过当前已批准80秒停止规则时按规则停，不能改DORA参数或异步轮询规避。
7. **资源缺证据保持未知。** NVML整卡显存、目标进程树RSS、采样间隔/缺失原因写清；null不能算门槛通过，离散nvidia-smi样本不能冒充进程NVML或真实瞬时峰值。单卡、设备容量、重复次数和完整E2E条件分别验收。
8. **成品边界如实。** 本机历史影像dev accepted、离线播放、FakeBridge、AgentArts草稿/正式网页、云端独立服务、全新影像泛化和精度评测分别表述。研发电脑关闭后仍可发起新分析是云端成品的独立验收；本机隧道成功不能关闭该待办。模型配置显示名不等于精确上游修订身份。

9. **产品模式先查实际检查与持久化边界。** N08 设计核对发现，示例配置的 `base` 只切换 P2–P8 和答案检查，Q3 记录有效空、Q4 记录非致命告警，Q5 负责持久化。设计审计折叠区时应单独说明落盘失败如何返回，不能凭 profile 名称判作已经有可下载的结果。旧 DEMO 的打开键含 UTC 日期与题号，同日重开会冲突。可复用的案例编号与每次分析的会话身份须分别设计。见[网关规格](03_gateway_spec.md)、[N08 阶段报告](codex_reports/N08.md)。

10. **声明的波段数与文件编码分别核实。** N08 选定的三对开发影像均声明 RGB，实际六张 PNG 全是带全不透明 Alpha 的 RGBA。仅按三通道文件准入会排除全部候选。选案例时核真实编码与 Alpha 极值，再按固定感知源码确认使用的通道，保留输入原始 SHA。见[N08 素材核验](codex_reports/N08.md)。

11. **报告应从本次运行的工具回执取数。** 报告复核成功调用的输入边、掩膜 SHA、类别集合、声明 GSD 和输出字段。区域数量应与本次 GeoJSON 要素数对应。以真实开发集影像回归时，两台网关在各自干净的进程中启动，防止 pytest 收集过的离线评测模块触发网关启动隔离检查。页面截图走回环网关的实际报告，PDF 走同源无链接打印视图，避免能力地址进入 PDF 注释、页眉或页脚。[真实开发集回归](../tests/realdata/test_product_dev_reports.py) · [阶段报告](codex_reports/N08.md)

12. **模型拒答也可能通过工具提交。** N08 的一个真实问答把拒答原文写入 `model_summary`，全部数值为 null。客户端一度因缺少测量值而误显「未完成」。复核时按原提问、同一会话的受理记录、回执和显示原文逐项核对。另一次直接文字拒答则核对模型消息。原始错误显示单独保留，使用同一已落盘回执走回环 HTTP 验证修正，避免重复付费。Q5 写入失败优先显示「未完成」。纯文字提交的确认时间单列，完整报告用实际统计提交的时点。[N08 阶段报告](codex_reports/N08.md) · [回放记录](../../prep/N08/C/results/santa-rosa/unsupported/reply_recovery.json)

依据：[T06](codex_reports/T06.md)、[T10](codex_reports/T10.md)、[T17](codex_reports/T17.md)、[T18](codex_reports/T18.md)、[本机真实演示](codex_reports/N02_minimal_mcp_and_real_local.md)、[完整品验收](23_complete_product_delivery.md)、[云端方案](25_cloud_product_delivery.md)、[N04](codex_reports/N04.md)。

**复核导出绑定实际快照。** N09 给同一账本追加复核后，原报告模板和掩膜都可以保持同一 SHA，而复核后面积已经变化。PDF 缓存键要包含回执、复核快照、精度汇总和模板身份。打印前核同版快照，核最终 PDF 中的版本、数字和链接。旧记录的演示副本使用独立派生目录，回放后逐文件核对历史原件。[两案实测](codex_reports/N09.md#阶段-d本机逐区域复核)

## 13. 轨迹、评测、实验公平性与运行包

1. **轨迹不靠去重猜解释。** loop/reduce、嵌套、包装后展开按固定源码与dev诊断解释，保留顺序/重复；嵌套体与后续调用不可区分时报告structural_ambiguity，不全局按工具/参数去重，不靠gold数值替换本次输出。规划解析通过不等于真实回放绑定通过。
2. **R-gold能力不外泄。** 仅独立评测进程构造内部replay capability，桥接只读data_public，独立runs/scratch；公开HTTP/admin即使声明RGOLD/profile也不得获得原始路径/gold或阶段豁免。replay.answer=off保持，离线AnswerGuard诊断不代表运行时执行过A检查。
3. **官方过滤保留完整来源。** 按整样本过滤并保留tasks顺序，复制polygon_iou所引用资源的原相对布局及SHA；不能仅移动JSON。相同文件名/路径字符串捷径可能虚假得1，必须用真实几何正反例核验。官方ParAcc宽松，不能称严格参数正确率；raw/resolved分别保存。
4. **评分只绑定当前来源。** 核source/scope/group/client/registration、题集、转换/评分输入输出哈希与实际Session/replay/submits；attempt按数字排序。不能混旧a1分与新a2轨迹、同路径变字节的R-ref、过期strict或矛盾replay.final；重转换不能洗白内部矛盾。
5. **分母与缺失不能美化。** 缺题、失败、超时、非法类型保留计划分母；空分母为null。API-only超时没有来源就未知，不能把无提交猜成超时。fallback、工具数、缓存、REPLAYED、shadow和旧attempt成本按各自定义统计，不重复计提交事件。
6. **预算与重试属于公平性。** SDK max_retries、HTTP退避、内容尝试、agent轮数、工具预算和deadline分别核实；将extra generation字段塞进body不能配置客户端重试。Q008未决时不能因“继续”启动正式真实R-ref。AgentArts请求已开始发头/体后，沿现有客户端契约禁止自动重发，防重复对话；400/401不重试。
7. **冻结修复另版本。** 阶段2及旧结果不原地覆盖，沿Q006已批准的父登记保留、新版本、失效/需重跑记录；题集/种子等按批准方案继承，不重采样。新契约须匹配实际阶段2所选文件SHA，不能借旧路径、旧登记或只换目录冒充一致。
8. **并发与resume不能开关绕门槛。** 默认串行；并发需当前代码的隔离证据、真实完整预热与登记计划身份。resume只跳真实closed index，残留会话依原状态终结；infra仅既有a1→a2，不为业务拒判申请基础设施重跑，不加a3。
9. **统计结论需要足够证据。** 一次dev不生成三次stable/pass³/F；重复题不当独立样本，Bootstrap按登记事件/种子。未核实零单价不宣称免费/更低成本，缺usage不按字数估token。定性或缺数据条件为PENDING_MANUAL，不自造阈值和签字。
10. **故障注入单列。** 注入应到达所测边界，故障与正常对照按要求禁缓存，恢复本轮文件bytes/mtime/存在性。OOM主实例与stale-envelope companion分开，自修复需实际模型续接与有效评分；检测/shadow不算实际拒绝，评分不全保持null，不混主基准。
11. **运行包是审计副本。** 拒绝活动会话、源树/字节变化、链接/外部VRT引用、输出位于输入树和已存在输出；终态失败/过期/infra记录保留。只清本轮临时包，不删源；归档manifest列源/归档SHA、size、脱敏和排除项，导出副本去能力query并保持数值类型，不能冒充原样replay输入。
12. **拒答归因先区分 null 与字段缺失。** N06逐attempt审计发现，“拒收后数值改null”的假设未发生；实际存在单次输出耗尽、缺少可解析答案后fallback成为空对象、先前数值字段消失。以后同时核submits/replay、原始finish_reason、报告的completion/reasoning token和实际答案提取函数；没有完整Answer或JSON对象不能从reasoning/旧拒收提交拼成正式答案。损失共现分解不作因果收益，纯Guard重现不代替独立规格判断。证据：[N06报告](codex_reports/N06.md)、[离线归因](../../prep/N06/attribution.json)。
13. **工具表验收要重新加载最终文件。** C4草稿在内存中保留旧顺序，规范JSON写盘却把tools键排序，导致最终加载后的公开工具顺序变化。以后从最终字节重新加载，逐名核Schema/描述并单独核顺序、文件SHA及契约内部哈希；内部规范哈希相同不代表文件或枚举顺序相同。N06最终文件恢复N05工具顺序，仅保留批准的三处量纲。证据：[B3独立复核](../../prep/N06/B3_independent_review.json)。
14. **公开常量语法须拒绝范围与近似修饰。** N06独立合成审查发现，局部数字模式会把“4 to 8”的上界、“approx.”或“米左右”误作精确值。窄提取器必须同时核前后文，覆盖范围、上下界、前后置近似及非米制反例，不能只靠dev候选完全一致证明语法正确。修复前先停止本轮全量，保留中断证据；再以最终字节重跑全部适用验收。证据：[边界审查](../../prep/N06/B_extractor/independent_edge_review.json)、[中断记录](../../prep/N06/full_B01/interruption.json)、[N06接续报告](codex_reports/N06.md)。
15. **兜底来源不是一份孤立镜像。** N06已批准取最后持久提交的完整对象，必须由服务端核定实际来源，不把Runner未通过Schema的原JSON或A1已改写回执混作原答。权威来源须同事务进入fallback文件/证据，并由评测交叉核bundle的answer、evidence、verdict；只比元数据哈希会把“答案已改、元数据未改”的矛盾证据接纳为新fingerprint。Runner镜像只作镜像，旧journal无法恢复未知原文件时不能猜字节。证据：[C方案](30_n06_output_fallback_proposal.md)、[服务端定向](../../prep/N06/C_server02/acceptance.json)、[事务定向](../../prep/N06/C_transaction_checks04/acceptance.json)、[评测交叉检查](../../prep/N06/C_implementation/eval_checks02/junit.xml)。

16. **合成故障运行器先核真实题覆盖和指标口径。** N07 预检发现 T17 的单面积/窄类别模板对公开 dev_v2 全部不支持，且正常对照仍是脚本、fallback 未继承 N06。执行真实模型实验前，逐项核真实题、正常对照的续接和最终来源，不把已有 CLI 当作真实实验已就绪；无关自交/面积自除不能代替题意要求。若“无 reject”排除整个历史，预填阶段本就被拒的 G3 会被结构性排除，必须先明确最终提交与历史拒收的口径。实际公开GSD本来就是0.8时不能注入相同值并声称错误；完整题意用正向整句语法核验，关键词命中不能排除平均值、屋面或空间子集。证据：[N07 报告](codex_reports/N07.md)。

17. **原生bridge的公开根从本轮真实副本生成。** T17只验过fake路径，N07原生构造预检才发现owned资源没有公开根marker。必须先完成独立图片/权重复制，再对实际副本生成规范manifest/SHA并沿原verify校验；不能复制描述另一资源集的旧marker或豁免校验。固定点文件用明确的控制路径验证，不放宽用户输入safe_leaf。中断全量后还须核pytest子进程实际退出；父exec返回退出码本身不证明后代已结束。证据：[N07 报告](codex_reports/N07.md)、私有`prep/N07/real_setup_check03/`与`full_default01/interruption.json`。

18. **系统性模型错误不能按业务终态续发。** N07锁前终审发现，非重试鉴权/配置错误虽被runner保存为aborted，控制器仍可能继续下一收费格。必须从本格已验证audit中的适配器顶层安全错误码识别非429 HTTP4xx及明确协议错误；先保留行、费用与原终态，再停止整轮、要求人决定。模型正文、工具参数、嵌套字符串和成功响应中的历史重试码不能触发该分类；普通业务aborted继续，429/5xx沿原infra规则。最后一格出现系统性错误也不能记成执行完成。该修复仅限私有执行控制器，未改变Agent/Guard/重试/预算协议。证据：[23组控制器合成验收](../../prep/N07/C_preparation/controller_acceptance.json)、[N07报告](codex_reports/N07.md)。

19. **重复场景先定独立单位和可达显著性。** N07在锁前按scripted正常官方满分筛出有效配对，再按不同题计算题级exact McNemar理论最小p；题数不足时，执行完整矩阵也不能让重复场景变成独立题。不可达或实测未过均保持门槛失败；实例p仅按已批准身份描述性报告。正常基线已零分的题保留执行并单列，尺度工具修正不能直接归为官方准确率改善。证据：[正式锁计划](../../prep/N07/plan.lock.json)、[独立D复核](../../prep/N07/EvalC/independent_d_acceptance.json)。

依据：[T04](codex_reports/T04.md)、[T05](codex_reports/T05.md)、[T12](codex_reports/T12.md)、[T13](codex_reports/T13.md)、[T14](codex_reports/T14.md)、[T15](codex_reports/T15.md)、[T16](codex_reports/T16.md)、[T17](codex_reports/T17.md)、[T18](codex_reports/T18.md)、[身份修复](codex_reports/N02_identity_repair.md)、[轨迹与扩展](codex_reports/N02_trajectory_and_expansion.md)。

**N15 开源数据实测。**

- GVLM 恩施、五泄标签相对原 HR 图的角点坐标差分别约为 4.66×10⁻⁹ 和 2.52×10⁻⁸ 像元。逐位比较仿射系数会误判未配准。今后先验 CRS、宽高、四角变换到对应栅格的像元位移，保留原始仿射；标签由评测进程按最近邻投影，记录空白足迹和有效分母。[恩施](../../prep/N15/D/Enshi/evaluation_reference.json) · [龙川](../../prep/N15/D/Longchuan/evaluation_reference.json) · [五泄](../../prep/N15/D/Wuxie/evaluation_reference.json)

## 14. 开窗、接续、关窗与交付

1. **准备工作先完成。** 开正式窗口前完成适用离线验证、独立配置/精确工具集、凭据owner、平台绑定和无秘密的记录模板；按用户要求取得开窗授权。已有授权不重复询问；最新延时/取消时限决定优先，不能沿用旧deadline关停，也不能把“时间不限”解释为自动批准未来所有窗口或收费资源。
2. **时限是绝对锚点。** 有时限时记录UTC deadline和纽约时间，准备时间计入当前授权口径；延时先核锚点并更新控制器，确保旧定时器不会误杀新阶段。恢复先核所有权、端口、owner、额度与当前配置，不凭聊天旧状态直接重启公网。
3. **关窗逐项有证据。** 先停隧道、再停网关及本轮子进程/采样器，核本地监听消失和外部health不再成功；独立测试应用恢复每日额度0、当前租户。仅页面报错或进程退出码不等于公网已关闭；不关闭不属于本轮的进程。

   N14b 的独立关窗脚本先引入 N08 路径，使同名 `prepare` 抢先加载并报 `ModuleNotFoundError`。应先导入当窗写证据函数，再加载历史入口解析函数。修复后重跑独立探针，核回环拒绝连接与外部 403，并按启动身份复查首次仍在退出的进程。[独立复核及导入修正](../../prep/N14/D/n14b-window/local-close-verification.json) · [最终探针](../../prep/N14/D/n14b-window/postclose-probe.json)
4. **最后才清理凭据。** 当天还有获批接续时保留无公开服务的owner；最后窗口结束后清agent/admin/signing并退出owner，记录不含秘密的结果。提前清理导致无法续接已在N04发生，不能重演。已关窗证据页刷新/重新下载需要服务时，按下一获批窗口处理，不擅自为补截图重开。
5. **交接让下一次可继续。** 保存分支/HEAD与dirty状态、实际源码/配置哈希、当前阶段、服务归属/控制通道、最新授权/deadline、有效与无效尝试、下一步及真实阻塞；不保存凭据。不要让唯一状态只存在即将重置的浏览器或模型记忆。
6. **报告只声称实际完成。** 将新结果放明确的最新补记，旧失败/修正/中断保留；测试、平台发现、正式业务、云端成品和研究验收各自标注范围。精确上游身份、Linux/GPU/SAR/新影像等未取得证据时保持未验证，不用模型显示名、观察上界或离线成功代替。
7. **窗口可见性须在实际桌面核验。** N06中，沙箱内`Get-Process.MainWindowHandle=0`，在实际交互桌面核同一owner却有有效句柄、正确标题且响应正常。沙箱桌面的元数据不能直接证明用户窗口不可见；受保护输入只能核必要标题/句柄/响应状态，不读取输入框、截图或进程环境。先核实际桌面再决定重启，并在任何重启前核key尚未接收和子服务清理。证据：[N06实际桌面核验](../../prep/N06/D_execution/actual_desktop_window_acceptance.json)、[pre-key清理](../../prep/N06/D_execution/prekey_hidden_window_cleanup.json)。

8. **完成证据先冻结可变控制状态。** N06的D完成receipt绑定实时owner状态文件，接续E后该路径字节自然改变。以后写完成凭据时，先把当时状态的原字节保存为不可变阶段快照，再绑定快照SHA；实时控制文件继续独立更新。历史原件不覆盖，恢复必须有真实完整来源并与已冻结SHA精确匹配，不能拼造缺失状态。D已按真实工具输出恢复并验证完全相同的原字节，E在完成检查中原生保存快照。证据：[D显式恢复映射](../../prep/N06/D_eval/owner_state_source_resolution.json)、[独立来源复核](../../prep/N06/D_eval/final_acceptance.owner_snapshot_resolution.json)、[E完成门槛合成验收](../../prep/N06/E_execution/completion_synthetic_acceptance.json)。


9. **开窗期间笔记本全程接电、保持开盖。** N13 录制 Santa Rosa 时，主机因合盖待机 403.297 秒，恢复后 0.766 秒即记录 E-11，当次分割尚未执行。从预热、控制台调试到正式网页验收、录制和关窗都须保持工作站清醒。若出现中断，按 §7.10 将系统电源事件与同次请求、账本时间对齐，再判定失败环节。[电源事件和分割账本](../../prep/N14/A/e11_forensics.json) · [工作站与开窗条件](platform_eval/n14_protocol.md#开窗与观测)

依据：[N03](codex_reports/N03.md)、[N04](codex_reports/N04.md)、[发布排查手册](26_publish_bisect.md)、[云端交接](codex_reports/N02_cloud_product_handoff.md)。

N14c 的发送前检查一度将可用内存低于 1 GB 直接标为不可发送。本窗冻结条件要求记录真实字节数并在低于门槛时先提醒用户关闭无关程序。以后遇到同一约定，逐题关联提醒与发送前复测的两个读数；发送时间、实际发现及 401、预算和截止时刻继续独立核验。遇到一项检查过期，只重做该项预检。[冻结的当窗条件](platform_eval/n14c_protocol.md#当窗条件) · [低内存采样及提醒](../../prep/N14/D/n14c-window/ram-user-notice-R02a846bf69c.json) · [该题实际发送及复测](../../prep/N14/D/n14c-window/R02a-action.json)

**本地自动关停与云端回退分别交接。** N14c 五次正式和三次辅助请求均已结束，随后操作中断。本机在期限内停隧道、停网关并清除凭据，网页归零、换链和正式实例读回却延至期限后。今后在最后一道辅助题完成后立即依验收结果固定或回退应用，核网页版本、每日额度、租户范围及换发地址，并核正式实例。在中断后按自动关停回执独立确认覆盖范围，再补云端未完成项。云端控制台收尾期间保持已关闭的网关和隧道停用。[本机关停](../../prep/N14/D/n14c-window/shutdown.json) · [云端回退及最终时间](../../prep/N14/D/n14c-window/cloud-rollback-and-channel.json)

**N15 开源数据实测。**

- N14 释放 GPU 后，Windows 上向已关闭的 8080 端口建立连接仍可能在 0.7 秒内超时。今后将 socket 超时记为未知，随后同时读取操作系统 TCP 监听表和 CIM 中匹配的网关、perception 进程，只在两项均为空时启动推理；每次上 GPU 再查。在本轮六格队列中保留检查时间与方式。[排他检查与队列](../../prep/N15/D/queue_status.json)
