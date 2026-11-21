# AgentArts API 样例（由成员 C 提供；Codex 据此实现 T16）

AgentArts 已发布 API 的请求与响应格式没有经过本项目核实，所以**不能**凭记忆或文档猜测。请在 L 上按 `docs/06_environment_deploy.md` §6 第 3 步，用一道开发题做一次真实调用，然后把下列文件放进本目录（全部脱敏）：

| 文件 | 内容 |
| :--- | :--- |
| `request.json` | `{"method": "...", "url": "<把域名与路径中的租户 ID 换成占位符>", "headers": {"<头名>": "<值的形态，如 Bearer ***>"}, "body": {...原样，消息文本可截断...}}` |
| `response.json` 或 `response.sse.txt` | 完整响应原文。JSON 原样保存；SSE 保存全部 `data:` 行 |
| `notes.md` | 1. 新开会话与继续会话分别怎么传；2. 回答文本在哪个字段；3. 是否返回 trace id 或会话 ID；4. 鉴权方式与有效期；5. 单次请求的实测耗时与超时上限；6. 是否支持设置温度、是否能关闭流式输出 |
| `trace_export.json`（可选） | 若控制台能导出 Trace，放一份示例 |

不要放真实的 token、AK/SK、租户 ID。
