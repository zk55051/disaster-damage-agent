# N02 接续：临时 HTTPS 验证与坐标工具

2026-11-23，W / Windows / Python 3.11；基线 `4e7d3256f0351ec9ed74386614a6817d5e7f9878`，分支 `task/N02-agentarts-real-chain-preparation`。同目录唯一写入者，没有创建 worktree/对话/子代理，没有 merge/push。

## 交付

1. 已验证现有 Windows Caddy 模板及项目网关，完成可关闭的单服务临时 HTTPS 合成接入；关停后外侧502，本轮全部进程和两个回环端口关闭。实际 TLS/MCP/鉴权/路由/资源/传输/签名下载边界、官方便携程序来源和限制见 [22](../22_windows_public_entry.md)。没有修改 DNS、邮箱、系统服务、PATH、防火墙或 conda 环境。
2. 已实现 ras.sample_point、vec.pixel_to_world 到独立 `tool_contracts.coordinate_v2.overrides.example.yaml`，20工具。先写 [21](../21_coordinate_tools.md)，再接入 S0/P1/P4/P7/P8、Q1、FakeBridge 与固定原生 analysis stdio；没有另建业务接口。定位辅助输出不构成损毁统计答案来源。
3. 同步 README、01/02/03、19/20、OPEN_QUESTIONS 和接续提示词，历史批次与当前事实分开。N02仍未全部完成。

## 工具语义与兼容

`raster_source` 只接有实际栅格头的原始输入或成功 raster_mask；`pixel_index` 绑定栅格轴与边界，严格区分 int/bool/float。世界坐标要求真实 CRS/非奇异 affine。Q1 再核输入 SHA，按实际栅格独立校验每个波段 int 取值、索引回显、像素角点和 WGS84 经纬度；原版无CRS时返回 unknown 的结果不作为世界来源，合法零保留。

enforce 和 shadow 使用同一 Pre 规则；shadow 越界采样执行原版stub后按Q1失败，无CRS世界结果执行后由Q1/E-16拒绝。坐标/采样工具为 calc 且无 scalar_flow/scalar_quantities，G3 A2 不接受其值作为终端损毁统计证据；不凭字段名扩大面积/计数角色。

三个兼容函数体完整复制固定 DORA analysis.py，保留 Apache-2.0 出处；AST 与原版一致，36个既有兼容函数AST不变。新字段仅v2可用、默认省略，五份旧契约重建字节一致（8/15/15/16/18），13运行时Schema一致，26受保护文件不变；DORA仍固定 `0463254facde24302fa4fef360975f6d1f195eee` 且clean。

复用既有私有规划汇总复算：20工具的名称齐备覆盖仍57/239，不能宣称业务成功率上升。95%至少49工具/全部需求62、239分母保持。E1余七个analysis工具按19继续：centroid/clip/filter条件结果及可选参考栅格，随后表格/双产物，再道路类别与骨架依赖。

## 验证与修复

定向合成/固定CPU检查49项通过，覆盖原始影像/派生掩膜、投影/地理/无CRS、边界、严格整数、作用域/文件篡改、enforce/shadow、伪造返回、A2、幂等/恢复及真实analysis stdio持久化。随后补了“调用期间源文件变化”的回归。

首次完整回归为1905 passed、1 failed、2 deselected（107 warnings）。唯一失败是新配置未登记到 `test_config.EXAMPLES`；补入该清单后，新配置同时纳入统一加载和额外字段拒绝测试，保留原严格清单相等断言。此前定向测试的三处失败是探针错误地取排序首个OSM输入，已改为按明确pre-image句柄取源，原断言保持。代理探针的重复SSE409、30秒499及未注册edge的TLS失败均保留，见22及私有失败记录。

最终完整复跑 **1908 passed**，零失败/错误/跳过；原有2项GPU/真实条件按原标记未选中，107条警告。Ruff和git diff --check通过。本轮实现源码在复跑期间保持，所有缓存/TEMP/pytest输出在绝对工作区路径；项目命令使用 `D:/anaconda3/envs/ict/python.exe -B`，Ruff使用 `D:/anaconda3/envs/codex/python.exe -B`。没有新增依赖、快照放宽、测试跳过或DORA补丁。

私有证据：`prep/N02_public_entry_20261123/`。包含官方来源/校验、回环/HTTPS结果与有限启动器、最初失败和修复、契约/Schema重导出、兼容核验、full_initial/full日志和XML、参测文件SHA。临时公网URL和运行时秘密不写入仓库；日志中未发现本轮三项随机凭据或签名query。复跑命令形状（临时目录每次换新）：

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONPATH = '<仓库绝对路径>/third_party/DORA'
$env:TEMP = '<工作区绝对路径>/prep/<本轮>/temp'
$env:TMP = $env:TEMP
& 'D:/anaconda3/envs/ict/python.exe' -B -m pytest -m 'not gpu and not realdata and not network' --basetemp '<工作区内新目录>' -o cache_dir='<工作区内cache目录>' --junitxml '<工作区内报告.xml>' --tb=short -q
& 'D:/anaconda3/envs/codex/python.exe' -B -m ruff check src tests
git diff --check
```

## 外部条件与接续

原AgentArts“灾损核查-接入验证”已重新观察，明确显示登录会话过期；已具体请求用户重新登录，项目MCP/提示词/版本未改。未将原Echo或合成工作流当作项目接入。域名控制台浏览器连接两次超时，完整DNS整区记录未取得；不据此声称阿里云账号不可用，保留全部邮箱记录。

下一步是重新登录后在原草稿核配额并接入重新验证的地址/鉴权，采真实脱敏request/response/notes和可取得的Trace；等待期间继续余七个分析工具。临时JSON Streamable HTTP成功不证明持续SSE、恢复订阅、长耗时GPU或租户兼容。稳定域名/隧道、真实dev/事件与缺件、T16样例/真实适配、GPU五次/Linux/正式实验和Q008继续独立验收；不自行split/freeze、不伪造GSD/dev，不把本轮合成92.16m²当真实结果。
