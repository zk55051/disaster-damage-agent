# N02 E1c 图表工具与公网准备

2026-11-23，W。从 0e6912987aef4c72cd04488e474c41178a925738 接续。用户要求继续实现、完整与安全验证后由本机提供公网服务，再搭建华为平台；另明确要求 GPT-6 Astra/xhigh 新对话做防御检查。实现和下一步见 [18](../18_chart_and_public_preparation.md)。

## 本批执行

- 接入 tool.chart_data；独立 chart_v2 样例为 16 工具。ListOrDictStrAny/Optional 类型、声明字段路径/模板、精确回显、Q1 空/错误/非有限结果、FakeBridge 和原版 stdio均覆盖。图表数字不自动满足 A2；默认 8 工具与旧 v2 样例保留。
- 复制函数和 3 个 helper 附固定源码/Apache-2.0 出处，AST 一致。生成过程中曾误匹配源码行号前缀，已从本轮已知 HEAD 基线重建并验证原有 30 个函数 AST 完全不变；没有写入或修改 DORA。复制类型注解保留明确 Ruff 例外，未跳过测试。
- 第一次定向 118 passed、1 failed：测试错误地将输入字符串“NaN”当成非法 JSON；已改为严格 JSON parse_constant 验证无裸非有限 token，并验证原始输入字符串/raw_output=null 均持久化。随后包含既有鉴权、证据与日志相关测试的定向 **158 passed**；安全对话曾在导入开发中模块时遇到临时缺失别名，其 17 passed/1 setup error 不是完整安全验收，该导入已修复，相关测试已重跑。
- 复用已有私有规划账本：16 工具覆盖 47/239 名称需求，旧 15/8 工具分别复核为 45/18；未执行真实题。初次覆盖汇总误把竖线分隔的工具字符串当成集合，已按原审计格式解析并用两个旧计数交叉验证，最终仅保留修正汇总。
- 新开用户指定的安全对话，未创建 worktree、子代理或其他任务。其执行被平台安全机制中止；只保留部分证据，未绕过重试，不宣称通过。
- 查询用户域名 NS，没有修改任何 DNS。准备 Windows 回环 Caddy 模板，但本机没有相应命令，尚未进行语法适配/启动/公网验证。无隧道、端口转发、付费资源、系统安全设置变更或重启。
- 通过 computer-use 在已登录 Edge 中定位原草稿、合成工作流和 MCP 表单，全部取消未提交表单；既有 Echo 服务只记为独立测试。保留标签页操作首次遭自动审批拒绝，说明原因并在用户明确同意后才执行保留。无安装 MCP、提交版本、密钥传输或新增模型调用。

用户后续询问 Google Pro GPU，已依当前 Google 官方资料解释 200 CCU 及资格/资源限制；没有代查私人账号或消耗云端 GPU。原意停用；不安装依赖、不下载权重/数据、不运行 GPU、不改 runtime prompts/profiles/budgets、13 Schema 或真实登记。

## 验收

W 完整离线与固定 DORA CPU 回归 **1814 passed、2 deselected、100 warnings，1105.25 秒**，退出 0；筛选为 not gpu and not realdata and not network，不以此替代 GPU、真实题或公网测试。最终 Ruff、diff、UTF-8/LF/本地链接、源代码哈希、旧 8/15 工具契约重建字节、13 Schema 与固定 DORA 检查一并保留在 final_checks.json/compatibility_final.json。

私有目录为 prep/N02_chart_v2_20261123，包含 targeted*.log/.xml、full.log/.xml、独立 contracts/、覆盖、域名与安全门槛摘要及最终检查。安全对话原始证据另存 prep/N02_security_audit_20261123，不提交其中主机身份、规则详情或账号标识。

## 当前边界

项目未完整，95% 目标未达到；真实 dev、事件/缺件、11 个空间工具及后续阶段、主机升级/防护复核、代理语法与连接/限流、隧道及平台配额仍待推进。仅暂停不满足条件的公网与正式平台接入，继续不依赖这些输入的项目实现；不能保证绝对不会被攻击。
