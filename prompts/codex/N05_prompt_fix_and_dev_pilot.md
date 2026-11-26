现在我准备进行华为ict比赛项目建设，这个项目是DORA 灾害应急作业智能体，现在虚拟环境已经创建好了，d\anaconda3\envs\ict,但是其余工作你需要用d\anaconda3\envs\codex来完成，不清楚的请你询问我。

## 环境约定（本机 Windows，先读）
- 项目命令用 `D:\anaconda3\envs\ict\python.exe`；辅助工具（ruff 等）用 `D:\anaconda3\envs\codex\python.exe`。不建 `.venv`，不用 PATH 上的 `python`。
- 不清楚的地方先问我，或写进 `docs/OPEN_QUESTIONS.md` 后停下，不要猜。
- 基线为 N04 提交 `d9bb36a`，分支 `task/N02-agentarts-real-chain-preparation`。先确认工作区干净。

---

# N05 提示词与证据页修正 + 开发集 G1/G3 对比试点

## 一、背景

N04 已经在 AgentArts 正式网页跑通了 1/12/20 工具，Santa Rosa 也走到了 accepted 和证据页（见 `docs/codex_reports/N04.md`）。这次正式运行暴露了四个产品问题：

1. 前两次 `task_submit_answer` 被拒：一次 S0/E-05（会话不存在），一次 A1/E-12（evidence 写成了嵌套对象），第三次改成平铺字符串才 accepted。
2. Agent 的中文说明把 `vec_connected_components` 的 vector 模式说成"合并拓扑相接的多边形"。固定 DORA 实际返回的是矢量化后的要素个数。
3. 证据页下载的文件名是 `@s1.mask_path`、`@s3.vector_path`：没有扩展名，也没有 `Content-Disposition`；GeoJSON 还按 `application/octet-stream` 返回。
4. （已在 N04 修正）DOM 提取时曾漏脱敏相对签名 URL。

比赛需要一组定量证据，证明网关（G3）比强通用 Agent（G1）更可靠。但预登记的正式实验（exp1126，留出集）仍被以下问题挡住：
- Q-010：事件映射未批准；
- 输入缺件：直接输入缺 330 个，评分多边形缺 18 个；
- Q-004/Q-008：R-gold / R-ref 门槛。

所以本轮只做**开发集试点**，全程标明"开发集试点，不是预登记主结果"，不接触留出集的内容。

## 二、约束
- 不改 DORA、工具 Schema、Guard 语义、profiles/group_profiles、预算或已有登记。
- 不读取 test 公开清单正文、test 金标准或评分多边形。dev 的金标准只用于开发集评分和工具覆盖计算。
- 修改 `rules_block.md` 时，必须同步 `agentarts_demo_agent_system.md` 的副本，并更新 `prompts/runtime/README.md` 与 T12 一致性测试。
- 记录每个运行时提示词文件改动前后的 sha256。
- 所有组共用一份 `configs/llm.yaml`（不提交），模型须与 AgentArts 的「灾损核查-接入验证」配置相同。
- LLM 调用会产生费用。批量运行前先给我费用估算，等我给出上限并批准。
- 隧道和 AgentArts 平台只在 E 阶段使用，而且须我批准窗口，规则沿用 N04。

## 三、阶段 A：提示词与证据页修正（离线完成，单独提交）

### A1. 复盘 Santa Rosa 两次拒收
读取 `../prep/N03/runs_root/n03-santa-20261126/santa_rosa_demo_task0/a1/` 的账本和 SubmitRecord，查明以下两点：
- **E-05 那次传入的 session 错在哪。** 只比较长度、sha256 前 8 位和差异位置类型（截断、字符错、编造），**不打印 token**。
- **E-12 那次 evidence 的结构。** 只记录键名和值的类型。

结果写入 `../prep/N05/santa_rosa_rejections.json`，后续改动依据这份证据，不凭猜测。

### A2. 运行时提示词
- **R8：** 补一个具体例子，说明 evidence 是"每个答案字段对应一个字符串"的平铺对象，例如 `{"<answer_field>": "@s2.count"}`。值不能是对象、列表或数字；值为 null 的字段写 `"reason:..."`。
- **R7：** 补一句：数量要报告为"损毁连通区域（矢量要素）个数"，不要说成合并多边形或建筑栋数，也不要描述工具输出之外的算法。
- **session 复制：** 如果 A1 证实是复制错误，增加一条"session 必须逐字原样传递，不得截断或重打"。放在 rules block 还是模板的 SESSION 段，由你按 README 的"与 DORA 差异"约束选定，并在 README 中写明。
- **demo 系统提示词：** 同步上述规则，并把中文"口径说明"改为"数量为类别3矢量化后的连通区域（要素）个数，不是精确建筑栋数；面积为按像元估算的面积。"
- **测试：** 一致性测试覆盖新增规则，并检查 G1/G2/G3 渲染后的 RULES 完全相同。

### A3. 证据页下载
- `/artifacts/{session}/{handle}` 的响应加上 `Content-Disposition`：
  - 文件名形如 `<task_id>_s<step>_<key>.<ext>`，只含安全字符；同时给出 `filename*`。
  - PNG 用 `inline`，其他类型用 `attachment`。
- `.geojson` 返回 `application/geo+json`。
- 证据页上的下载链接加 `download` 属性。
- 哈希校验、签名和 404 行为不变。
- 测试要覆盖：文件名不含 `@`、`..`、路径分隔符或控制字符；页面 `<img>` 仍能正常加载。

### A4. 回归与提交
跑全量 pytest 和 ruff，然后提交 `N05-A: tighten evidence/session rules, explain component counts, name downloads`。

## 四、阶段 B：开发集数据就绪（每个决定先问我）

### B1. 事件映射（需要我批准）
给我看 `../prep/N02_identity_20261123/` 候选映射的汇总：
- 40 个候选分组、309 个样本；239 道合格题对应的 211 个样本是否全部被覆盖；
- 27 个未定样本中，有没有合格题依赖它们；
- 和 HF 卡"45 个事件"的差异，以及原因。

请我决定三件事：
1. 是否采用候选映射，写入 `configs/event_map.overrides.json`；
2. 27 个未定样本如何处理；
3. 报告中如何如实说明与 45 的偏差。

未获批准就停下。

### B2. 缺件清单（需要我批准下载）
先查明 `data inventory` / `data split` 是否必须读取全部合格题的影像头，再给出**最小必需**的下载范围，内容包括：
- 文件数、总大小；
- 来源：官方数据集的固定 revision；
- 存放位置；
- 是否涉及 test 题的输入。test 题只用于盘点影像头，不读取其金标准。

我批准后才下载，不覆盖或修改原始文件，并逐一核对大小和哈希（如果来源提供）。

### B3. 切分与冻结
1. 依次执行 `data inventory`、`data split`（用文档登记的默认 split_seed，不得改种子凑数）、`data public --split dev`。
2. `prereg freeze --stage 1` 冻结后不能撤回，执行前先问我。
3. 如果事件数核对或切分不满足 05 §2，按规则停下并记录，不自行调整。

### B4. 工具覆盖（试点开始前预先声明）
按规划盘点计算每道 dev 题的金标准工具集，是否落在以下两种工具面内：
- 面 1：默认 8 个 DORA + 4 个网关；
- 面 2：N04 S5 验证过的 20 工具面，需说明它使用的诊断契约与 v2 的关系。

把两种面的覆盖题数报给我，由我选定试点用哪一种。选定的"覆盖子集"在运行前写入 `../prep/N05/pilot_plan.json` 并记录哈希，之后不得改动。

## 五、阶段 C：LLM 端到端冒烟

1. 按 `configs/llm.example.yaml` 写本地 `configs/llm.yaml`。base_url、模型 ID、价格由我确认，key 只放在环境变量 `DDA_LLM_API_KEY`。
2. 网关用真实配置，只开本机，cache 开启。对 1 道覆盖子集内的 dev 题，各跑一次 G1 和 G3（`ddagent run local`）。
3. **思考模式兼容性。** 如果服务端要求在多轮工具调用中回传 `reasoning_content`（DeepSeek 思考模式就是这样），当前 Runner 会报错。处理方法：
   - 查提供方官方文档，提出两个方案：
     1. 在 `agent/llm.py` 和 loop 中按文档回传 `reasoning_content`（与平台行为一致，倾向这个）；
     2. 用 `extra_body` 关闭思考。
   - 说明每个方案对费用和公平性的影响，等我选定。实现要配测试，日志中不记录 key。
4. 用实测的 token 和耗时估算全量试点费用：覆盖子集题数 × 组数 × 3 次重复。把估算报给我，等我批准预算上限。

## 六、阶段 D：G1 / G3 开发集试点

### D1. 计划
计划文件放在 `../prep/N05/exp_plan_pilot_dev.yaml`：
- `exp_id: pilot1126dev`，`split: dev`，`task_list: configs/event_split.json#dev_task_ids`；
- `groups: [G1, G3]`（加不加 G2 由我决定），`reps: 3`；
- `require_cache_warm: false`，`sessions: 1`；
- 交错顺序按 05 §3。

覆盖子集之外的 dev 题也照常运行，报告时分两层：覆盖子集和全部 dev。

### D2. 分步执行
1. 先完整跑第 1 次重复，出一份简报。基础设施中止率超过 10%、费用超出估算 30%，或出现系统性故障时，停下问我。
2. 第 1 次没问题，再跑第 2、3 次。

中断后用 `--resume` 恢复，规则按 05 §3。

### D3. 评测
1. 依次执行 `eval convert`、`eval official`（官方宽松评测）、`eval strict`（04 严格指标）。
2. 报告以下指标：
   - 每组准确率（官方和严格两种口径）、pass^3、字段级正确率；
   - G3 的 Guard 统计：拒收次数、按 E 码分布、`accepted_unverified` 数、修订次数；
   - 工具错误、基础设施中止、token、墙钟时间和 GPU 时间（注明缓存状态）。
3. 统计方法：
   - 配对 exact McNemar：G1 对 G3，分别按 pass^3 和第 1 次重复的严格正确性计算；
   - 按事件聚类的 bootstrap 95% CI：组间差，10,000 次重采样，记录种子。
4. 写明样本量小、检验力有限。结论措辞不得超出数据。

### D4. 产出
- `../prep/N05/report/`：CSV、2–3 张图（组间差带 CI、Guard 拦截构成）、逐题明细。
- `docs/27_dev_pilot_results.md`：一页中文摘要，可直接用于比赛材料。标题注明"开发集试点"，并写清局限：样本量、开发集性质、模型身份、工具面。
- 提交代码、文档和脱敏汇总。私有证据留在 `prep`。

## 七、阶段 E（可选，须我批准窗口）
把 A2 改好的 demo 系统提示词同步到 AgentArts 测试应用，再正式跑一次 Santa Rosa。验收标准：没有 E-05/E-12 拒收，中文口径正确，下载文件名正确。

流程全部按 N04 的规则执行：
- token 当天固定；换 token 必须重新保存绑定并部署；
- 改额度或版本后，确认新链接已生成再打开；
- 发送前 55 秒内要有控制台 list 预检；
- 关窗顺序为先隧道、后网关。

## 八、交付
- `docs/codex_reports/N05.md` 和 `../prep/N05/acceptance_n05.json`，内容包括：
  - 各阶段结果和我做出的每个决定；
  - 提示词哈希的变化；
  - 下载与切分证据；
  - 费用实际值与估算的对比；
  - 试点结果和局限。
- 同步更新 `docs/OPEN_QUESTIONS.md` 中 Q-001、Q-010 及数据缺件的状态。
