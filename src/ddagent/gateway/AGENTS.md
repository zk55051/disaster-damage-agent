# AGENTS.md — src/ddagent/gateway（及 guards、ledger、dora_bridge）

这里的代码属于**实验协议的一部分**：它的行为直接决定 G0–G3 的对照是否公平、结果是否可复核。除根目录 AGENTS.md 外，再遵守以下规则：

1. **确定性**：同样的会话状态与输入，必须得到同样的 Observation、同样的 guard 事件、同样的句柄。不得使用随机数（session token 除外）；不得依赖字典之外的不稳定顺序；遍历集合前先排序。
2. **不信任调用方**：Agent 传入的任何字符串都可能是错的或恶意的。路径类参数只接受本会话句柄（S0）；拒绝原始路径、`..`、URL；参数总大小上限 1 MB。
3. **检查行为由 profile 决定**：同一检查在 enforce 与 shadow 下必须走同一个函数，只是处置不同（03 §5、01 §6）。shadow 事件绝不能影响 Observation。
4. **Observation 格式冻结**：字段与示例见 02 §5.5。要改必须由任务明确要求，并同步更新 02 与测试快照。
5. **错误码**：只用 02 §7 的编号。拒绝与失败以 `status` 为 rejected/failed 的 Observation 返回，不抛 MCP 协议错误。
6. **金标准隔离**：不得导入 `ddagent.eval`、`ddagent.data.gold`；不得读取 `data_full`、`gold_root`。`selfcheck.py` 在启动时检查。
7. **全局锁**：任何 DORA 调用（含写 `.session`）都必须在 bridge 全局锁内完成，并且在产物移出 `bridge_tmp` 后才释放锁。
8. **记录先于返回**：先把 ToolCallRecord 追加写入 `calls.jsonl`，再返回 Observation；写盘失败时返回 E-16，不能把未记录的结果交给 Agent。
9. **跨平台**：Windows 上移动文件前确保 rasterio/PIL 句柄已关闭；`os.replace` 遇 `PermissionError` 重试 3 次，每次间隔 0.2 s。
10. **先读经验规则**：路径、持久化、Guard、证据、凭据与 MCP 变更必须阅读 [27 §6–11 对应章节](../../../docs/27_lessons_and_execution_rules.md#6-路径边界与公开访问)。目录标题不能自动扩大 AGENTS 的作用域；根规则已要求 guards、ledger、dora_bridge 的改动也显式读取本文件。
11. **先验路径再枚举**：Windows junction 可能 `is_symlink()==False` 且被 rglob 进入；逐层验证重解析点、解析后身份及边界，根内别名也拒绝。不要先遍历、写入或清理，再检查路径。硬链接按各自用途的契约处理，不能笼统禁掉公开资源/缓存允许的链接。
12. **整批事务恢复**：文件、两份账本、调用、缓存发布、提交状态与索引按各自事务完成后才返回成功。回滚失败保留 pending/前缀身份与失败尾部，重启不能复活虚假 SUCCEEDED；清理按 publication_id/本轮所有权，不能撤掉其他会话后来成功的同键缓存。
13. **锁与取消**：只有当前 Task 的锁所有权允许 DORA 调用；锁覆盖 `.session`、RPC、产物移动和持久化。SDK/AnyIO 作用域由同一 owner task 进入退出。已受理调用断连后的 shield、初始化失败、超时、stop 均须完成事务或可恢复失败并回收进程/采样线程。
14. **输出语义**：任何 error 键都失败，即使值为 null/空串/false/0；structuredContent 优先，Q007 只精确解包单字段 result 的 JSON 对象。合法零、显式 null、缺字段、缺输入分别处理；不得补 0 或扩大 Q005 例外。shadow 不改参数、bindings、notes、预算或返回值。
15. **MCP 默认传输**：保持 stateful、`get_stream=false`；鉴权通过后 GET 返回 405 和非空 Allow，无凭据仍 401。stateless 必须配 `session_idle_timeout_s=null`。单连接池长 GET 阻塞已有实证；不得因页面笼统错误改 Schema、Guard 或预算。追踪放鉴权外层，只记允许的元数据，会话 ID 仅哈希。
16. **预热与证据**：合成光学 warmup 恢复 `.session` 原字节及 mtime，只清本轮目录；不能宣称完成 R-gold/SAR 预热。证据下载须核登记、路径、SHA 和完整签名，内部链接只能在不可信文本脱敏后生成；公开日志和 DOM 导出同时清理相对/绝对签名 URL。
