# 灾后建筑损毁核查智能体：最终整合工程文档

> **版本**：final-v1（2026-11-21）
> **取代**：`handoff_dora_step1.md`、`framework_dora_agentarts.md`、`dora_round3_final_arbitration.md`；并吸收《独立红队审查报告》（第一轮，34 页）与 `dora_round2_arbitration.md`（第二轮，仅收到摘要）中经核实仍成立的结论。
> **优先级**：本文与旧文冲突时以本文为准；本文与实测数据冲突时以实测为准，并回写本文。
> **实现细节**：以 `docs/01`–`07` 为准（01 §12 列出了相对本文的增补与细化）；本文的红线、定位与实验设计不变。
> **适用赛事**：第十一届华为 ICT 大赛创新赛 赛题 2（基于华为云 AgentArts 的 Agent 设计与应用）。
> **基准**：[DORA](https://github.com/Junjue-Wang/DORA) commit `0463254facde24302fa4fef360975f6d1f195eee`（v1.1）+ [HF 数据集 `Kingdrone-Junjue/DORA`](https://huggingface.co/datasets/Kingdrone-Junjue/DORA) v1.1。

---

## 0. 读前须知

### 0.1 证据等级
| 标记 | 含义 |
| :--- | :--- |
| 【源码】 | 已在固定 commit 的克隆中逐行核对，附文件与行号（基址：`https://github.com/Junjue-Wang/DORA/blob/0463254facde24302fa4fef360975f6d1f195eee/`） |
| 【官方页】 | 本次直接读取：DORA README、HF 数据集卡（摘要）、PyTorch issue #172351 |
| 【引用】 | 前几轮审查给出的平台文档结论，本次未能重新打开核实，须在租户/控制台实测确认 |
| 【推断】 | 基于事实的工程推理，未实测 |
| 【待实测】 | 必须由团队在真实环境中取得数据 |

### 0.2 本次核查做了什么、没做什么
**已做**
- 克隆 DORA 仓库，HEAD = `0463254…`；`git show --stat` 确认该 commit 只改 README（+6 行），代码与父提交 `ad7d442` 相同。
- 逐行阅读：`scripts/{evaluate,run_benchmark}.py`、`dora/{evaluation,benchmark,paths}.py`、`dora/agent/{runner,mcp_tools,prompts}.py`、`dora/tools/{perception,calculate,analysis,_common}.py`、`dora/tools/segmentation/{__init__,inference,dpt}.py`，以及仓库内置的 DINOv3、SegFormer 许可文本。
- 复算第三轮 §4.2 容差压力表的全部数值（全部正确）。

**未做（如实说明）**
- `metric_parameter_accuracy` 原函数未在本环境执行（执行下载代码被权限拦截）。结论来自源码逐行阅读，与第二轮"实跑全部得 1.0"的结果一致；Day 1 由团队本地实跑留档（附录 C）。
- 华为云 AgentArts、ECS 文档页未重新打开；arXiv 上 DORA v2 论文与 *Trust Before Autonomy* 三次限流未读到。依赖这些来源的数字一律标【引用】。
- HF 门控仓库内的 `tasks/*.json` 正文与 `LICENSE.md`、真实 GPU、AgentArts 租户、赛题 2 正式评审细则：均【待实测/待取证】。

---

## 1. 项目定位与范围

### 1.1 定位（对外唯一表述）
**面向历史灾害影像的可复核建筑损毁核查辅助智能体**（L2 辅助角色：人机协同核查，结论须人工复核）。用户为应急测绘人员与灾害研究人员；用途限于公益防灾研究与竞赛展示，非商业。

### 1.2 禁用表述
1. "实时救灾 / 实战救援调度 / 星地协同"，"无需人工审核的自动决策"。
2. "精确建筑栋数"。计数来自语义掩膜的连通多边形（`ras.vectorize.count`）或连通域（`vec.connected_components`），相邻粘连建筑会被合并【源码】。对外字段统一为 `damaged_component_count`（损毁连通区域数）与 `estimated_damaged_area_m2`（按像元估算面积）。提交 DORA 评测时答案 JSON 仍用题目给定字段名（如 `destroyed_building_count`），只有展示层与报告改用上述口径。
3. "首创 Agent 运行时护栏"（已有 AgentSpec 等工作）；"规划/并行编排创新"（已有 LLMCompiler 等；DORA 作者报告替代脚手架最多只带来 +3.24%【官方页】）。
4. "官方 ParAcc 提升即参数正确率提升"（见 §8.2）。
5. 把 v1.1 成绩与论文 v1.0 榜单直接比较（README 明示两者不可比【官方页】）。

### 1.3 首版范围
- **题目**：DORA v1.1 中金标准轨迹含 `seg.building_damage` 或 `seg.building_damage_opt_sar` 的全部题（不限 T1–T5 维度），按事先登记的规则选取（§9.2）。前 48 小时只跑纯光学（`seg.building_damage`）。
- **SAR 与设施叠加**：是否进入实验由选题规则与数据盘点结果决定，不人为增删。
- **工具白名单**：原初版总计 ≤15 个，初始 DORA 候选为 `seg.building_damage`、`seg.building_damage_opt_sar`、`ras.area`、`ras.vectorize`、`vec.connected_components`、`vec.intersect`、`vec.buffer`、`calc.div`，要求完整题工具覆盖 ≥95%。2026-11-23 用户已决定保留全部 239 道候选题和 95% 目标、规划扩大工具面；实测最小方案为 49 个 DORA 工具覆盖 228/239，全部需求为 62 个。新版实施顺序与契约/公平性前置见 [15](15_tool_expansion_plan.md)。当前生产仍保留 8 工具和旧数量门槛，待扩展版本逐项验收；不靠剔除题目达标。
- **原初版未接入**：其余工具及 `model.summarize`（原工具内部默认调用 Gemini 3 Flash【官方页】）。上述工具范围已由 15 的扩展规划接续；报告模型的共同身份、预算和真实调用验收尚未完成。自建任务队列、异步轮询、本地 Worker 拉取、多 Agent 与反思脚手架、概率置信度校准、实时卫星接入仍不在本项目范围。
- **最小 Demo 必做，不依赖实验门槛**：AgentArts 网页对话 + 损毁掩膜叠加图 + 证据包展示。门槛通过后再做美化。

---

## 2. 硬性红线（全员与下游 AI 必须遵守）

| 编号 | 红线 |
| :--- | :--- |
| R-1 版本 | 代码 commit `0463254facde…`（v1.1）、HF 数据 v1.1、同仓 evaluator 三者对齐；禁止与 v1.0 榜单对比。 |
| R-2 不改原版推理 | 先跑原版。8 GB 显存不足时，唯一允许的第一步改动是滑窗 batch 从 2 降到 1。该值是 `predict_probs` / `predict_labels_out_of_core` 的函数默认参数（`inference.py` L55、L71），没有环境变量或命令行开关【源码】，所以必须以补丁提交、保留 diff，并重测输出差异。混合精度、改窗口、降分辨率须登记为"环境偏离"并重测精度，不得冒充原版复现。 |
| R-3 2 小时显存止损 | 本地依次试原版与 batch=1 补丁，2 小时内仍 OOM 或单次推理 >240 s，立即只用云端 GPU。注意：OOM 不会让进程崩溃，而是被包成 `status:"stub"`，须解析 `error` 文本是否含 "out of memory"（`perception.py` L267–269）【源码】。CUDA 不可用时整个服务退到 CPU（L31），但 OOM 时不会自动回退。 |
| R-4 GPU 串行 | 所有感知调用经同一把进程级锁串行执行（等价于 DORA `--workers 1`，其默认值本就是 1，`run_benchmark.py` L37）【源码】。只有感知缓存命中、不触 GPU 时，不同题的 Agent 会话才可并行，且须先通过 §6 的隔离测试。 |
| R-5 假成功零容忍 | "工具返回了 JSON"不等于成功，判定条件见 §7.3 Post-Guard。 |
| R-6 防泄漏 | Agent、工具服务、Python 沙箱都不得能读到 `tasks/`（含答案与金标准轨迹）。DORA 原生会把 `DORA_DATA` 传给全部工具服务器（`mcp_tools.py` L27–29）【源码】，网关侧必须改用只含 `images/` 与 `checkpoints/` 的独立数据根。 |
| R-7 不剔除失败 | 超时、报错、拒答、stub 全部计入分母；感知缓存所有组共用；实时推理与缓存条件的结果分开报告。 |
| R-8 规则来源 | 所有规则只能依据工具源码/文档与开发集编写，不得参考测试集题目或其金标准轨迹；测试清单冻结后禁止增删题。 |
| R-9 公平 | 主 LLM 走 API，显存只给感知模型；所有组同一主 LLM 与版本、同温度、同步数上限、同重试次数、同感知缓存。 |
| R-10 许可 | 见 §13：非商业；不重新分发原始影像与权重。 |

---

## 3. 已核实的 DORA 事实（设计依据）

| # | 事实 | 对设计的影响 | 依据 |
| :-: | :--- | :--- | :--- |
| F1 | 515 题、45 个事件、108 个工具、6 个 stdio MCP 服务（analysis、calculate、perception、vis、model、poi）。T1 132 题平均 3.35 步；T2 108/5.58；T3 100/5.62；T4 61/9.58；T5 114/11.96。 | 首版只接白名单工具 | 【官方页】README |
| F2 | 建筑损毁工具只有两个：`seg.building_damage`（灾前光学 + 灾后光学）与 `seg.building_damage_opt_sar`（灾前光学 + 灾后 SAR）。模态只写在 docstring 里，没有机读字段。`seg.building_damage_opt` 不存在。 | 契约表须人工编写并注明 docstring 出处 | 【源码】`perception.py` L238–303 |
| F3 | 输出类别为 `{1: intact, 2: partially damaged, 3: totally destroyed}`，背景为 0（模型 `num_classes=4`）。 | 类别合法集 = {1,2,3} | 【源码】`perception.py` L262–265；`segmentation/__init__.py` L16–17 |
| F4 | `seg.building_damage` 仅在灾前影像带 CRS 时写 GeoTIFF（继承灾前影像的 CRS 与 transform），否则写 PNG；`seg.building_damage_opt_sar` 一律写无地理参考的 PNG。 | 不能要求掩膜自带 CRS，网格信息要从源影像记录 | 【源码】`perception.py` L98–116、L259–260、L293–294 |
| F5 | 双时相推理把灾前、灾后 RGB 在通道维拼接，因此两幅影像像素尺寸必须相同，否则抛异常并返回 stub。 | 尺寸一致是必查项（P2） | 【源码】`perception.py` L164–170 |
| F6 | 模型为 DINOv3 ViT-L/16 + DPT，FP32；窗口 518 px、步长 518（无重叠）；batch 默认 2；内存中同一时刻只缓存 1 个模型，换模型就重新加载。 | 光学与 SAR 题交替运行会反复加载权重，计时须区分 | 【源码】`dpt.py` L15–24；`perception.py` L34、L67–80；`inference.py` L55 |
| F7 | 两个建筑工具的 docstring 都写 "Spatial resolution: 0.8m"，而任务 `input_data` 给出各影像真实的 `pixel_size_m`（README 示例为 0.3）。 | LLM 照抄 docstring 会把 GSD 填成 0.8，这是参数绑定要防的典型错误 | 【源码】`perception.py` L242、L276；【官方页】README 示例 |
| F8 | `ras.area` 面积 = 像素数 × `pixel_size_m²`；不读 CRS，不校验正负；`classes` 为空或缺省时统计全部非零像素。 | 面积风险在 GSD 数值，不在 CRS | 【源码】`calculate.py` L71–111 |
| F9 | `ras.vectorize` 返回多边形数 `count`；`vec.connected_components` 统计矢量要素数，读取失败时回退为栅格 4 连通计数，并附 `vector_error`。 | 计数 = 连通区域数；栅格回退不是失败 | 【源码】`analysis.py` L1578–1662、L1900–1950 |
| F10 | 假成功有三类。(a) 感知/计算工具捕获异常后返回 `status:"stub"` + `error`。(b) `_tool_guard` 包装的分析工具遇 `FileNotFoundError` 返回 "No input data available; returning empty result."，计数为 0，且不带 stub 标志；`ras.vectorize`、`vec.connected_components` 在路径不存在时也返回 0 并附 note。(c) 输出文件名 = 前缀 + 输入路径的 MD5 前 6 位，同一题重跑写到同一路径，旧文件可能冒充新结果。另外 `calc.div` 分母为 0 时返回 0.0。 | Post-Guard 须覆盖三类 | 【源码】`perception.py` L118–133；`analysis.py` L152–190、L1598–1606、L1913–1920；`calculate.py` L356–379 |
| F11 | 每个工具服务以 `--temp_dir` 启动；runner 运行一题时写 `<temp_dir>/.session`=题号，产物落在 `<temp_dir>/<question_id>/`。这个机制假设单进程串行。 | 常驻多并发 HTTP 服务会串题，须串行切换 `.session` | 【源码】`_common.py`；`runner.py` L214–238 |
| F12 | `vec.intersect`：一侧有 CRS、一侧没有时只记告警；两侧 CRS 不同则重投影；代码注释承认像素坐标数据可能被误读为 EPSG:4326。 | 叠加前要检查坐标框架（P7） | 【源码】`analysis.py` L2017–2075 |
| F13 | Runner 单题墙钟上限 900 s，`recursion_limit=50`；超时时已执行的轨迹不保存（`trajectory` 为空）。两项都可在模型配置的 `agent` 段覆盖。 | 网关要逐步记账；R-ref 可设为与本项目相同的截止时间 | 【源码】`runner.py` L32–34、L218–233；`run_benchmark.py` L75 |
| F14 | `run_benchmark.py` 原生支持 `--question-ids`、`--limit`、`--tasks`。`--dry-run` 会按过滤后的题检查输入文件，但要求 13 个权重全部存在、且恰好加载 108 个工具，所以只下载建筑权重时必然失败。 | 单题运行不必另写运行器；dry-run 不能代替推理验收 | 【源码】`run_benchmark.py` L33–65 |
| F15 | 原生 `question_id = <sample_id>_task<i>` 仅在来源维度内唯一；原版还提供 `task_scoped_question_id`。Agent 看到的上下文 = 样本元数据（不含 tasks，含 `input_data` 与 `classes`）+ 题目 + 答案字段说明；提示词要求无法计算的字段填 null。 | N02 用户已批准内部 task_id 加稳定任务代码前缀；官方导出恢复原 ID，其他 DORA 字段保持 | 【源码】`benchmark.py` L56–94；`prompts.py` L21–31、L81–103 |
| F16 | 金标准轨迹回放的 v1.1 平均分为 80.80（T1 76.35）。它是"规划与参数 oracle"，不是完美答案 oracle，也不是 Agent 不可超越的严格上限。v1.1 榜单目前只有 Claude-Opus-5.5（61.42）与 Claude-Sonnet-4.6（58.56）两个模型。 | R-gold 只作参考线 | 【官方页】README |
| F17 | README 写感知工具需要 ≥12 GB 显存的 CUDA GPU（可退到 CPU，很慢）；Python 3.11，Linux、Windows、macOS 均支持；`torch==2.11.0` + cu128；GDAL/PROJ/GEOS 随 wheel 提供，Windows 原生环境可用。 | 本地 Windows 环境可保留 | 【官方页】README |
| F18 | PyTorch 2.11 的 cu128 构建最低支持 Turing（sm_75），移除 Volta（V100，sm_70）；cu126 仍含 Volta。RTX 4060 Laptop（sm_89）与 T4（sm_75）都在支持范围内。 | 禁用 V100 | 【官方页】PyTorch #172351 |
| F19 | DORA 作者结论：Agent 同时卡在工具选择与参数落地；给出金标准工具顺序只提升 1.08–4.40%；替代脚手架最多 +3.24%；长链上 Agent 与金标准的差距从 7% 扩大到 56%。论文中更细的数字（管线组合 56.3%、错绑上游掩膜 38.5%、损毁语义 20.3%、模态错配 14.8%，以及分模态准确率、ReWOO/Plan-then-Execute 消融）均为【引用】，且属 v1.0 口径，只能作动机，不能与本项目 v1.1 结果对比。 | 创新聚焦参数落地与接线 | 【官方页】README；其余【引用】 |

---

## 4. 平台与算力约束

### 4.1 AgentArts（全部为【引用】，Day 2 在租户内实测确认）

| 项 | 引用结论 | 本项目处理 |
| :--- | :--- | :--- |
| 单智能体配额 | 工具 ≤20 个、MCP 服务 ≤5 个（第二、三轮；第一轮只提到 MCP ≤5） | 1 个 MCP 服务、≤15 个工具 |
| MCP 协议 | 支持 SSE 与 Streamable HTTP，推荐后者 | Streamable HTTP |
| 网络与证书 | 远程 MCP 须公网可达；拒绝私网 IP 与自签证书 | 公网 EIP + 域名 + 受信 CA 证书 |
| MCP 工作流节点 | 超时 0.1–900 s；重试 0–3 次；异常可中断、返回设定内容或走异常分支 | 节点超时 900 s，重试 0–1 次（由幂等键保证安全） |
| 工作流总时限 | 15 分钟；插件节点 50 s（第三轮） | 单题绝对截止 720 s |
| 流式输出节点 | 不支持重试、超时与异常分支（第三轮） | 工具调用与判定节点一律非流式 |
| 代码节点 | **说法有分歧**：第一轮称 Python 3.9、库受限、禁止文件与网络访问；第三轮称"沙箱执行方式已停服，建议改用 FunctionGraph"（错误码 02201072）；第二轮称第一轮混淆了代码节点与 CodeInterpreter | 任何校验与复算都不依赖代码节点。若想在平台内展示复核，Day 2 在租户里试一次用 FunctionGraph 或代码节点对网关回执 JSON 做算术复核；可行就加，不可行不影响主链 |
| 循环节点 | 第一轮称循环体不能放 Agent 节点、没有延时节点；第三轮称最多 1000 次 | 首版不用工作流轮询 |
| 异步执行 | 需要 IAM 委托（第三轮） | 首版不用 |
| Trace 与评估 | 支持 Trace 采集与自定义评测器，但不能原生计算 DORA 地理空间分数 | 评测以网关审计日志为主数据源，Trace 作对照；开发集导入评估模块做回归展示 |
| Agent 节点内调用 MCP 的超时 | 第一轮未核实 | Day 2 实测 |

### 4.2 GPU 与部署主机

2026-11-24 用户最新部署决定要求云端独立运行的完整成品，并明确排除 AutoDL。产品实施按 [25 云端方案](25_cloud_product_delivery.md)核实已有资源与原生推理可行性。下列 T4 规格及缓存回退保留为原研究环境和历史候选，当前成品验收须实际证明云端新影像推理、持久化和正式入口独立可用。
- **本地 RTX 4060 Laptop（8 GB / 16 GB RAM / Windows）**：用于开发、单元测试和非感知工具调试；按 R-3 做 2 小时原版感知试跑，通过则可用于预计算感知缓存和做演示备份。第三轮"8 GB 只能做 mock"是未实测的推断，予以撤回。原不引入本机公网中继的部署范围已由2026-11-23用户后续授权更新：可按[20](20_n02_status_and_continuation.md)先做单服务HTTPS接入验证，保留鉴权、回环回源与关停措施；这不变更正式实验地点、GPU五次门槛或环境一致性要求。
- **云端**：首选华为云 Pi2（T4 16 GB，sm_75，面向推理）。【引用】第三轮称 Pi2 默认 Tesla 驱动、G6 默认 GRID 驱动需另购许可，所以除非控制台确认驱动类型，否则不用 G6。禁用 V100（P2s）【官方页】。开机验收三项：`nvidia-smi` 的驱动类型；`torch.cuda.get_arch_list()` 含 `sm_75`；5 次感知试跑。规格以控制台为准（第三轮给出 `pi2.2xlarge.4`：8 vCPU / 32 GB / 1×T4，【引用】）。
- **公网 HTTPS**：需要域名和受信 CA 证书。【推断】在中国大陆区域用域名对外提供 80/443 访问，通常需要 ICP 备案，耗时可能超出本周期，因此优先选非大陆区域（如中国-香港）或已备案的域名，并在 Day 2 确认 AgentArts 能访问到。
- **库存/配额不足时依次回退**：同规格的其他可用区 → 24 GB 以上显存实例 → 本地 8 GB 预计算感知缓存，云端无 GPU 网关只读缓存（须标注"缓存条件"，不得冒充实时推理）。

---

## 5. 系统架构

### 5.1 原则
1. 编排与观测在 AgentArts；确定性校验与计算在自托管网关。确定性规则只在网关实现一份，AgentArts 工作流读取网关返回的判定字段来决定分支（这样平台承担可见的编排职责，规则也不会出现两份实现）。
2. 部署工程（HTTPS、鉴权、目录隔离、幂等）不算创新。
3. 复用 DORA 原生工具服务与 `.session` 机制，不改 DORA 代码（R-2）。

### 5.2 拓扑
```text
[AgentArts 网页发布 / 对话]
        │
[AgentArts 工作流 / 单智能体]  意图解析 → 选步 → 调 MCP → 读网关判定 → 分支（继续 / 补算≤2 / 子问拒判）→ 汇总
        │  Streamable HTTP over HTTPS；Bearer Token；非流式节点；节点超时 900 s
[Caddy 或 Nginx：公网 EIP + 域名 + CA 证书；读超时 300 s]
        │
[DORA-Guarded MCP 网关（Starlette + mcp SDK，单进程；见 01 §12 第 1 条）]
   ├ 鉴权与作用域（run_id / task_id / attempt_id）
   ├ Pre-Guard：Schema、模态、时相角色、句柄接线、类别、GSD、坐标框架
   ├ 证据账本 Ledger（任务级产物注册表）
   ├ 调度：全局 GPU 锁（串行）+ 幂等键 + 感知缓存
   ├ Post-Guard：结果信封、产物新鲜度/尺寸/值域、原子提交、签发回执
   └ Answer-Guard：答案字段 ↔ 回执绑定、必要步骤链
        │  stdio（DORA 原生 MCP 服务，固定 --temp_dir；每次调用前在锁内写 .session = run__task__attempt）
[DORA 工具服务：perception（GPU）、analysis、calculate]   数据根只含 images/ 与 checkpoints/
        │
[产物存储 /runs/{run_id}/{task_id}/{attempt_id}/{tmp, artifacts, receipts}] + 审计日志 JSONL
        │（离线）
[隔离评测端：gold tasks/ 只放这里；官方 evaluate.py + 严格评测器]
```

### 5.3 端到端数据流
1. **登记**：AgentArts 收到问题（或 `task_id`）后，网关的 `meta.inspect_scene` 读取公开清单中的 `input_data`，再读影像头（尺寸、CRS、transform、波段数），登记 `@pre_image`、`@post_image` 与矢量图层句柄，签发 `scene_receipt`。
2. **感知**：Agent 调分割工具时只能传句柄。Pre-Guard 校验模态与尺寸；命中缓存键则复用并标 `cache_hit`，否则加锁推理；Post-Guard 校验通过后提交 `@mask_k` 与 `mask_receipt`。
3. **统计/叠加**：`mask_path` 必须是本 attempt 的掩膜句柄；`classes` 由 LLM 按语义选择，网关校验是否合法；`pixel_size_m` 由网关按来源绑定（§7.2 P6），LLM 给的原值留档；提交 `stat_receipt`。
4. **出口**：Agent 起草答案后调用 `ledger.verify_answer`，网关逐字段核对数值来自哪张回执、是否一致、必要步骤是否齐全。通过则返回"核查结论 + 证据包"；不通过则返回缺失项，由工作流决定补算（全题累计 ≤2 次）或对该子问输出结构化拒判。
5. **评测**：全部调用写入审计日志，离线转换为 DORA `benchmark.jsonl` 评分。

### 5.4 首版为什么不要队列
DORA runner 自身的单题上限就是 900 s，引用的 MCP 节点上限也是 900 s；同机部署后，"本机没有公网入口"的问题也不存在了。只有满足下列任一条件才引入队列：实测单次工具调用 >600 s；或云端 GPU 不可用、必须用本地卡对外服务。

---

## 6. 数据契约

所有结构用 pydantic v2 定义并导出 JSON Schema（Draft 2020-12），带 `schema_version`。下面是字段规范，不是 Schema 本身。

### 6.1 ID 与作用域
- `run_id`：一次实验运行（如 `exp1126-G2-rep1`）。新 `task_id` = `tN__<DORA原生question_id>`，详见 02 §2 与 N02 用户批准的跨维度身份修复；原生 ID 仍为 `<sample_id>_task<i>`，官方导出恢复它并保留维度。`attempt_id`：同一题的第几次尝试（a1、a2…）。`step_idx`：attempt 内的工具调用序号。`event_id`：由 `sample_id` 推导（规则待数据核实，§9.2）。
- 产物句柄写作 `@<name>`，只在 `(run_id, task_id, attempt_id)` 内有效，全局键为 `{run_id}/{task_id}/{attempt_id}/@<name>`；跨作用域引用一律拒绝。
- **所有组（G0–G3）使用同一句柄接口**：输入与产物都以句柄出现在上下文里。G1 的网关只做句柄解析与作用域限制，不做类型、来源与数值校验。
- 隔离测试（R-4 前置条件）：两题交替、同一题重复、调用中途取消，三种情况下都不得出现串题或旧文件被提交。

### 6.2 TaskContext（直接复用 DORA 字段，项目字段放进 `ext`）
```json
{
  "schema_version": "1.0",
  "scope": {"run_id": "exp1126-G2-rep1", "task_id": "la_palma_volcano_00000516_task0", "attempt_id": "a1"},
  "sample_id": "la_palma_volcano_00000516",
  "event_id": "la_palma_volcano",
  "dora": {"code_commit": "0463254facde24302fa4fef360975f6d1f195eee", "data_version": "v1.1", "data_manifest_sha256": "<manifest.json 的 sha256>"},
  "question": "How many buildings have been totally destroyed by the volcanic activity in this area?",
  "answer_fields": ["destroyed_building_count", "destroyed_building_total_area_m2"],
  "input_data": {
    "pre_image":  {"handle": "@pre_image",  "modality": "optical", "pixel_size_m": 0.3, "spatial_coordinate_system": "EPSG:32628", "band_info": ["R", "G", "B"]},
    "post_image": {"handle": "@post_image", "modality": "sar",     "pixel_size_m": 0.3, "spatial_coordinate_system": "EPSG:32628", "band_info": ["SAR"]}
  },
  "classes": {"_": "样本元数据中的类别表，原样保留"},
  "ext": {"group": "G2", "llm": {"provider": "...", "model": "...", "version": "...", "temperature": 0}}
}
```
真实文件路径只存在网关内部，不进入 Prompt。DORA 示例的 `input_data` 没有时间戳字段【官方页】，不得假设一定存在。

### 6.3 Ledger 产物记录
```json
{
  "key": "exp1126-G2-rep1/la_palma_volcano_00000516_task0/a1/@mask1",
  "kind": "raster_mask",
  "producer": {"tool": "seg.building_damage_opt_sar", "step_idx": 0, "call_id": "c-0001"},
  "inputs": [{"handle": "@pre_image", "sha256": "..."}, {"handle": "@post_image", "sha256": "..."}],
  "path": "/runs/.../a1/artifacts/seg_building_damage_optsar_mask_3f9a1c.png",
  "sha256": "...", "format": "PNG", "shape": [1024, 1024], "dtype": "uint8", "value_set": [0, 1, 2, 3],
  "grid": {"source_handle": "@pre_image", "crs": "EPSG:32628", "transform": null, "file_georeferenced": false},
  "gsd_m": 0.3, "gsd_source": "input_data.pre_image.pixel_size_m",
  "class_schema": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"},
  "valid_empty": false, "warnings": [], "created_at": "2026-11-26T10:00:00Z"
}
```

### 6.4 ToolCallRecord（取代原 JobSubmission / JobResult）
```json
{
  "schema_version": "1.0", "call_id": "c-0002",
  "scope": {"run_id": "...", "task_id": "...", "attempt_id": "a1"}, "step_idx": 1,
  "tool": "ras.area",
  "llm_raw_args": {"mask_path": "@mask1", "classes": [3], "pixel_size_m": 0.8},
  "resolved_args": {"mask_path": "<@mask1 的真实路径>", "classes": [3], "pixel_size_m": 0.3},
  "bindings": [{"arg": "pixel_size_m", "llm_value": 0.8, "bound_value": 0.3, "source": "input_data.pre_image.pixel_size_m"}],
  "status": "SUCCEEDED | FAILED | REJECTED_BY_GUARD",
  "error": {"code": "E-03", "message": "...", "retryable": true, "source": "tool | data | model | platform"},
  "guard_events": [{"guard": "pre", "check": "P6", "action": "rewrite", "source": "model"}],
  "raw_output": {}, "outputs": ["@stat1"],
  "metrics": {"started_at": "...", "runtime_s": 0.0, "cold_start": false, "peak_vram_gb": 0.0, "peak_ram_gb": 0.0, "cache_hit": false, "gpu_lock_wait_s": 0.0},
  "cache_key": "...", "idempotency_key": "..."
}
```

### 6.5 两种键
- `cache_key` = sha256(工具名, DORA commit, 工具 schema 版本, 权重文件 sha256, 推理补丁 ID, 各输入文件 sha256, 规范化参数)。权重或代码一变，缓存即失效。
- `idempotency_key` = sha256(session, 工具名, 规范化后的 resolved_args)（不含 step_idx，见 01 §12 第 7 条）。命中就直接返回已提交的回执：不重复计算、不覆盖文件，也不拒绝请求。

### 6.6 ReplayRecord（每题一份 `replay_record.json`）
- **内容**：TaskContext；按顺序的 ToolCallRecord；全部 guard_events；最终答案及"字段 → 回执"绑定；资源与费用汇总；环境快照（锁文件或 `pip freeze` 哈希、驱动与 CUDA 版本、GPU 型号、权重哈希、DORA commit、网关 git commit、AgentArts 工作流导出版本、主 LLM 型号/版本/温度、提示词哈希）。
- **重放分三级**：L1 日志回放（不重新计算，只重现展示与评分）；L2 同环境工具链重跑（按记录的 `resolved_args` 重新执行，掩膜 SHA256 应一致，不一致则报告像素差异率）；L3 跨环境数值复核（统计量相对误差 ≤1% 即视为复现）。LLM 输出不要求逐字复现。

---

## 7. 核心机制：类型化证据账本与三道检查

### 7.1 设计纪律
- 所有规则来自工具源码/文档与开发集，不针对具体测试题。
- 能唯一确定的参数（路径、GSD、产物接线）由网关确定性填写，并记录 LLM 原值；不能唯一确定的（例如"受损"是否包括 2 类）留给 LLM 决定，网关只校验合法性。
- 每条 guard_event 必须带 `source`：tool（工具执行错误）、data（输入缺失、图层不存在）、model（LLM 参数与账本可推出的值不一致）、platform。

### 7.2 Pre-Guard（执行前；取代原 PreconditionGuard 的 5 项）
| 检查 | 规则 | 违规处理 | 生效组 |
| :--- | :--- | :--- | :--- |
| P1 工具与 Schema | 工具名在白名单内；必填参数齐全；类型合法 | 拒绝，返回白名单（E-01） | 全部 |
| P2 模态与尺寸 | `seg.building_damage` 需灾前 optical + 灾后 optical；`seg.building_damage_opt_sar` 需灾前 optical + 灾后 sar。模态取自 `input_data.*.modality`；两幅影像像素尺寸必须相同（F5） | 拒绝，返回适配工具；无适配工具则字段级拒判（E-13） | G2、G3 |
| P3 时相角色 | `pre_image_path` 只能绑定 `@pre_image`，`post_image_path` 只能绑定 `@post_image`；有时间戳才检查先后，没有则日志记"未检查" | 拒绝 | G2、G3 |
| P4 上游接线 | 栅格/矢量参数必须是本作用域内已提交的产物句柄，且产物类型与生产者匹配（如 `ras.area.mask_path` 只能来自 `seg.*` 掩膜） | 拒绝，列出本作用域合法句柄（E-05） | G2、G3（作用域限制全部组都有） |
| P5 类别 | `classes` 非空；元素属于上游回执 `class_schema` 的键；去重 | 拒绝，返回真实 `class_schema`（E-02） | G2、G3 |
| P6 GSD 绑定 | `pixel_size_m` 由网关绑定，优先级：① 掩膜源影像在 `input_data` 中的 `pixel_size_m`（金标准轨迹用的就是这个值）；② 缺失时，若源影像是米制投影 GeoTIFF，取 transform 的像元尺寸；③ 都没有，则阻断面积/距离计算，该字段结构化拒判。① 与 ② 都有且相差 >1% 时以 ① 为准并记告警（不阻断）。LLM 给的值（常见错误是照抄 docstring 的 0.8 m）留档，用于计算 Strict-GSD-Acc | 改写并留档（E-03）；无来源则阻断（E-04） | G2、G3 |
| P7 坐标框架 | 矢量叠加前确认两图层在同一框架：由 GeoTIFF 掩膜矢量化的结果在世界坐标，由 PNG 掩膜矢量化的结果在像素坐标。像素框架与世界框架混用一律阻断；两侧都有 CRS 但不同时，允许工具重投影并记录 | 阻断（E-04） | G2、G3 |
| P8 数值前提（增补） | `calc.div` 分母不得为 0；缓冲距离必须 >0 | 拒绝（E-15） | G2、G3 |

原第 4 项"禁止对 EPSG:4326 按像素平方算面积"删除：`ras.area` 不读 CRS（F8），风险只在 GSD 数值，由 P6 覆盖。原第 2 项"bbox 有效交集"改为 P2 的尺寸一致 + P3 的角色绑定：DORA 输入可能是无 CRS 的 PNG，且 SAR 输出一律无地理参考（F4），硬性要求 bbox 会误拦合法题。

### 7.3 Post-Guard（执行后、提交前）
| 检查 | 规则 |
| :--- | :--- |
| Q1 结果信封 | 没有 `status:"stub"`、没有 `error`、没有 "No input data / No raster data / No input vector" 一类 note，必需字段齐全。否则判失败，不签回执（E-06、E-14）。 |
| Q2 产物文件 | 路径在本 attempt 的会话目录内；文件存在、非空、mtime ≥ 本次调用开始时间、可读；栅格尺寸 = 灾前影像尺寸；dtype 为 uint8；值域 ⊆ `class_schema` 的键 ∪ {0}。 |
| Q3 有效空结果 | Q1、Q2 均通过，且掩膜读取正常、目标类别像素为 0 → 标 `valid_empty=true`，作为合法零值（E-07）。 |
| Q4 非致命告警 | `vec.connected_components` 处于 raster 模式且带 `vector_error` → 保留结果并记告警（E-08）。 |
| Q5 原子提交 | 临时目录 → `artifacts/` 原子移动，计算 sha256，写回执；失败则清理临时目录。 |

Q1、Q2 的"失败暴露"属于公共基础检查，G1–G3 全部启用（§9.1）。

### 7.4 Answer-Guard（最终答案前；取代原 StepDependencyVerifier）
| 检查 | 规则 |
| :--- | :--- |
| A1 字段绑定 | 每个数值答案字段必须指向某张 stat 回执的具体字段，且数值一致（相对误差 ≤0.1%，只允许四舍五入）（E-12）。 |
| A2 必要步骤链 | 数量/面积题：有效掩膜回执 → 显式类别筛选 → 统计回执。设施题：有效损毁产物 + 设施图层存在 → 坐标框架一致 → 叠加/缓冲回执。链路缺失则退回补算。步骤链只能依据工具文档与开发集定义。 |
| A3 补算与拒判 | 可恢复的（参数或证据不匹配）退回 Agent，同一题累计补算 ≤2 次；不可恢复的（输入缺失、模态无适配工具、工具反复失败）只对相关字段输出 null + 结构化原因，其余字段照常回答。 |

DORA 官方评分对 null 与拒判不给分（`score_scalar` 遇 null 得 0；提示词要求不可计算字段填 null）【源码】，所以拒判的收益只在故障注入集里报告（§9.4）。

### 7.5 异常处理总表
| 编号 | 场景 | 层 | 处理 | 生效组 |
| :-: | :--- | :--- | :--- | :--- |
| E-01 | 工具名幻觉或不在白名单 | Pre | 拒绝，返回白名单，计入重试预算 | 全部 |
| E-02 | `classes` 为空、越界或与上游 `class_schema` 不符 | Pre | 拒绝，返回真实 `class_schema` | G2、G3 |
| E-03 | `pixel_size_m` 缺失、≤0 或与绑定来源不一致 | Pre | 改写为绑定值并留档 | G2、G3（G1 只记录不改） |
| E-04 | 像素框架与世界框架混用；没有任何 GSD 来源 | Pre | 阻断，字段级结构化拒判 | G2、G3 |
| E-05 | 引用未登记或跨作用域的产物 | Pre | 阻断，列出本作用域合法句柄 | 跨作用域：全部；未登记：G2、G3 |
| E-06 | 工具返回 stub 或 error（含 OOM） | Post | 判失败，不签回执，返回工具失败码 | 全部 |
| E-07 | 真实零结果 | Post | `valid_empty=true`，作为合法零值 | 全部 |
| E-08 | raster 模式 + `vector_error` | Post | 保留结果并告警 | 全部 |
| E-09 | 重复请求（平台自动重试） | 幂等层 | 返回已提交回执 | 全部 |
| E-10 | GPU OOM 或工具服务崩溃 | 调度 | 清显存与临时目录，重启工具服务，本次调用失败并可诊断 | 全部 |
| E-11 | 单步 >240 s，或单题累计逼近 720 s | 调度 | 熔断，保存已完成回执与部分轨迹；超时计入分母 | 全部 |
| E-12 | 答案数值与回执不一致 | Answer | 阻断并反馈差异，最多重生成 1 次；仍不一致则直接输出回执表格并告警 | G3 |
| E-13 | 灾前/灾后尺寸不一致或模态不匹配 | Pre | 拒绝，返回适配工具或字段级拒判 | G2、G3 |
| E-14 | 空结果信封（缺输入时返回 0 但不带 stub） | Post | 判失败，不当作 0 | 全部 |
| E-15 | 数值前提违规（分母为 0、距离 ≤0）（增补） | Pre | 拒绝 | G2、G3 |
| E-16 | 产物无效：缺失、过旧、尺寸/值域不符（增补，原属 Q2） | Post | 判失败，不签回执 | 全部 |
| E-17 | 必要步骤链缺失（增补，原属 A2） | Answer | 退回补算 | G3 |

---

## 8. 评测

### 8.1 官方评测器的真实行为【源码 `evaluation.py`、`evaluate.py`】
- **输入**：`--run <dir>` 读取 `<dir>/<task>/benchmark.jsonl`；`--tasks-dir` 指向金标准目录；`--tau-r` / `--tau-a` 可改标量容差（同时影响答案分与 ParAcc）；没有 `--question-ids`。
- **缺维度**：某维度的文件缺失时，该维度被跳过，DORA 总分只平均已评维度（仅给告警）（L1225–1248）。
- **缺题**：维度文件存在但缺某题时，该题按空答案计分并计入分母（L1172–1222）。所以单题直接评测时，T1 分数会被稀释成"题分 / 132"。
- **ID 处理**：未知 ID 静默忽略；同一题多条记录时后者覆盖；报错题的 `predicted_answer` 是 "Error: …"，得 0 分。
- **任务序号**：映射键是 `(sample_id, task 序号)`。若在样本内部删减 `tasks` 数组，序号会漂移。子集只能按整样本过滤金标准；必须在样本内过滤时，要保留原序号映射。
- **答案容差**：标量容差为 `|ŷ−y| ≤ 1 + 0.2|y|`（L25–27、L72–89），计数字段同样适用（真值为 67 时，53–81 都判对）。
- **T-Exact-M**：是"最长匹配前缀 / 金标准长度"（L718–728）。

### 8.2 N-P0-01：官方 ParAcc 会放过错误参数（P0，源码确认）
- `metric_parameter_accuracy`（L877–986）按相同序号、相同工具名逐参数比较。数值用 `TAU_A + TAU_R·|gold|` 判定；列表逐元素递归比较，所以 `classes` 里的整数也走数值容差（L940–946、L960–965）。
- 路径参数：只要两条路径都不是轨迹内某步的输出（即都是原始输入），就直接判匹配（L821–824）。因此灾前/灾后对调、换成另一幅原始影像，都会被判对。
- 复算结果（与第三轮表一致）：
  - classes：3→2、3→4、1→2 误通过；只有 3→1 被拦。
  - GSD：0.3→0.5（面积 2.78 倍）、→1.0（11.1 倍）、→1.36（容差上界，20.6 倍）、→0、→负值，全部误通过；能通过的区间是 [−0.76, 1.36]。
  - 最终答案：1000 px 时，GSD 0.3→0.5 造成的面积错误（90→250 m²）会被答案分判错；5 px 时（0.45→1.25 m²）答案分也判对。
- **结论**：官方 ParAcc 只作横向对齐参考；参数绑定的收益必须用 §8.3 的严格指标证明。

### 8.3 严格指标（团队验收与答辩主证据）
| 指标 | 定义 |
| :--- | :--- |
| Strict-ParAcc | 同序号、同工具；离散枚举（`classes`、损毁等级）集合完全相等；连续量（`pixel_size_m`、`buffer_m`）相对误差 ≤1% 且 >0，不设绝对容差；路径参数须指向同一角色（同一原始输入句柄或同一上游步骤的产物），灾前/灾后不得互换。分别对 `llm_raw_args` 与 `resolved_args` 计算并同时报告（前者衡量 LLM，后者衡量整个系统）。 |
| Exact-Class-Acc | 类别参数完全正确的调用占比。 |
| Strict-GSD-Acc | GSD 参数与绑定来源一致（误差 ≤1%）的调用占比。 |
| Upstream-Wiring-Acc | 下游工具引用的掩膜/矢量恰好是本题对应上游步骤已提交产物的比例。 |
| Evidence-Validity | 答案中每个数值按证据包复算后一致（误差 ≤0.1%）的比例。 |
| 无依据断言率 | 上游失败、stub 或空信封之后仍给出数值的字段数 / 字段总数。 |
| 可选敏感性分析 | `evaluate.py --tau-a 0 --tau-r 0.05` 下的答案分，只作补充，不作门槛。 |

### 8.4 评测适配器要求
- **金标准过滤器**：按冻结清单整样本过滤，生成子集 `tasks-dir`，并输出清单哈希。
- **轨迹转换器**：网关审计日志（主数据源）或 AgentArts Trace（对照）→ DORA `benchmark.jsonl`。工具名用 DORA 原名；参数分别输出 LLM 原值版与系统落地版；必须包含全部 attempt 的调用（含超时前的部分轨迹）。
- **强校验**：清单内缺题记 0 分并告警；重复 ID、未知 ID 报错中断；报告只给逐题分与子集任务平均分，不报维度宏平均。
- **自检**：`evaluate.py --sanity` 全为 1.0；用 3 题金标准轨迹构造的运行目录在子集上逐题 1.0；同一题经官方 runner 与网关得到相同答案时，答案分一致。

---

## 9. 实验方案

### 9.1 分组（统一编号，取代各轮的 G0–G4、G2-ref、G3a/G3b 等）
**共同控制**：同一主 LLM 与版本、温度；单题步数上限 50；单题绝对截止 720 s；补算上限；同一感知缓存；同一白名单与句柄接口；同样的 Python 能力（如提供，所有组都在不挂载 gold 的沙箱里）；同样的公共基础检查（Q1–Q2）。

| 组 | 配置 | 回答的问题 |
| :--- | :--- | :--- |
| **G0 固定工作流** | 按题型写好的确定性脚本，覆盖测试集全部题型分支（光学/SAR 工具选择、类别映射、是否叠加设施）；主 LLM 只做一次槽位抽取（题型、目标类别、输出字段），不规划工具链；使用同一网关与回执 | 写几个模板是否就够？ |
| **G1 强通用 Agent** | 同工具；同文字规则说明（类别表、GSD 来源、句柄用法、何时填 null）；公共基础检查；不做参数绑定，没有答案闸门 | 配置良好的通用 Agent 能做到多好？ |
| **G2 = G1 + 证据账本参数绑定** | 开启 Pre-Guard P2–P7 | 核心机制的净收益 |
| **G3 = G2 + 答案证据闸门** | 开启 Answer-Guard A1–A3 | 闸门是否值得它的复杂度与误拒代价 |
| R-ref 官方 runner（参考） | `run_benchmark.py --mode ap --question-ids …`，同主 LLM，全部 108 个工具，无任何检查，同一 GPU 主机；在模型配置 `agent` 段设 `question_timeout_s=720` | 与公开榜单口径对齐；观察无约束时的自然失效分布（替代第三轮的"无规则 ReAct"组） |
| R-gold 金标准回放（参考） | 按金标准轨迹调用同一套感知模型，不用 LLM | 区分感知误差与 Agent 误差；不称"上限" |

**旧编号对照**：handoff/framework 的 G1/G2/G3/G4 对应本文 G0/G1/G2/G3。第三轮的 G0/G1/G2/G3 对应本文 G0/R-ref/G1/G3。第三轮的 G3 把三道检查打包在一起，无法归因，本文拆成 G2 与 G3。

### 9.2 数据切分与选题（11/23 前冻结并预登记）
1. **盘点**：下载 HF v1.1 后，用脚本列出金标准轨迹含 `seg.building_damage*` 的全部题，统计每题的维度、链长、所用工具、是否含 SAR/设施图层、影像是否带 CRS（GeoTIFF 还是 PNG）。
2. **事件**：由 `sample_id` 推导 `event_id`（示例 `la_palma_volcano_00000516` → `la_palma_volcano`）。规则须对照数据核实，并与 HF 卡上的"45 个事件"交叉检查。
3. **切分**：按事件随机划分，种子写入登记文件。开发事件约占 30%，其余为留出事件；留出题目录只读，开发阶段不得查看其题目与答案。
4. **留出集规模**：符合规则的留出题 ≤30 道则全跑；>30 道则按"维度 × 模态"分层随机抽 30 道，种子预登记。不足 20 道时公布实际数量，不用合成题凑数。
5. **冻结**：冻结后禁止增删题。预登记文件（选题规则、种子、清单哈希、分组、指标、判定规则）以 git commit 时间戳为准。
6. **12 月扩展**：初赛前扩展为验证性实验，60–80 题以上、覆盖尽量多的独立事件；另加 10–15 道明确标注为合成的不可回答/脏输入题。

### 9.3 指标
- **主指标**：逐题官方答案分（过滤版 tasks-dir，默认容差）。"解决" = 某次运行的任务得分为 1.0；"稳定解决" = 3 次重复中至少 2 次解决。
- **严格指标**：§8.3 全部。
- **可靠性**：每组 3 次独立重复，报告均值、极差、`pass^3`（3 次全部解决的题目比例），以及同配置翻转题数 F（只作噪声参考，不作单独门槛）。
- **完成率**：超时、报错、拒答、stub 全部计入分母；另报证据完成率、无依据断言率、可回答题误拒率（DORA 原题上被拒判的字段数 / 应答字段数）。
- **成本**：单题 token、费用（含工具内部 LLM，如启用）、工具调用数、墙钟时间（冷启动、热运行、缓存命中分列）、人工介入次数。
- **误差归因**：每题把答案同时与金标准和 R-gold 比较。与 R-gold 一致但错 → 感知误差；与 R-gold 不一致且错 → Agent 规划/参数误差（检查机制的目标区域）；不一致但对 → 单独标记。

### 9.4 故障注入集（单独报告、标明合成、不计入基准分）
在开发事件的题目上受控注入：感知 OOM（限制显存）、输入缺失、旧文件残留后感知失败、错误 GSD（含 docstring 的 0.8 m）、模态对调、灾前/灾后对调、空类别列表、错接上游掩膜、像素/世界框架混用、分母为 0。每类 ≥5 次。报告各组的拦截召回率、正常样本误拦率、拦截后的自修复率。

### 9.5 统计
20–30 题的探索性实验只做方向判断，不宣称显著。配对二分类（是否稳定解决）用 McNemar 精确检验；连续得分用按事件聚类的配对 Bootstrap（10,000 次）给 95% 区间；禁止把"题数 × 重复次数"当作独立样本数。

### 9.6 继续/止损判定（预登记，11/27 决策会执行）
1. **核心机制继续主张**，须同时满足：
   - (a) G2 相对 G1 净多"稳定解决" ≥3 题（N=20 时；N 不同时取 ⌈0.15N⌉）；
   - (b) 每道净增题都能在 guard_events 中找到对应的绑定或拦截记录；
   - (c) G2 的 Strict-ParAcc（系统落地版）与 Upstream-Wiring-Acc 高于 G1；
   - (d) G2 的完成率不比 G1 低 1 题以上。
2. **G3 保留条件**：官方分不低于 G2，无依据断言率下降，且可回答题误拒率不上升；否则 G3 降为可选展示功能。
3. **Agent 必要性**：若 G0 在官方分均值与严格指标上不低于 G2，且成本更低，则撤回 Agent 必要性主张，架构收敛为"AgentArts 意图路由 + 确定性工作流执行 + 证据回执审计"，Agent 只用于异构多意图题。
4. **立即停止该方向**：收益主要来自预存答案、缓存差异或更多调用预算；或失败几乎全部来自感知误差（按 R-gold 归因）。
5. **硬件止损**：Pi2 频繁 OOM 或单次纯推理 >240 s → 升配到 24 GB 以上；仍不行 → 改在缓存条件下做实验并如实标注。

---

## 10. 开发计划与阶段门槛（2026-11-21 → 11-30）

| 日期 | 任务 | DoD | 回退 |
| :--- | :--- | :--- | :--- |
| **D1 11/21（今日）** | A：申请 HF 授权并下载（可先用 `prepare_data.py --no-checkpoints` 拿任务与影像；该脚本没有单独下载某个权重的选项，两个建筑损毁权重 `seg_building_damage*.safetensors` 需用 HF CLI 按文件名下载，或直接全量下载约 12.7 GB 权重）；数据盘点、事件推导、工具频次 → 白名单草案。B：本地实跑附录 C 的 N-P0-01 与评测器行为核验；金标准过滤器 + `--sanity`。C：开 Pi2（或确认库存），定区域、域名与证书方案；登录 AgentArts 租户，建 Echo MCP。队长：取证赛题 2 正式规则（主 LLM 限制、Demo 要求、华为技术要求）；核对 HF `LICENSE.md`。 | 盘点清单 + "能否凑够 20 道留出题"的结论；N-P0-01 本地日志；子集评测可用；Pi2 可登录 | HF 慢就先拉 3 个建筑事件；Pi2 无库存就换可用区或用 24 GB 实例 |
| **D2 11/22** | A：感知 5 次压测（本地 2 小时原版试跑 + Pi2）→ `artifacts/day1_report.json`；R-gold 回放 3 题并评分。B：确定主 LLM 后，用 R-ref 官方 runner 跑 3 道开发题；轨迹转换器；开发题错误分类（感知 / 规划 / 参数 / 假成功 / 其他）。C：在 Pi2 上起 Streamable HTTP MCP（只暴露 `seg.building_damage`、`ras.area`、`ras.vectorize`，带 Bearer Token），用 AgentArts 工作流 MCP 节点跑 3 道真实题；实测 Agent 节点调用 MCP 的超时行为；导出 Trace 样例。 | 见下方阶段 1 门槛 | 见下方 |
| **D3 11/23** | 冻结预登记（题目清单、分组、指标、判定规则、种子）；网关：Ledger、作用域目录、`.session` 串行调度、幂等、缓存、Post-Guard；G0 脚本 | 预登记已提交；Post-Guard 故障注入（stub、空信封、旧文件、OOM）全部拦截，正常样本 0 误拦 | — |
| **D4 11/24** | Pre-Guard P1–P7、Answer-Guard A1–A3、E-01–E-14 单元测试；严格评测器 | 14 类异常测试 100% 通过；同一请求重复 5 次幂等且零串题；两题交替运行无串扰 | 设施叠加工具环境冲突时，首版先锁光学 + SAR 核心工具，矢量工具放第二梯队 |
| **D5 11/25** | AgentArts 完整编排（非流式节点、异常分支、补算上限）；最小 Demo 页面；开发集 5 题端到端（G0–G3 各跑一遍）；预计算感知缓存 | 5 题无人工干预跑通；答案附证据包；单题典型耗时 ≤5 min | Trace 字段不全时，以网关审计日志为准 |
| **D6 11/26** | 留出集正式实验：G0–G3 各 3 次 + R-ref 1 次 + R-gold；故障注入集 | 原始结果齐全，失败样本无遗漏 | — |
| **D7 11/27** | 补跑失败尾项；统计与失效归因；晚上开决策会，按 §9.6 判定 | `artifacts/benchmark_1126.md` | 触发止损就按 §9.6 调整架构与叙事 |
| **D8–D9 11/28–29** | 按决策定稿叙事；打磨 Demo；写重放说明；录屏；整理合规声明 | 材料零占位符、零夸大 | — |
| **D10 11/30** | 报名提交；打内部版本标签；列出 12 月初赛冲刺清单（60–80 题验证性实验） | 按时报名 | 作品材料最终冻结以官方 12 月通知为准 |

**阶段 1 门槛（D2 晚决策会；全部满足才进入 D3）**
1. 感知连续 5 次：无 OOM、无 stub、无空信封、无缺失产物；5 次掩膜 SHA256 一致（不一致则报告像素差异率）；16 GB 卡上峰值显存 <14 GB。
2. 产物：掩膜尺寸 = 灾前影像尺寸；值域 ⊆ {0,1,2,3}；GeoTIFF 输出的 CRS 与 transform 与灾前影像一致；PNG 输出登记网格来源。
3. 耗时：单次感知推理目标 ≤90 s，硬上限 240 s；演示题热运行端到端 ≤3 min；冷启动单独记录。
4. 闭环：≥3 道真实题经 AgentArts → 公网 HTTPS MCP → GPU → 结果回传，Trace 已导出；报告分列"执行成功"与"答案正确"。
5. 评测：`--sanity` 全为 1.0；用金标准构造的子集运行目录逐题 1.0。

**未过门槛的处理**：第 1 或第 3 条不过 → 硬件止损（R-3、§9.6）。第 4 条不过 → D3 上午继续联调；D3 晚仍不过，Demo 改为"网关直连 + AgentArts 录屏说明"并上报风险。第 5 条不过 → 先修适配器，实验顺延。

**耗时预算一览**（全文统一）：单次感知推理目标 ≤90 s、熔断 240 s；Nginx/Caddy 读超时 300 s；MCP 节点超时 900 s；演示题热运行 ≤3 min；开发题典型 ≤5 min；单题绝对截止 720 s（低于引用的工作流总时限 15 min 与 DORA runner 的 900 s）。

---

## 11. 下游任务卡

> 已由 `docs/07_structure_and_tasks.md` 的 T00–T18 与 `prompts/codex/` 取代；本节保留作对照。

### 卡 1（成员 A，D1）数据盘点与事件切分
- **输入**：HF v1.1、DORA commit `0463254…`。
- **产出**：`configs/inventory.csv`（建筑相关题：question_id、event_id、维度、链长、工具序列、模态、是否含设施图层、影像格式与 CRS）；`configs/event_split.json`（种子、开发/留出事件）；`configs/tool_whitelist.json`；`configs/tool_contracts.json`（真实工具名、参数签名、模态契约，每条注明 docstring 出处行号）。
- **验收**：盘点脚本只读任务 JSON；白名单覆盖 ≥95% 的所选题；给出留出题数量。

### 卡 2（成员 A，D2）感知稳定性压测与 R-gold 回放
- **目标**：`scripts/verify_single_case.py` 直接启动 DORA 原生的 perception / calculate / analysis stdio 服务（官方模块，固定 `--temp_dir`），用首题金标准轨迹的参数连续执行 5 次：感知 → Post-Guard 校验 → 按金标准链计算数量与面积 → 导出叠加图 → 生成 `benchmark.jsonl` 并用过滤版 tasks-dir 评分。
- **监控**：NVML 以 100 ms 采样整卡显存（取峰值）；按进程树统计内存；每次复制产物并计算 SHA256；解析 stub 的 `error` 文本。
- **产出**：`artifacts/day1_report.json`，含 5 次运行的峰值显存/内存、冷启动与热运行耗时、掩膜哈希、stub 次数、官方答案分与数值误差、环境快照。

### 卡 3（成员 B，D1–D4）评测适配器、轨迹转换器、严格评测器
- **产出**：`src/eval/gold_filter.py`、`src/eval/trace_to_dora.py`、`src/eval/strict_metrics.py`，以及 `tests/test_eval_adapter.py`。
- **验收**：§8.4 全部自检通过；严格评测器能识别附录 C 中的全部错误参数用例（官方 ParAcc 判 1.0，严格指标判 0）。

### 卡 4（成员 C，D2–D5）网关与 AgentArts 闭环
- **D2**：最小网关，3 个工具、Bearer Token、HTTPS，AgentArts 调通 3 题。
- **D3–D4**：完整的 Ledger、作用域与 `.session` 串行调度、幂等与缓存、Pre/Post/Answer-Guard，加上 E-01–E-14 测试与隔离测试。
- **D5**：AgentArts 工作流编排（非流式节点、异常分支、补算 ≤2）、最小 Demo 页面。
- **产出**：`src/gateway/*`、`tests/test_{pre,post,answer}_guard.py`、`tests/test_isolation.py`、一份完整调用 Trace。

### 卡 5（成员 B + C，D5–D7）对照流水线与报表
- **产出**：`scripts/run_eval_1126.py`、`scripts/fault_injection.py`、`artifacts/benchmark_1126.md`。报表内容：官方分与严格指标、关键错误分类统计、含失败/拒答的完成率、`pass^3` 与翻转数、误差归因、耗时与费用、故障注入集结果（单列、标明合成）。

### 推荐目录
```text
disaster-damage-agent/
├── configs/  preregistration.json  inventory.csv  event_split.json  tool_whitelist.json  tool_contracts.json
├── src/
│   ├── schemas.py                 # TaskContext / LedgerArtifact / ToolCallRecord / ReplayRecord（pydantic v2）
│   ├── gateway/  app.py  dora_bridge.py  ledger.py  pre_guard.py  post_guard.py  answer_guard.py  cache.py  monitor.py
│   ├── eval/     gold_filter.py  trace_to_dora.py  strict_metrics.py
│   └── pipelines/ fixed_workflow.py (G0)  agent_runner.py (G1–G3)
├── scripts/  inventory.py  verify_single_case.py  fault_injection.py  run_eval_1126.py
└── tests/    test_pre_guard.py  test_post_guard.py  test_answer_guard.py  test_isolation.py  test_eval_adapter.py
```
其中 `dora_bridge.py` 负责管理 DORA 原生 stdio 服务、在锁内切换 `.session`、持有全局 GPU 锁。

---

## 12. 交接参数表（实测后填写；任一项为空即视为未完成）

原交接表把 5 项标为"已完成"，但全部实测值为空，且"是否 stub：否"在没有数据时就已预填。现全部重置为"未完成"。

| 类别 | 需填写的参数 | 负责人 | 状态 |
| :--- | :--- | :--- | :--- |
| 本地环境 | Python 版本；PyTorch / CUDA；驱动版本；GPU 型号与 `torch.cuda.get_arch_list()`；项目根；独立数据根路径 | A | 未完成 |
| 数据 | HF 授权时间；`manifest.json` sha256；已下载权重（文件名 + sha256）；首题 `question_id`；影像尺寸、格式与 CRS | A | 未完成 |
| 感知压测 | 5 次峰值显存/内存；冷启动/热运行耗时；5 个掩膜 sha256；stub 次数及 error 文本 | A | 未完成 |
| 评测 | `--sanity` 结果；子集评测脚本路径；N-P0-01 本地日志路径 | B | 未完成 |
| 主 LLM | 提供商、型号、版本、温度；是否为 OpenAI 兼容端点（R-ref 需要）；单价 | B | 未完成 |
| 云端部署 | 区域；实例规格；驱动类型；公网地址/域名；是否需备案；证书签发方；鉴权方式 | C | 未完成 |
| AgentArts | 工作流/智能体 ID；MCP 节点超时实测；Agent 节点调用 MCP 的超时实测；Trace 导出样例路径；代码节点 / FunctionGraph 现状 | C | 未完成 |
| 赛事规则 | 赛题 2 规则截图或链接（主 LLM 限制、Demo 要求、华为技术要求） | 队长 | 未完成 |

---

## 13. 许可与合规

> 以下为工程合规整理，不构成法律意见；有疑问请向学校或赛事方确认。

| 资产 | 许可 | 状态 | 约束 |
| :--- | :--- | :--- | :--- |
| DORA 代码 | Apache-2.0 | 【官方页】README | 保留版权与许可声明 |
| 仓库内置 DINOv3 代码（`segmentation/dinov3`） | DINOv3 License | 【源码】许可全文 | 见下方 DINOv3 条款 |
| 建筑损毁权重（`seg_building_damage*.safetensors`，DINOv3 ViT-L 骨干） | HF 卡标注为 "DINOv3 License (Built with DINOv3)" | 【官方页】HF 卡 | 同上；保留 "Built with DINOv3" 标注作为致谢 |
| SegFormer 代码与权重 | NVIDIA Source Code License（仅限研究/评估的非商业用途） | 【源码】【官方页】 | 首版不调用（滑坡、水库工具），不打包 |
| SpaceNet 7 HRNet 权重 | Apache-2.0 | 【官方页】HF 卡 | — |
| GVLM 滑坡模型 | CC BY-NC-SA 4.0 | 【官方页】HF 卡 | 首版不用 |
| Swin 等其余权重 | HF 卡摘要未列出 | 待查 `LICENSE.md` | — |
| DORA 标注（tasks、金标准轨迹、答案） | CC BY-NC-SA 4.0 | 【官方页】 | 非商业；衍生标注须同协议共享 |
| 原始影像 | 依来源为 CC BY-NC-SA / CC BY-NC / CC BY / CC0 / 公有领域 | 【官方页】HF 卡 | 不重新打包分发；按最严格的非商业要求执行 |
| PlanetScope 裁切（Harvey 2017） | CC BY-SA 4.0，署名 Planet Labs | 【官方页】HF 卡 | 展示时署名 |
| OSM 图层（`images/**/osm/`） | ODbL 1.0 | 【官方页】HF 卡 | 展示时署名 "© OpenStreetMap contributors" |

**DINOv3 License 正文的主要义务**（第 1.b 条）：
1. 再分发 DINO 材料或其衍生物时须附上协议全文；
2. 发表基于 DINO 材料的研究结果时须致谢；
3. 遵守贸易管制：被许可人本身不得是贸易管制对象，且不得用于军事、战争、核、情报/间谍、武器等用途。

正文中没有单列"必须显示 Built with DINOv3"的条款（第三轮的说法有夸大），但保留该标注无害。**团队须自查第 3 点**：确认所在单位不在相关管制名单上；作品提交时不打包分发 DINOv3 派生权重，若确需分发，须附协议全文。

**数据集卡写明的禁止用途**：军事或情报目标识别、对个人或社区的监控、歧视性定价/承保/划红线【官方页】。

**待核实**：HF 门控仓库内的 `LICENSE.md` 全文；赛题 2 对外部 LLM、自托管 GPU 服务与华为云服务占比的规定。

---

## 14. 最终技术决策清单

| 编号 | 决策 |
| :--- | :--- |
| D-01 定位 | 统一为"面向历史灾害影像的可复核建筑损毁核查辅助智能体（L2）"；禁用 §1.2 所列表述。 |
| D-02 计数口径 | 展示层用 `damaged_component_count` 与 `estimated_damaged_area_m2`；评测答案 JSON 保留 DORA 原字段名。 |
| D-03 版本 | 固定代码、数据、权重、契约版本，ReplayRecord 记录完整哈希。 |
| D-04 GPU | 云端首选 Pi2（T4 16 GB），开机验证驱动与 sm_75；禁用 V100；本地 8 GB 的用途由 R-3 实测决定。 |
| D-05 部署 | 云端同机：网关 + DORA 工具服务 + HTTPS；首版无队列，引入条件见 §5.4。 |
| D-06 AgentArts 职责 | 交互、编排、按网关判定分支、异常分支、Trace、评估模块回归、网页发布；任何校验都不依赖代码节点。 |
| D-07 MCP 接入 | 1 个服务、≤15 个工具；Streamable HTTP；受信 CA 证书；Bearer Token；节点非流式。 |
| D-08 隔离 | 全局 GPU 锁 + 锁内切换 `.session` + 每个 attempt 独立目录 + 权重只读；所有组使用同一句柄接口。 |
| D-09 产物真实性 | Post-Guard Q1–Q5；旧文件、空信封、stub 一律不能成为证据。 |
| D-10 有效空结果 | 全零掩膜在 Q1–Q2 通过后标 `valid_empty=true`；raster 模式的 `vector_error` 只记告警。 |
| D-11 幂等与缓存 | 按 §6.5 的两种键；重复请求复用回执，绝不一概拒绝。 |
| D-12 参数绑定 | 句柄接线（P4）、类别（P5）、GSD 以 `input_data` 为准（P6）；LLM 原值全部留档。 |
| D-13 网格与框架 | 灾前/灾后尺寸一致必查；CRS 有才比较；不一刀切地拒判 SAR 或 PNG；像素/世界框架不得混用。 |
| D-14 补算与拒判 | 可恢复问题补算 ≤2 次；不可恢复问题按字段拒判；禁止编造数值。 |
| D-15 双轨评测 | 官方 `evaluate.py` 只作对齐参考；验收与答辩以 §8.3 严格指标为主。 |
| D-16 评测适配器 | 整样本过滤；缺题记 0 并告警；重复或未知 ID 报错；不报维度宏平均。 |
| D-17 分组 | G0–G3 + R-ref + R-gold（§9.1），其余旧编号作废。 |
| D-18 公平控制 | 同 LLM、预算、截止时间、缓存、规则说明、Python 能力；G0 必须覆盖全部题型分支。 |
| D-19 防泄漏 | gold 物理隔离；11/23 预登记并冻结清单；规则只依据开发集与工具文档。 |
| D-20 统计纪律 | 3 次重复、`pass^3`、McNemar、事件聚类 Bootstrap；不虚增样本量；F 只作参考。 |
| D-21 Demo | 最小 Demo 必做，不依赖实验门槛。 |
| D-22 合规 | 按 §13 执行；完成 DINOv3 贸易管制自查；只用于非商业用途。 |

---

## 15. 尚未解决的阻塞项

| 编号 | 阻塞项 | 所需证据 | 负责人 | 截止 |
| :-: | :--- | :--- | :--- | :--- |
| B-01 | 原评分函数本地实跑留档（源码已核对，结论已明确） | 附录 C 命令的输出日志 | B | D1 |
| B-02 | HF 数据下载、建筑题盘点、`LICENSE.md` 核对 | `inventory.csv`、留出题数量、许可条款摘录 | A / 队长 | D1 |
| B-03 | Pi2 实测：驱动、arch、显存、耗时；区域与域名/备案方案 | 卡 2 报告；`nvidia-smi` 截图 | A / C | D2 |
| B-04 | AgentArts 租户：MCP 连通、两类超时、Trace 导出格式、代码节点 / FunctionGraph 现状、配额 | 截图与 Trace JSON 样例 | C | D2 |
| B-05 | 赛题 2 正式规则（主 LLM 限制、Demo 要求、华为技术要求） | 官网或答疑群的书面确认 | 队长 | D1–D2 |
| B-06 | 主 LLM 选定（须能被 R-ref runner 以 OpenAI 兼容端点调用；若规则要求华为模型，优先选租户内可用的模型） | 交接表"主 LLM"一栏 | B | D2 |
| B-07 | 第二轮完整原文（摘要称有 24 条决策，本次只见 12 条）与本文 §14 的逐条核对 | 完整的 `dora_round2_arbitration.md` | 文档负责人 | D3 |
| B-08 | 若答辩要引用 DORA v2 论文的失效占比或 *Trust Before Autonomy* 的数字，须先核对原文 | 原文截图与页码 | 文档负责人 | D8 |
| B-09 | DINOv3 License 贸易管制条款自查 | 自查记录 | 队长 | D3 |

---

## 附录 A：勘误表（原文 → 纠正）

| # | 位置 | 原表述 | 问题 | 纠正后 | 依据 |
| :-: | :--- | :--- | :--- | :--- | :--- |
| 1 | framework §3.2/3.3 | 工具 `seg.building_damage_opt` | 不存在 | `seg.building_damage`（光学/光学）、`seg.building_damage_opt_sar`（光学/SAR） | F2 |
| 2 | framework §3.1 | TaskContext 自定义字段（`pre_image.path`、`crs`、`timestamp`…） | 与 DORA 结构不一致 | 复用 `sample_id`、`input_data.*.{modality, pixel_size_m, spatial_coordinate_system, band_info}`；项目字段放 `ext`（§6.2） | F15 |
| 3 | framework §3.2 | 句柄 `@A1_damage_mask` 全局唯一 | 跨题会重名、串用 | 句柄按 run/task/attempt 作用域隔离（§6.1） | F11 |
| 4 | framework §3.3 | `cache_key` 只含工具名、输入哈希、参数 | 换权重或代码后仍命中旧结果 | 加入权重哈希、DORA commit、schema 版本、补丁 ID（§6.5） | 第一轮 P1-10 |
| 5 | framework §4.1 第 2 项 | 灾前/灾后 bbox 须有有效交集 + 时间戳 | DORA 示例无时间戳；PNG/SAR 产物无地理参考 | 尺寸一致必查 + 角色绑定；有时间戳才查先后（P2、P3） | F4、F5 |
| 6 | framework §4.1 第 4 项 | 禁止对 EPSG:4326 按像素平方算面积 | `ras.area` 不读 CRS，真实风险是 GSD 数值 | GSD 溯源绑定（P6） | F8 |
| 7 | handoff §2.2；framework §4.1 第 5 项 | 假成功 = `status:"stub"` | 漏掉空结果信封与旧文件 | 三类假成功 + Post-Guard Q1–Q5 | F10 |
| 8 | handoff §2.2 | "`--dry-run` 仅用于全量权重检查；单样本需单独写子集检查脚本" | 官方 runner 原生支持单题；dry-run 要求 13 个权重齐全、108 个工具全部加载 | 单题直接用 `--question-ids`；另写的只是产物校验与资源监控 | F14 |
| 9 | handoff §2.1 | "batch 从 2 降至 1" | 没说明实现方式 | 只能改函数默认参数，以补丁提交并保留 diff（R-2） | `inference.py` L55、L71 |
| 10 | handoff §2.2 | "部分路径的 CPU 回退" | 容易误解为 OOM 时会回退 | 只在 CUDA 不可用时整体用 CPU；OOM 变成 stub（R-3） | `perception.py` L31、L267 |
| 11 | handoff §2.3 | "标注与部分感知权重为 CC BY-NC-SA 4.0" | 字面成立（GVLM），但对本项目有误导：建筑权重属 DINOv3 License | 按 §13 分组件列表 | HF 卡 |
| 12 | 第三轮 §12、D-20 | "必须标注 Built with DINOv3" | 这是 HF 卡上的标签，不是许可正文条款；正文义务另有三条 | §13（附协议全文、发表致谢、贸易管制） | 许可全文 |
| 13 | handoff §3 | 5 项"已完成"、值为空、"是否 stub：否"已预填 | 没有实测证据 | 全部重置为"未完成"（§12） | — |
| 14 | handoff §4；第三轮 Day2、B-03、E-11 | 耗时阈值 3 min / 90 s / 4 min / 5 min / 12 min / 240 s 散落各处、互相不一致 | 无法据此判定 | 统一为 §10 的"耗时预算一览" | — |
| 15 | handoff §4 阶段 2 | "净多解决 ≥3 题"，但未定义"解决" | 门槛无法执行 | 定义"解决 / 稳定解决"，并补充可归因、完成率条件（§9.3、§9.6） | 第一、二轮 |
| 16 | handoff §5 任务卡 2；framework §2 | 公网队列 + 本地 Worker 拉取 + 异步延时轮询 | 在 900 s 上限与同机部署下多余，且引入新故障模式 | 首版删除，给出引入条件（§5.4） | F13；第一、二、三轮一致 |
| 17 | framework §1、§2 Layer 2 | 用 CodeInterpreter / 代码沙箱复算 | 平台能力说法有分歧，且没有必要 | 校验与复算全部放在网关；平台内复核仅作可选展示（§4.1） | 第一至三轮 |
| 18 | framework §4.2 | StepDependencyVerifier 独立模块 | 若从金标准归纳步骤链，等同于 IF 模式 | 并入 Answer-Guard，步骤链只依据工具文档与开发集（§7.4） | 第一轮 P1-05 |
| 19 | framework §6；第三轮 §11.1 | G1–G4 与 G0–G3 两套编号；第三轮 G3 把三道检查打包 | 编号冲突，无法归因 | 统一为 §9.1 | — |
| 20 | 第三轮 D-14、P1-09 | 提到 "G4" | 第三轮自己的分组里没有 G4 | 改称 Answer-Guard 的补算与拒判分层 | — |
| 21 | framework §6.2 第 3 项 | "可核查样本误拒率" | DORA 没有"应拒判"真值 | 定义为可回答题误拒率；拒判收益只在故障注入集报告 | 第一、二轮 |
| 22 | 第三轮 §1、§6、D-03 | "8 GB 仅能用于 mock" | 未实测的推断 | 按 R-3 实测决定用途 | F17 |
| 23 | 第三轮 D-11、E-03 | "`pixel_size_m` 与 GeoTIFF 元数据误差 ≤1%" | 金标准用的是 `input_data` 的值；地理坐标系 GeoTIFF 的 transform 单位是度，比较会恒失败 | 以 `input_data` 为准，GeoTIFF 只作米制投影下的一致性检查（P6） | F7、README 示例 |
| 24 | 第三轮 D-12、Layer 3 | CRS/affine/米制不满足就直接阻断；拦截"缺失或非米制 CRS" | 会误拦合法的 PNG/SAR 题 | 只有尺寸不一致与"无任何 GSD 来源"才阻断（P2、P6） | F4 |
| 25 | 第三轮 §6.4 | "约 19% 的固有感知误差上限，任何 Agent 都不可能突破" | 金标准回放是参考线，不是严格上限 | F16 的表述 | README |
| 26 | 第三轮 P1-04 与 §6 | SAR 34.1% / 矢量 27.9% 与"矢量 18%–27%"并列 | 自相矛盾（27.9 不在 18–27 区间内），且未能复核 | 不再引用这些数字，只引 README 的结论 | F19 |
| 27 | 第三轮 §2 | 可信度统计（第一轮 4/11/3/4，55–60%；第二轮 80–85%） | 与第二轮自洽的计数（3/12/3/4）不符，无法从第三轮自己的表格推出；百分比是主观数 | 删除 | 第二轮逐项复核 |
| 28 | 第三轮 N-P0-01、P1-03 | "源码行号待本地核验" | 已核实 | `evaluation.py` L877–986；`analysis.py` L1912–1950（栅格回退分支确实存在） | 【源码】 |
| 29 | 第一轮 P1-03 | "没有栅格连通域计数工具" | 错误 | `vec.connected_components` 有栅格回退（第二轮的纠正正确） | F9 |
| 30 | 第三轮 §2、N3-P1-04 | "DORA 前六名差距仅 2.57 pp" | 数字来自 v1.0 榜单（53.74 − 51.17） | 注明 v1.0 口径；v1.1 榜单目前只有 2 个模型 | README |
| 31 | 第三轮 P1-09 | 以 *Trust Before Autonomy* 证明"DORA 对拒判无加分" | 外部论文未核实，而源码可直接证明 | 改以源码为据（null 得 0 分） | 【源码】 |
| 32 | 第三轮 §13 | 实验放在 Day 8–9，决策点后移到 11/29 | 留给材料的时间不足 | 实验 D6（11/26），决策 D7（11/27）（§10） | — |
| 33 | handoff §2.3 vs 第三轮 §11.2 | "开发 10 + 测试 20" 与 "30%/70% 事件切分" 并存 | 不一致 | 事件级约 30% 开发；留出 ≤30 题全跑，>30 题分层抽 30 题（§9.2） | — |
| 34 | 第一轮 §9 / 第二轮 §9 | "净增必须大于翻转数 F" 作为单独止损条件 | 第二轮已论证不合理 | F 只作噪声参考（§9.3） | 第二轮 |
| 35 | handoff §1 | "NeurIPS 2026 Oral" | 不够精确 | NeurIPS 2026 Evaluations & Datasets Track，Oral | README |
| 36 | handoff §1 时间节点 | 演示交互"仅通过验证后执行" | 赛题 2 要求可视化 Demo（二手来源） | 最小 Demo 必做（D-21） | 第一轮 P1-11 |

---

## 附录 B：各轮审查结论的去留（摘要）
- **第一轮（红队）**——采纳：三类假成功；官方评测不能直接做子集与 AgentArts 轨迹评分；工具名错误；GSD 溯源比 CRS 检查更重要；推迟队列；数据泄漏要有技术隔离；建筑数量即连通区域数；预登记与故障注入集；R-gold 归因表。纠正：栅格连通域分支确实存在；代码节点能力有争议，设计上不依赖；"净增 > F"不作门槛。
- **第二轮**——采纳：N-P0-01；回执 + 独立目录 + 原子提交 + 有效空结果；子集过滤的序号问题；`.session` 隔离（N-P1-03）；超时丢失部分轨迹（N-P1-05，源码确认）；四组设计思路（公共基础检查各组共有）；三级重放；F 只作参考。
- **第三轮**——采纳：双轨评测与严格指标；Pi2 优先、禁用 V100；单一 MCP 网关、HTTPS、受信证书、Bearer Token；非流式节点；12 类异常表（扩展为 14 类）；DINOv3 License 归属；L2 定位与禁用表述。纠正：见附录 A 第 12、20、22–27、30–32 条。

---

## 附录 C：Day-1 本地核验命令（团队执行，留档日志）
```bash
git clone https://github.com/Junjue-Wang/DORA.git && cd DORA
git checkout 0463254facde24302fa4fef360975f6d1f195eee
git show --stat HEAD                      # 预期：只改 README.md
python scripts/evaluate.py --sanity       # 预期：所有指标 1.0（需先 prepare_data --no-checkpoints）

python - <<'EOF'
from dora import evaluation as ev
T = lambda a: [{"call": "ras.area", "args": a, "obs": {}}]
gold = T({"mask_path": "/data/correct.tif", "classes": [3], "pixel_size_m": 0.3})
cases = {
  "classes [2]":   {"mask_path": "/data/correct.tif", "classes": [2], "pixel_size_m": 0.3},
  "classes [4]":   {"mask_path": "/data/correct.tif", "classes": [4], "pixel_size_m": 0.3},
  "gsd 0.5":       {"mask_path": "/data/correct.tif", "classes": [3], "pixel_size_m": 0.5},
  "gsd 1.36":      {"mask_path": "/data/correct.tif", "classes": [3], "pixel_size_m": 1.36},
  "other raw path":{"mask_path": "/data/other_post.tif", "classes": [3], "pixel_size_m": 0.3},
  "all wrong":     {"mask_path": "/data/other_post.tif", "classes": [2], "pixel_size_m": 0.5},
  "classes [1]":   {"mask_path": "/data/correct.tif", "classes": [1], "pixel_size_m": 0.3},
}
for k, a in cases.items():
    print(f"{k:16s} ParAcc = {ev.metric_parameter_accuracy(T(a), gold)}")
# 预期：除 classes [1] 为 0.6667 外全部为 1.0（3 个参数里只错 classes 一个）
pre, post, m = "/d/x_pre.tif", "/d/x_post.tif", "/tmp/q/seg_building_damage_mask_abc123.tif"
g2 = [{"call": "seg.building_damage", "args": {"pre_image_path": pre, "post_image_path": post}, "obs": {"mask_path": m}},
      {"call": "ras.area", "args": {"mask_path": m, "classes": [3], "pixel_size_m": 0.3}, "obs": {}}]
p2 = [{"call": "seg.building_damage", "args": {"pre_image_path": post, "post_image_path": pre}, "obs": {"mask_path": m}},
      {"call": "ras.area", "args": {"mask_path": m, "classes": [3], "pixel_size_m": 0.3}, "obs": {}}]
print("pre/post swapped ParAcc =", ev.metric_parameter_accuracy(p2, g2))   # 预期 1.0
EOF

# 单题官方运行（确定主 LLM 后）；dry-run 只下载建筑权重时预期返回 1（缺 checkpoint）
python scripts/run_benchmark.py --model configs/models/<model>.json --tasks t1 --question-ids <qid> --dry-run
python scripts/run_benchmark.py --model configs/models/<model>.json --tasks t1 --question-ids <qid> --run-name smoke_ap
```
