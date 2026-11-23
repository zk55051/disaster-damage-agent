# N02 E1d 像元与最大多边形统计

2026-11-23，W。从 d2d17f8ea5e94db5b7da7576d337a03b0ca1f13d 接续。用户此前要求继续规划与执行并在项目完整后进行本机公网接入；本批推进独立空间统计契约和剩余 analysis 源码检查，设计见 [19](../19_spatial_statistics.md)。

## 实现与边界

新增独立 spatial_stats_v2 样例，18 工具；原契约与配置不覆盖。ras.count_pixels 复用 P4/P5；vec.max_polygon 暂仅接受派生矢量，像素 frame 启用有来源的 GSD 要求，topk 用严格 int/P8；空结果和 nullable 像元元数据分开验证。两个原版计算函数保留完整 AST，计数的缺文件异常差异只在 FakeBridge 适配。13 个 Record/Observation、runtime prompts/profiles/budgets、固定 DORA 与真实登记均保持。

首次命令在测试收集前因 pytest 相对 cache_dir 被拒，改用绝对路径。随后定向 63 passed/5 failed：一次真实读图异常类型差异已修复；其余是测试对 failed Observation、原版缺矢量空分支及不存在的 ToolCallRecord.server/pid 字段的错误假设，已按固定源码和既有 Schema 修正，并改查原生 Bridge 的实际进程。新增 GSD/source 限制是源码核查后的实现修复，没有为通过测试删除安全断言或放宽旧例外。

补充已授权的域名邮箱只读快照；可登录阿里云/万网属于用户报告，尚未代核控制台。腾讯云账号暂时不可登录，不据此推断服务器或 GPU。没有改 DNS、安装隧道或 MCP、提交平台版本、调用模型或云 GPU。

## 验证

定向验证最后 **78 passed、4 warnings，27.88 秒**；前一次 76 passed/2 failed 仍是 failed Observation 中 result=null 的测试预期错误，按现有 observation_error 和 Schema 校正。W 完整离线/固定 DORA CPU 回归 **1856 passed、2 deselected、103 warnings，980.62 秒，退出 0**；筛选 not gpu and not realdata and not network，不代表真实题/GPU/公网验收。独立契约已实际导出并复核名称覆盖 57/239，同时交叉验证上一批 47/239，未读真实题正文。

最终 Ruff、diff、UTF-8/LF/链接、受保护文件和固定 DORA 检查保存于 final_checks.json/compatibility_final.json。旧 8/15/16 工具契约重建字节与 13 个运行时 Schema 保持；既有 34 个兼容函数完整 AST 不变，12 个参与回归的源文件/测试/样例哈希保持。测试进程退出与后续私有就绪快照单独留证，不将真实环境状态改成 ready。

私有证据为 prep/N02_spatial_stats_20261123；邮箱 DNS 快照位于上一批私有目录，不提交真实域名、邮件服务或账号标识。

## 继续执行

剩余九个 analysis 工具按 19 的参数/坐标、条件输出、表格和路网依赖接入。项目仍未达到 95% 工具目标，真实 dev/输入/事件、平台配额和主机/代理前置未通过；不开放本机公网、不宣称完整或绝对安全。
