# N02 AgentArts 项目MCP合成接入

后续状态：原应用已正式部署，已发布网页的云内合成统计隔离版实际响应成功；项目 MCP 的已发布业务链仍未通过。网页额度已设0、本机入口已关闭；最新状态见[正式部署与网页验证](N02_agentarts_published_validation.md)。下文保留此前草稿预览的历史证据。

2026-11-24 UTC（美国东部11月23日至24日），W / Windows；实现基线 `7383ec023db8781f3bff16b8e4b1f59a98de6419`，分支 `task/N02-agentarts-real-chain-preparation`。本轮未改实现、实验协议或环境，未merge/push。用户另明确要求新开 `gpt-6-astra` / `xhigh` 对话观察本次入口可疑活动，已创建；它只读观察、不并行写仓库，没有子代理或worktree。

## 实际结果

原「灾损核查-接入验证」草稿已安装 `DORA-Guarded-合成接入验证` 并添加全部24工具（20 DORA＋4网关）。平台显示部署成功；临时HTTPS入口的系统CA/TLSv1.3、health、MCP精确列表和admin403也实际通过。此前自动审批曾阻止短期凭据传输；用户明确批准指定凭据进入该原草稿并安装后，已完成该步骤，不再等待授权。

提示词先保存私有备份，再加入项目task_open、句柄、工具实际结果、证据与提交要求；明确FakeBridge、失败不得猜测和需人工复核。原Echo与二值掩膜工作流保留；本次验证明确走项目MCP。没有改仓库runtime prompts、提交平台版本或发布渠道。

平台预览显示“运行成功19.16s”，网关账本独立确认下列四次调用均为SUCCEEDED：

|顺序|工具|实际结果|
|---|---|---|
|1|task_open|合成任务会话建立；公开answer_fields为area，GSD为0.3 m|
|2|seg_building_damage|FakeBridge合成分割，输出句柄 `@s1.mask_path`|
|3|ras_area|类别[3]，1024像元，估算面积92.16 m²|
|4|task_submit_answer|answer.area=92.16，evidence.area=`@s2.area_m2`，verdict=accepted|

这是实际AgentArts→公网→项目Guard/账本链。感知为合成FakeBridge，不是实际影像推理，面积不用于真实评估。该租户本次24工具发现、附加和调用成功，未验证49/62工具目标、平台最大配额、全部工具业务语义或真实长耗时推理。

## 关停与凭据

本轮临时入口最长1800秒；测试完成后主动写停止哨兵。05:04:13Z关停核验：1个会话已closed；cloudflared撤销后外侧health=502；127.0.0.1的56677/56678均关闭；持有句柄的三个子进程退出，主动终止码为1。应用/代理/隧道日志未包含本轮三项明文凭据。

随机Bearer无admin权限，明文只在本轮进程环境/内存与获用户批准的平台鉴权配置；磁盘交接只保存RSA-OAEP密文。入口进程退出后该本次入口/凭据不再可用。草稿中的服务配置仍保留但离线，下次使用需在新窗口验证并更新URL/凭据。没有改DNS/邮箱、系统服务、防火墙或conda环境；没有新开付费服务。

## 验证和未完成项

本轮以实际平台UI成功结果、网关四条调用账本及accepted提交交叉核验；同时复核关停文件。没有实现变更，保留上批1908 passed的完整离线/固定DORA CPU证据，不重复完整回归。文档链接、diff、受保护文件与固定DORA状态在本轮单独核验。

独立安全观察对话已结束：35次网关请求与已知流程相符，未发现实质可疑信号；本轮时间范围的Defender检测/处置事件查询无匹配。它另核端口无监听、Caddy/隧道/公开网关进程退出。Caddy访问日志为空，代理层被拒请求及真实远端身份不可见；实时防护状态查询权限不足。结论仅覆盖有限日志和状态，不能保证整机无入侵。下次开放前补足脱敏代理访问日志、提前启动观察，发现实质可疑情况及时提示用户；本轮没有创建长期自动化。

打开平台Trace面板后读取超时，浏览器扩展连接丢失；恢复时电脑工具因无法核验当前网址而停止，未继续UI输入。因此未取得完整Trace，也未取得T16正式已发布API的request/response/notes。UI输出与网关MCP记录不能冒充该API样例，不运行占位probe/batch代采样。

N02仍未全部完成：余七个analysis工具、名称覆盖57/239到至少49工具的扩展路线、真实dev/事件/缺件与许可、稳定入口、真实影像/GPU五次/Linux、正式API适配与正式实验分别继续验收。Q008 gate保持，不自行split/freeze，不伪造GSD/dev。本轮安全观察只能报告可观察信号，不能作为整机无入侵证明。

私有证据目录：工作区 `prep/N02_agentarts_install_20261123/`，包含 `check_public.json`、`platform_progress.json`、`platform_chain_result.json`、`platform_chain_success.jpg`、运行账本和 `shutdown.json` / `sessions_closed.json` / `revocation.json`。精确临时域名、签名query和凭据不进入仓库报告。

私有安全观察：`prep/N02_agentarts_security_observe_20261124/security_brief.md`、`observations.json`、`windows_observation.json`。
