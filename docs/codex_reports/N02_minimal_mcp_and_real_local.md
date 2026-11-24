# N02 最小 MCP 发布诊断与真实本地链

2026-11-24，W。交接基线 `6dd39bc`。本报告持续补充实际结果，不代表完整品已交付。

## 正式发布诊断

用户明确批准恢复四工具、更新同一运行时/租户网页和重生成链接。原 MCP 资产24工具保留，原云内统计工作流保留；同一 DeepSeek、IAM 认证、关闭的 LTS/AOM/APM/AI Defender 设置保持。

|诊断版本|应用工具绑定|实际正式网页纯文字响应|
|---|---|---|
|minimal4_mcp_20261124|task_open、seg_building_damage、ras_area、task_submit_answer|Plugin parameter validation failed|
|single_open_mcp_20261124|仅 task_open|同一错误|

两版均实际部署成功、同步网页版本并重新生成链接。工具选择面板确认4/24与1/24；资产详情的 task_open 调试表单仅显示必填 task_id/string，未运行已离线工具。应用 MCP 参数配置面板显示“暂无数据”，不能据此声称底层工具无 Schema。

结果证明缩减应用绑定数量本身未解决故障；不能将20工具线索认定为唯一根因，也不能断定某个嵌套字段非法。服务级元数据/已离线入口与正式运行时适配仍需分别排查。没有业务 CallToolRequest/accepted/Trace，不把纯文字失败写成正式 MCP 闭环。

本批未开启本机公网、未重试 Quick Tunnel。最后部署为 single_open_mcp_20261124；网页额度已恢复0、仍限当前租户，渠道仍标已发布。原24工具资产和历史隔离/四工具版本保留。初次加入工具被自动审批拒绝，理由是未识别改变隔离配置的具体授权；用户随后明确批准，才继续配置。私有 UI/配置证据位于 `prep/N02_minimal_mcp_20261124/`，租户标识、链接与签名不进入本报告。

后续只读排查曾因Edge控制台会话关闭受阻，用户重新打开已登录控制台后已恢复。实际服务编辑表单为HTTP，JSON结构mcpServers→example-sse→url，仍指此前已关闭的临时地址；鉴权选API Key/Header/Authorization，值遮蔽。未揭示/改变密钥，没有保存或重新安装，编辑已取消；脱敏证据为service_config_shape.json。旧地址需要下次受控在线对照时更新，尚不能用它解释全部英文报错。已复查[官方故障表](https://support.huaweicloud.com/lowcode-agentarts/agentarts_05_0228.html)，域名解析、失效认证和metadata失败分别有条目；没有取得对应本次的实际错误码，不宣称根因已定位。未提取cookie或调用隐藏API。

## 用户批准的真实本地开发演示

用户在本执行对话批准将已预览 Santa Rosa 火灾事件用于开发与产品演示，登记原图/预测暴露。基于此前核验的公开输入元数据手工创建独立开发演示清单，不读取原题正文、答案、金标准或test，不生成正式split/预登记。此前Nepal历史参考暴露记录保留；完整事件表与正式研究切分仍未完成。

复用已核原图和RGB派生的SHA、光学建筑权重、原版固定DORA及既有项目网关，未重新下载或改环境。输入为1024×1024 RGB PNG、无CRS；GSD采用此前固定v1.1公开输入元数据的声明0.8m，未经独立测量，不能把工具描述中的默认分辨率当来源。

原生持久服务、关闭感知缓存、串行5次，每次执行分割→面积→矢量化→连通统计→Answer-Guard提交。五次掩膜SHA均为 `b023c8e8b40ba9ff850aebd276b2cf2d7e8afb99e23ee80775e2e49c60590769`，五次均accepted；值域/尺寸、证据页及全部产物/叠加下载逐次核对通过。类别3为24,776像元，估算面积15,856.64m²，损毁连通区域18个，不是精确建筑栋数。

首轮全链29.25秒，后四轮5.28–6.25秒；感知冷启动22.484秒，热调用3.938–4.890秒。五次峰值显存为空，诊断为pynvml未安装；没有安装依赖或把空值当达标。因此尚不将原阶段1的全部资源门槛标为通过。环境快照确认RTX4060 Laptop/CUDA12.8。没有模型准确率/金标准评分、LLM、AgentArts真实影像、Linux或三道真实平台题验收。

五次会话均closed，三个原生服务PID均清理；没有监听或公网。私有清单、暴露登记、回执、replay与下载核对位于 `prep/N02_real_product_20261124/`。运行脚本只使用已批准公开素材；首轮配置客户端枚举错误在建立会话前被拒，修正为现有local_runner后重新执行，初始错误日志保留。

另为补本机资源证据，复用已安装的nvidia-smi做独立批次的整卡采样，未改conda、依赖、旧monitor或回执。新五次完整链均accepted且同一掩膜；每次感知调用采样峰值依次3378/3363/3362/3332/3311 MiB（整卡总量8188 MiB），最高约3.30 GiB。请求100ms轮询，单次收54–277样本，最大观测间隔0.422–0.562秒；只能称离散采样峰值，不能保证捕获瞬时峰值，也不是进程独占用量。此时离线CPU回归并行运行，感知墙钟首轮28.28秒、后四轮5.45–6.38秒仅属该批环境记录。五份原生NVML指标仍null，未回填；本机8GiB不能替代原规格16GiB门槛。

补充批次首轮私有脚本误用未支持的close reason，在accepted后收尾失败；已改用现有done并另开新批次完成五次，失败目录保留并按既有恢复逻辑记infra_aborted，calls/submits哈希不变。成功五次均closed，三个原生服务PID为null，nvidia-smi采样进程已退出。私有结果为 `prep/N02_real_product_20261124/resource_audit2/`，失败为同级 `resource_audit/`。本批始终没有本机公网。

## 真实证据页

新增灾前/灾后RGB展示副本，最长边1024；分析输入及原网格保持。生成前核输入SHA，生成后登记展示文件SHA，下载仍须会话签名与文件哈希通过。页面列元数据声明的像元尺寸和文件CRS，明确声明不是独立测量；既有证据字段、工具链、Guard事件、产物回执和DINOv3署名保留。通用产品字段存在数值时显示中文结论，本次为18个连通区域、15,856.64m²。

从首个已关闭真实会话创建单独的展示重建副本，没有重新推理或写回原账本。实际ASGI HTTP核两期影像、叠加及两份产物共5项下载均200；在Edge实际显示并确认三张图加载。窄屏发现网格溢出后修复，复验CSS有效宽260时内容宽250，无横向溢出；恢复浏览器视口并关闭预览标签。原calls/submits/replay和旧evidence/index/bundle的SHA前后相同。仅回环56679的只读证据服务已退出，没有开放MCP/admin或公网。私有重建、离线页、检查与截图在 `prep/N02_real_product_20261124/evidence_preview_v3/`；旧副本/失败截图保留。

## 工具批次

独立23工具vector_analysis_v2及43项定向/原生CPU测试已通过；23工具名称齐备覆盖69/239，原20工具57/239复算一致，非业务成功率。语义见[24](../24_vector_analysis_tools.md)。首轮测试发现原版filter_by_area在全筛空后向空DataFrame赋完整pixel_size_m Series，会生成null geometry占位要素；当前Q2拒绝并不签回执，不改DORA、不伪造合法空。合法空输入回显与clip三种null分支另行通过。该原版边界须保留到后续补丁/实际范围验收。

初次完整离线/固定DORA CPU回归为1950 passed、1 failed、2 deselected：新增示例未登记在test_config清单。已补清单，未放宽断言。工具/配置/证据定向79项通过；后续对三张图逐项补签名与篡改拒绝，证据2项通过。一次定向启动因相对pytest缓存路径校验被阻止，改为绝对工作区路径，原日志保留。完整第二次运行在视觉修正后终止并保留日志，不将中止运行当通过。

最终W完整离线/固定DORA CPU回归为 **1953 passed、2 deselected、123 warnings，1820.87秒**（full3.log/xml）。命令为ict解释器-B -m pytest -o addopts='' -q -m 'not gpu and not realdata and not network'，basetemp/cache/JUnit均用工作区绝对路径。排除的是GPU/真实数据/外网标记，固定DORA CPU纳入；没有Linux、平台或正式数据评分。Ruff check src tests和git diff --check均通过。

独立核对六份旧契约：在新进程加载HEAD的原schema代码重新导出，再与当前代码导出逐字节比较，全部一致。13个核心Schema重新导出与docs/schemas逐字节一致；固定DORA仍为0463254且clean，runtime prompts、原登记、gateway示例预算无diff。当前Ruff和git diff --check通过，证据见 `prep/N02_vector_analysis_20261124/invariants.json`。未新增依赖、快照或生产HTTP入口。

## 尚未完成

正式项目链和平台真实影像、IAM实际样例/Trace、可信资源峰值与原规格16GiB环境、其他analysis/49→62工具、完整事件/缺件、公平实验与使用包继续独立推进。Q008保持；当前结果不表示N02/T16/N03或完整品完成。

用户追加AutoDL可作为本机GPU确实不够时的后备，要求先消除可验证问题、避免浪费。目前本机两批五次均通过，没有OOM，平台参数错误尚无显存不足证据，不启动租赁。未来确需租用时先形成机型/环境、费用上限、短测验收及停止条件的具体方案，用户确认后才产生费用；新主机实际驱动兼容性仍需实测，不能承诺绝对零风险。
