# 12 W 本地网关与真实 dev 准备

更新：2026-11-23。实际结果见 [N02 报告](codex_reports/N02.md)。当前可先在本机继续；不以购买服务器或报名为前置。

最新授权和准备见 [20](20_n02_status_and_continuation.md)：用户已授权本机单服务HTTPS搭建，当前先验证回环代理再做可撤销的接入测试；N02完整交付仍未完成。常规防护对话收窄任务后已正常完成，部分防护/更新状态未知；代理/隧道未验收、公网未启动。不能因旧中止全面停工，也不能把后续授权或常规检查解释为正式公网验收通过。

E0/E1a 的独立 v2 和首批 CPU 标量验证见 [16](16_cpu_v2_contracts.md)：默认 v1 网关配置未切换；本节旧服务探测不自动代表 v2 或真实 dev 已启动。新增工具以合成任务/原版 calculate stdio 验证，没有重跑感知或发布公网服务。

**最新状态**：用户授权的数据核验、来源作用域 ID 和规划盘点修复已完成：515 题唯一且可解析，239 题合格。用户选择保留全部候选题/95% 目标并规划扩展工具，见 [15](15_tool_expansion_plan.md)与[最新报告](codex_reports/N02_trajectory_and_expansion.md)；当前生产仍为原 8 工具。完整发布数据缺 772 个影像/输入和 22 个多边形；239 题直接需要的范围为缺 330 个输入和 18 个评分多边形。未找到完整事件表，309 条候选归属、27 条未定未发布。第 2–3 节保留复现入口，不重复已完成核验；没有生成 dev/test 切分或冻结。

## 1. 已经能做什么

正式 `ddagent gateway serve` 已在 W 启动，使用原生 persistent Bridge：perception、analysis、calculate 均存活；`/healthz.ok=true`；MCP initialize/list_tools 的 11 个工具与当前配置一致。探测已结束，所有本次子进程均退出。本次没有建立任务会话、运行分割或调用 LLM/AgentArts。

本次私有目录为工作区 `prep/N02_20261123T094031Z/`。其中两张派生 RGB PNG 与固定 DORA `_rgb` 所取像素完全相同，保留原始 RGBA、SHA 映射、透明通道范围和暴露记录。`data_public` 按现有生成器构建并验证，只有 images/checkpoints 和隔离标记。它没有真实 dev 公开题目清单，不可直接运行 `run local`、`smoke perception` 或平台开发题。

`gateway.local.yaml` 仅改本地路径、日志与回环地址；profiles/group_profiles/budgets 和正式契约保持。`warmup=false`、`demo.enabled=false`，缓存为空。实际修复的是 ict 缺少 DORA 分发包：从固定 checkout 的只读归档构建 wheel，再以 `--no-deps --no-index` 安装 `dora-bench==1.1.0`；没有重装 torch 或改变其他包。

如需重新打开服务，在 W PowerShell 执行以下命令。启动会重新检查资源根并导入原生服务，但不触发模型预热；当前只是人工复现步骤，不必为了查看图片再次执行。

```powershell
Set-Location 'D:/OneDrive/桌面/比赛/ict/disaster-damage-agent'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
$env:DDA_AGENT_TOKEN = & 'D:/anaconda3/envs/ict/python.exe' -B -c 'import secrets; print(secrets.token_urlsafe(48))'
$env:DDA_ADMIN_TOKEN = & 'D:/anaconda3/envs/ict/python.exe' -B -c 'import secrets; print(secrets.token_urlsafe(48))'
$env:DDA_SIGNING_SECRET = & 'D:/anaconda3/envs/ict/python.exe' -B -c 'import secrets; print(secrets.token_urlsafe(48))'
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent gateway serve --config '../prep/N02_20261123T094031Z/gateway.local.yaml'
```

本次地址为 `http://127.0.0.1:56677`，以私有配置为准；若端口已被占用，只修改私有配置中的 port 和 public_base_url 为同一个空闲回环端口。另一个终端可用 `Invoke-RestMethod 'http://127.0.0.1:56677/healthz'` 检查；必须读 JSON 的 ok 与各子服务状态。结束时在服务终端按 Ctrl+C，等待 `Application shutdown complete`。

注意两个诊断边界：本机无凭据 admin/MCP 的实际响应为 **401**，这不等于公网反代验收所要求的 admin403；`/healthz.cuda=false` 来自 `app.py` 对 Bridge 缺失 `cuda_available` 属性的默认值，本次不能用它推断感知运行在 CPU。健康检查通过和 N01 的单次 GPU 预览分开记账。

## 2. 先复用现有数据核验，不重复下载

用户先答“没有 dev 清单”，随后要求再次查找。已核项目与已知目录：真实 `configs/paths.yaml`、event_split、preregistration 和公开 dev 目录均未找到。历史测试报告中的 dev/stage1 是合成夹具，不能移用。

工作区 `DORA/data` 已有 tasks/images/checkpoints 目录及 manifest。该 manifest 的 SHA-256 为 `7294dc9a338d3ab6b7fa1e27ee33c7d585febba2ef423168685b63e51546d256`，与固定 v1.1 清单一致，列出 817 个文件。用户授权后已检查实际文件哈希及任务 metadata，缺件汇总见本节开头。

以下官方只核验命令已在 W 执行，退出 1；保留供实际文件变动后复查，不必现在重跑：

```powershell
Set-Location 'D:/OneDrive/桌面/比赛/ict/disaster-damage-agent'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& 'D:/anaconda3/envs/ict/python.exe' -B third_party/DORA/scripts/prepare_data.py --data-dir '../DORA/data' --verify-only --no-checkpoints *> '../prep/N02_20261123T094031Z/verify_existing_data_user.log'
$LASTEXITCODE
```

`--verify-only` 不下载；会读取所选 tasks/images 的字节哈希。本轮已获用户明确读取授权并代执行，结果存于 `verify_existing_data_authorized.log/.json`，不是命令中的历史人工日志名。后续复查只回传汇总，不打印答案或轨迹。退出 0 仍须核 restricted 缺件说明；退出非零时保留日志，先定位缺件，不能直接启动整套下载。现有两张预览图与已核权重不需要再下载；运行时金标准隔离保持。

## 3. 公开清单的人工生成准备

已准备独立工作目录 `prep/N02_20261123T094031Z/evaluator_preparation`，包含校验通过的 `configs/paths.candidate.yaml` 和固定静态工具 Schema。这里的配置指向现有 `DORA/data`，其余输出均指向新的私有目录。授权后 inventory 曾因事件 override 缺失失败；尚未通过完整盘点，也未切分或冻结。

**事件、轨迹形状与输入缺件解决后，在该目录重做盘点**：

```powershell
Set-Location 'D:/OneDrive/桌面/比赛/ict/prep/N02_20261123T094031Z/evaluator_preparation'
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONUTF8='1'
& 'D:/anaconda3/envs/ict/python.exe' -B -m ddagent data inventory --paths-config configs/paths.candidate.yaml
```

成功标志：45 个事件核对通过、合格题非零、工具覆盖达标；人工只回传这些汇总与来源清单哈希。失败时保留产物并停在此处。`data inventory` 即使传另一个 paths-config，仍把草案白名单写到**当前目录**的 `configs/tool_whitelist.json`（`cli.py`）；因此不能直接在当前仓库根运行这一步覆盖现有契约。

切分前须记录已暴露的 Santa Rosa 原图与 N01 预测；不能为让它成为 dev 而移动事件、换种子、缩小选题或复制合成清单。具体暴露处理待评测成员按原协议确认，见 OPEN_QUESTIONS 的 N02 记录。后续 `data split --paths-config configs/paths.candidate.yaml`、`data public --split dev --paths-config configs/paths.candidate.yaml` 是已有入口，但**不属于本轮已执行结果，也不应在暴露处理明确前运行**。首次真实阶段登记、契约导出和正式 test 仍按原门槛进行，不在这个私有工作目录伪造正式冻结。

GSD、CRS 和具体拍摄时间不能从文件名或工具 docstring 填入。获得真实公开清单后，分别核对源图/派生图 SHA、模态、时相角色与真实元数据；若清单引用原图，不直接替换为 RGB 文件后冒用原 SHA。缺 GSD 的 `ras.area` 在 enforce profile 下应拒绝，不能用通用的 0.3 或 docstring 的 0.8 代填。

## 4. 不自购服务器的外部接入选项

本机继续开发和看图不需要额外主机。对于项目当前的 Streamable HTTP 方案，AgentArts 的[自定义 MCP 官方说明](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0136.html)要求外部服务可公网访问，不能直连本机回环或内网。已有学校服务也可作为部署目标，购买 ECS 不是唯一途径；当前方案仍要求受信 HTTPS 和隔离目录。

[AgentArts 托管 MCP](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_126.html)也是候选。官方[镜像指南](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_080.html)示例要求 arm64，而[运行时 API](https://support.huaweicloud.com/api-agentarts/CreateCoreRuntime.html)列出 arm64/x86_64；须以当前租户可用能力为准。公开[规格说明](https://support.huaweicloud.com/api-agentarts/ListCoreRuntimeSpecs.html)描述默认 2U8G 的 CPU/内存组合，不能由此推断有 NVIDIA/CUDA GPU。存储可配置但须验证项目的原子移动、锁、持久性和空间检查，见[存储说明](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_124.html)。[运行时会话隔离](https://support.huaweicloud.com/highcode-agentarts/agentarts_10_119.html)还需要核对 admin 建会话、MCP 调用与证据页能否到达同一状态。这些都是适配待验证项，不是已经可直接部署的结论。

托管不代表免费：[计费说明](https://support.huaweicloud.com/price-agentarts/agentarts_08_0003.html)包含运行时 CPU/内存 CU 和超额按需费用。当前会话未取得租户可用规格、存储/网络权限与余额证据；可用浏览器清单没有已认证 Edge/租户标签，不能用公开文档代替租户核验。本轮不创建运行时、镜像仓库、委托或收费资源。资源需求说明见 [13](13_shared_host_request.md)。

只有 HTTPS CPU 主机时，也只能继续**核验**缓存演示：当前 `cache.enabled` 表示优先查缓存，miss 仍会调用原生感知；不存在已配置的通用“只读缓存且 miss 拒绝”开关。真正命中须有项目生成的 receipt、输入/权重/工具/补丁身份、可重验文件 SHA，并按 Q1–Q5 注册本会话产物。现在缓存条目为 0，N01 的 PNG 不是项目缓存。没有这些证据时不能承诺 CPU 主机即可演示，更不能宣传平台实时识别。

## 5. 许可与平台样例

固定 revision 的完整 `LICENSE.md` 已保存到独立素材 `source_metadata/licenses/LICENSE.md`，来源/UTC/SHA 在 N02 私有证据中。DINOv3 发布文件普通 HTTPS 请求返回 401，已知本地发布路径也不存在，不能以源码内另一份许可替代。需要时请用户在已获授权的浏览器打开[固定版本 DINOv3 许可](https://huggingface.co/datasets/Kingdrone-Junjue/DORA/blob/76897d47cc2e2baa46b7657ad9c707e21ff707d6/checkpoints/LICENSE_DINOv3.md)，正常下载到 `source_metadata/licenses/checkpoints/LICENSE_DINOv3.md`。预期 7503 字节，SHA-256 `25d122eb8f5b880fd23c736fb6ea8018ee45c12237e00b8a86d14c653904999e`；不能通过安全警告或门控绕行获取。

真实脱敏 request/response/notes 尚未到齐，Trace 也未取得。按 [08 §8](08_runbook.md#8-agentarts-人工采样与演示清单)在具备真实 dev、HTTPS 与项目工具链后采样，才补 T16 剩余实现；不运行占位 probe/batch，不拿平台合成工作流或本次服务列表冒充真实影像链。
