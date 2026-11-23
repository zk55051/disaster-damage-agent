# 11 真实影像接入准备与新对话交接

更新日期：2026-11-23（用户本地日期）。用户要求继续执行或指导操作，并新开 GPT-6.1 / xhigh 对话。执行模型固定为 `gpt-6.1-sol`，本文件只安排 N02 接入准备，不修改原 T00–T18 规格或正式实验门槛。

**本轮接续更新**：用户再次明确要求新开 GPT-6.1 Sol/xhigh，最新任务与完成矩阵见 [20](20_n02_status_and_continuation.md)及[N02 接续提示词](../prompts/codex/N02_continuation.md)。下文为最初N01→N02交接及早期执行历史，不再用其旧基线、禁止本机中继或“不再新开”覆盖后续用户授权。N02尚未全部完成；新对话按派发的最新提交接手，同目录只保留一位仓库写入者。

接手后的最新状态见 [N02](codex_reports/N02.md)及[身份修复报告](codex_reports/N02_identity_repair.md)：本地网关启动已核，用户授权的数据检查已执行，来源作用域 ID 修复已实施。未找到完整事件表，候选映射仍待核，正式 dev/平台影像链未完成。下文接手清单保留为当时交接记录，不需要重新开对话或重复安装/预览。

## 1. 已完成与未完成

|事项|当前事实|不可据此推断|
|---|---|---|
|AgentArts 试用|`灾损核查-接入验证` 草稿调用私有 `灾损核查-样例统计试用` / `synthetic-preview-v3`，合成统计及缺参反馈通过|不是项目 MCP、真实影像推理或已发布项目 API|
|本地环境|ict Python 3.11.18；torch 2.11.0+cu128、torchvision 0.26.0+cu128；固定 DORA lock 161 个适用条目匹配；CUDA/NMS 通过|不是 Linux、云 GPU 或五次感知验收|
|回归|安装后 1681 passed（1587 默认 + 94 DORA CPU），Ruff 通过|不是新增代码的测试结果或真实数据精度|
|真实预览|两张 1024×1024 RGBA 原图与权重核验；原版 FP32 / 518 / batch=2 单次成功，16.288 秒；掩膜与叠加图已交付|不报告精度、平方米或精确建筑栋数；不宣称平台实时识别|
|外部资源|用户无华为云服务器，先试效果再决定报名，尽量不花钱|未知学校资源、域名、云券与账户剩余额度；已有 DeepSeek API 也不等于调用免费|

完整证据与历史见 [N01 §12–13](codex_reports/N01.md)。首轮“缺 torch”“等待两张 PNG”已被后续证据更新，不重复安装/下载。`readiness.json` 的总体 `real_environment_ready=false` 保持合理。

## 2. 新对话首先执行的工作

1. **接手核验**：核派发消息的 HEAD、工作区和固定 DORA 状态；读取项目 AGENTS、00 红线、01、相关 02/03/06/08、09/10、OPEN_QUESTIONS 和 T16 报告。若发现别人新增的改动，保留并报告，不 reset。旧对话交接后不再同时写仓库。
2. **真实输入兼容性核查**：仅使用下方已授权独立素材和本次预览结果；核项目影像读取、三波段/模态规则、InputRecord/任务上下文和元数据要求。形成“已满足、可由已有证据生成、必须询问”的逐项清单。原图 RGBA 与 DORA `_rgb` 取前三通道的事实分别记录；不伪造 bands、GSD、CRS、时相或 dev 身份。若派生 RGB 输入符合现有契约，先写明派生方式、原图与派生 SHA 映射和预览暴露范围；若规格有歧义，登记具体冲突后问用户。不得直接修改冻结契约或原图。
3. **补齐资料**：从官方固定 revision 合法获取完整许可文本，记录来源、时间及 SHA，存私有素材元数据目录。不能取得时记录具体缺件及准确的人用步骤；不绕过授权/浏览器拦截，不用源码中的另一份许可冒充发布文件。用户无需再次下载两张 PNG 或权重。
4. **资源确认**：只询问学校/队伍是否可借服务器及受信 HTTPS 域名，回答可为“有 / 没有 / 不清楚”，不索要 IP、账号或密钥。等待时继续第 2–3 步。只有费用或部署范围需要新增决定时再提出具体问题；不重复问报名状态、是否已有华为云机器或 DeepSeek key。
5. **执行可行的下一段**：输入契约与隔离条件明确后，优先通过现有入口做 W 回环网关的最小真实演练，保留失败与证据；不要另外搭一套绕过项目 guard 的 API。若真实样例无法满足冻结契约，先完成诊断和待选方案，继续其他准备，不把合成演练补记成真实接入。无新代码/环境变化不重复全量测试，也不为再次展示重跑相同原版预览。

## 3. 外部资源确定后如何推进

|可用条件|下一动作|完成标志|
|---|---|---|
|已有可用 GPU 主机及受信 HTTPS|核实际 GPU/驱动/运行环境和当前平台接入要求，再依 06/08 部署项目网关与接入 AgentArts|实际 check-public 通过，平台工具调用对应本次网关记录、回执和产物|
|只有可用 HTTPS CPU 主机|评估 00 §4.2 允许的只读感知缓存路径；先核项目缓存格式、来源和所需工具运行环境|实际缓存命中证据、公开标注缓存条件；当前单个 PNG 不直接冒充项目缓存|
|没有服务器/域名|完成 W 本地准备和一页资源需求说明，由用户转交学校/队伍；不代发消息|用户知道需要什么、成功标志与下一步；外部链保持未完成|

不自费购买，不假定平台沙箱能安装 DORA/torch。最初未开放本机公网的范围已由用户后续授权更新：按20先做回环代理及单服务HTTPS验证，保留鉴权、最小路由和关停措施，不能把旧授权边界当作当前拒绝理由。涉及当前产品能力、额度、网络和部署建议时查官方资料与租户实际状态，不把旧引用当现状。可用资源缺失不以报名审核来阻塞本地原型。

平台真实样例采集遵循 [样例说明](agentarts_api_sample/README.md) 和 08：先用已实现的 admin/prompt 路径采 request、response、notes，Trace 可选。API 传输样例与真实工具链证据分别标记。样例到齐才完成 T16 probe/batch/resume/fallback；不要调用仍占位的 CLI 获取它自身需要的样例。上线或费用边界不明时，先完成可审阅的配置与方案，再问具体决定。

## 4. 复用路径与基线

- 工作区：`D:/OneDrive/桌面/比赛/ict`；仓库：其下 `disaster-damage-agent`。
- 交接前 HEAD：`2a5a7bbd4c907a0ec535b567ce4a04f5eadd4ab3`，分支 `task/N01-real-environment-readiness`；本轮文档提交以派发消息为准。
- 固定 DORA：`third_party/DORA`，`0463254facde24302fa4fef360975f6d1f195eee`。
- 素材根：`../preview_assets/dora_v1_1_santa_rosa_demo`；只有影像、权重与来源元数据，无任务/标签/gold。数据 revision：`76897d47cc2e2baa46b7657ad9c707e21ff707d6`。
- 输入：素材根 `images/xbd_agent_benchv1/pre/santa_rosa_wildfire_00000006_pre.png` 和 `images/xbd_agent_benchv1/post/santa_rosa_wildfire_00000006_post.png`。权重在素材根 `checkpoints/seg_building_damage.safetensors`，是已核原件硬链接。
- 私有证据根：`../prep/N01_20261123T025800Z`；重点读 `minimal_real_assets.json`、`torch_install_verification.json`、`post_install_regression.json`、`real_preview_repository_final.json` 的必要字段，不照搬其中历史 next_action。
- 真实预览：证据根 `real_preview_20261123T091709Z/result.json`、`process.json`、`preview.png`。允许读取这些独立预览结果，不扩大到正式真实结果。
- 现成一次性入口：证据根 `run_minimal_real_preview.py`；`prepare_minimal_real_assets.py` 是下载初期失败脚本，不用于重新准备已齐素材。

所有项目命令、测试、fixtures、复现用 `D:/anaconda3/envs/ict/python.exe`；Ruff 用 `D:/anaconda3/envs/codex/python.exe`。设置 `PYTHONDONTWRITEBYTECODE=1` 和 `PYTHONUTF8=1`。不新建 venv，不重建环境；无新的依赖缺口就不再安装。

## 5. 保持的边界与交付

不启用原意，不创建子代理，不 merge/push。固定 DORA 只读；Schema、Observation、错误码、runtime prompts、profiles/budgets、旧预登记保持。Q005/Q006/Q007 已定；Q008 未定，正式 test R-ref gate 保留，“继续”不构成规则选择。

不读/打印 `data_full/tasks`、`gold_root`、`public_tasks/test` 或历史正式真实结果。独立样例不冒称冻结 dev；正式实验前记录已暴露的影像/预测范围，按原协议处理，不自行选择 split。图像、权重、产物、真实配置与秘密不提交 Git。

浏览器登录/标签状态重新观察；若恢复之前的 CUA 会话先读取工具文档。原生窗口控制曾因 URL 校验中止，不能重试绕过；现在下载已完成，没有继续操作下载页的必要。凭据只在用户本地配置，不读取/打印浏览器 cookie、key 或签名下载 URL。

新对话交付 `docs/codex_reports/N02.md` 与独立 `../prep/N02_<UTC>/` 证据，更新 09/10/OPEN_QUESTIONS。报告分列实际执行、未执行及原因；只给用户当前最有价值的 1–3 步。纯资料/文档核事实、链接、敏感信息及 diff；有实现改动才按影响运行必要测试并满足仓库检查。不能把 N02 接入准备完成写成 T16 全完成、N03 验收或正式实验完成。

## 6. 本对话已接手后的状态（2026-11-23）

已从派发提交 `0f46f49c74ef956d246f736b739a52853f1341a0` 接手并建立 N02 分支。结果见 [N02 报告](codex_reports/N02.md)；后续操作看 [12](12_local_gateway_preparation.md)，不再新开对话或重复接手。

- 原图保持；派生 RGB 与固定 `_rgb` 逐像素一致，隔离资源根已验证。没有伪造 dev、GSD、CRS 或时间，也没有重新运行相同预览。
- 正式 CLI 首次因缺 dora-bench 失败；从只读固定源码归档离线构建并仅安装该包后，三个原生服务、health、MCP 精确列表通过，探测结束且无子进程残留；没有真实任务/LLM/AgentArts 调用。健康结果中的 cuda=false 是当前 Bridge 未提供遥测属性的默认值，不当作 CPU 推理验收。
- LICENSE.md 完整发布文本已保存；DINOv3 单独发布文件正常访问 401，未用源码内许可冒充。现有两图与权重不需重下。
- 用户先答没有 dev，随后要求再查。当前仓库/已知目录未找到真实 dev 清单，但发现现有 DORA/data 的 manifest 与固定 v1.1 一致；实际文件完整性未知。只读了目录存在性和发布清单，没有读原始任务。独立人工盘点目录已经备好，未执行 split/freeze；预览暴露处理仍待明确。
- 用户问“必须要服务器吗”，尚未回答学校资源可用性。已核官方远程与托管 MCP 两种形态；租户能力、费用和部署兼容性未证实，不采购或发布。资源说明可由用户转交，Codex 未代发。

新证据位于 `../prep/N02_20261123T094031Z/`。新增包后的 53 项定向及 94 项 DORA CPU 检查通过；未重复整套 1681 回归。Q005–Q007、Q008 gate 和 T16 样例要求保持，真实接入工作继续留在当前对话。
