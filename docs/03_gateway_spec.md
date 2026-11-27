# 03 网关规格（工具面、执行、检查规则）

> 本文规定网关的外部接口与每条检查的精确判定。字段定义见 02；流水线顺序见 01 §5.2。

---

## 1. HTTP 端点

| 路径 | 方法 | 认证 | 说明 |
| :--- | :--- | :--- | :--- |
| `/healthz` | GET | 无 | `{ok, version, ddagent_commit, dora_commit, bridge: {mode, servers_alive}, cuda: bool, uptime_s}`，不泄露路径 |
| `/mcp` | POST/GET（Streamable HTTP） | `Authorization: Bearer $DDA_AGENT_TOKEN` | MCP 工具面（§3） |
| `/admin/sessions` | POST | Bearer `$DDA_ADMIN_TOKEN`，默认仅 127.0.0.1 | 创建会话 |
| `/admin/sessions/{session}` | GET | 同上 | 会话状态与摘要 |
| `/admin/sessions/{session}/fallback_submit` | POST | 同上 | 兜底提交 |
| `/admin/sessions/{session}/llm_usage` | POST | 同上 | Runner 回填 LLM 用量与提示词哈希 |
| `/admin/sessions/{session}/close` | POST | 同上 | 关闭并写 ReplayRecord |
| `/admin/runs/{run_id}/index` | GET | 同上 | 返回 index.jsonl 内容 |
| `/evidence/{session}` | GET | 签名查询参数 `exp`、`sig` | 证据页（只读 HTML） |
| `/artifacts/{session}/{handle}` | GET | 签名查询参数 | 下载已登记产物（叠加图、掩膜、GeoJSON） |

### 1.1 Admin 请求与响应
`POST /admin/sessions`
```json
{"run_id": "exp1126-G2-rep1", "task_id": "la_palma_volcano_00000516_task0", "group": "G2",
 "split": "test", "client": "local_runner", "attempt_id": null}
```
响应：
```json
{"session": "s-…", "attempt_id": "a1", "deadline_at": "…Z", "profile": "bind",
 "context": {"task_id": "…", "question": "…", "metadata": {"…": "句柄化的样本元数据"},
             "answer_fields": {"destroyed_building_count": "scalar_count"}, "answer_format": {}}}
```
- `split=test` 时，若 `configs/preregistration.json` 缺少阶段 1 或阶段 2，或其中记录的哈希与当前文件不一致，返回 409（见 05 §6）。dev 不需要预登记。
- 同一 `(run_id, task_id)` 已有 open 会话时返回 409；`attempt_id` 为 null 时自动取下一个号。

`POST …/fallback_submit`：`{"answer": {…}, "evidence": {…} | null, "raw_text": "…"}` → SubmitRecord。只允许在没有被接受的 agent 提交时调用；A 检查以 shadow 方式执行，结果为 `accepted` 或 `accepted_unverified`。

N06已批准的独立版本增加可选私有策略：`{"strategy":"fallback_from_last_submit","source_call_id":"c-<实际末次持久提交步骤>"}`。服务端在会话锁内定位最后一份持久Agent回执对应的规范化、脱敏调用入参，完整复制answer/evidence；可省略重复对象，显式传入则必须逐整个JSON对象一致。无效JSON、错误session或未生成提交回执的P1/S0拒绝不替换此前持久来源；已接受Agent答案不覆盖，不挑更早最好值或拼字段，不从reasoning抽值。该策略始终accepted_unverified，A检查仍shadow、不改写数值或消耗修订预算；与普通A3的触发条件不同。

该私有响应在SubmitRecord字段外增加fallback_provenance（strategy、source_call_id、source_submit_seq、answer_sha256、evidence_sha256、forced_unverified），核心SubmitRecord及公开工具/Observation结构不变。服务端同源meta进入fallback.json与证据bundle/页面；fallback.json原存在性/字节纳入内部journal v2，失败恢复一致回滚，旧无版本journal保持旧语义、不猜未知原文件。Runner只镜像服务端meta；评测读取时复核末次来源、整对象、bundle、replay和可选镜像，并把来源文件绑定到转换与报告provenance。旧无strategy请求保持原语义。

`POST …/close`：`{"reason": "done" | "deadline" | "infra_aborted" | "aborted", "detail": "…"}` → `{replay_record_path}`。

## 2. 配置（`configs/gateway.yaml`）
字段见 `configs/gateway.example.yaml`。启动顺序：加载配置 → 启动自检（01 §8）→ 加载 contracts 与白名单 → 启动 bridge → 加载缓存索引 → 监听。

## 3. MCP 工具面
### 3.1 DORA 代理工具
- 只暴露白名单内的工具，名称用 DORA 的别名规则：点号换下划线（`seg.building_damage` → `seg_building_damage`）。
- 入参 Schema = DORA 原参数（来自 `configs/dora_tools_schema.json`），**额外增加必填的 `session`（string）**；路径类参数类型为 string，描述写"handle such as @s0.mask_path"。
- 工具描述 = DORA 原描述 + 一行：`File parameters take handles (e.g. @in.pre_image.image_path, @s0.mask_path); returned files are handles too.`
- 默认 v1 候选：`seg_building_damage`、`seg_building_damage_opt_sar`、`ras_area`、`ras_vectorize`、`vec_connected_components`、`vec_intersect`、`vec_buffer`、`calc_div`。v1 总数仍 ≤15（含 4 个预留网关工具）。用户批准的 v2 扩展使用显式 dora_tool_limit，详见下节和 [16](16_cpu_v2_contracts.md)；默认 v1 工具面不变。

### 3.2 网关自有工具
| 工具 | 入参 | 返回 | 备注 |
| :--- | :--- | :--- | :--- |
| `meta_inspect_scene` | `session` | `{"inputs": [{handle, role, modality, pixel_size_m, width, height, bands, crs, georeferenced}]}` | 只读 |
| `ledger_list_artifacts` | `session` | `{"artifacts": [{handle, kind, producer_tool, step, class_schema, feature_count, valid_empty}]}` | 只读 |
| `task_submit_answer` | `session`、`answer`（object）、`evidence`（object） | `{"verdict", "feedback": [..], "retries_left", "evidence_url"}` | §6 |
| `task_open` | `task_id` | `{"session", "question", "metadata", "answer_fields_hint"}` | 仅当 `demo.enabled` 且 `task_id ∈ demo.task_ids` 时注册；组为 DEMO |

所有工具都返回 MCP 文本内容（一个 text 块，内容为 Observation 的 JSON 字符串）。拒绝与失败**不**抛 MCP 协议错误，而是返回 `status` 为 `rejected`/`failed` 的 Observation，让 Agent 读得到原因。

## 4. 工具契约文件
`python -m ddagent contracts export` 做两件事：
1. 用 `ast` 静态解析 `third_party/DORA/dora/tools/*.py` 中的 `@mcp.tool(name=..., description=...)` 装饰器与函数签名，导出 `configs/dora_tools_schema.json`：`{dotted: {server, function, params: {name: {annotation, default, required}}, description, source: "dora/tools/<file>.py#L<a>-L<b>"}}`，并断言**恰好 108 个**工具。
2. 与人工维护的 `configs/tool_contracts.overrides.yaml` 合并，生成 `configs/tool_contracts.json`（只含白名单工具）。校验：overrides 中出现的每个参数名都必须存在于静态提取结果中；白名单中每个路径类参数都必须在 overrides 中声明 kind。

v2 显式使用 `--overrides <v2 YAML> --out-dir <独立目录>`：Overrides 与 Contracts 的 version=2，必须有 dora_tool_limit（严格整数 1–62，参与契约哈希），实际工具数不得超过它。拒绝覆盖默认 configs 目录。v1 禁止带该字段（含 null），序列化也不新增该键，从而保留旧字节/哈希。62 是本地规划上限，不代表平台已批准配额。无语义 overrides、无效参数引用或签名/内容哈希不符仍拒绝。

参数 kind：`image_in`（原始输入影像，只能是 `@in.*`）、`raster_in`（栅格产物，`accepts` 列出允许的 kind）、`vector_in`（矢量产物或 `@in.*` 矢量）、`classes`、`gsd`、`distance_m`、`number`、`denominator`、`positive_number`、`json_data`、`string`、`bool`；v2另有 `field_path`/`label_template`（18）及 `raster_source`/`pixel_index`（21）。pixel_axis、require_georeferenced、coordinate_result 的精确限制见21，启用值参与契约哈希。

工具级字段：`server`、`gpu`、`cacheable`、`checkpoint`（固定 MODEL_ZOO 文件名）、`category`（`perception`/`stat`/`vector_op`/`calc`/`poi`）、`modality`、`same_shape`、`frame_check`、`outputs`（键 → {kind, class_schema_key, grid_from, frame_from, georef}）、`value_outputs`、`output_exceptions`（§5.10.1 的固定条件名）、`warn_keys`、`empty_notes`（{pattern, semantics: `missing_input`|`empty_input`}）。另有全局 `global_empty_notes`。

## 5. 检查规则（精确判定）

### 5.1 S0 句柄与作用域（所有 profile 都 enforce）
- kind 为 `image_in`/`raster_in`/`vector_in`/`raster_source` 的参数，值必须是本会话存在的句柄；否则 E-05（message 列出本会话可用句柄）。
- 任何 string 参数若"像原始路径"（02 §2.1），都返回 E-05。replay profile 例外（评测端内部调用）。
- v2 明确声明为 field_path/label_template 且已通过 P1 的参数，按 [18](18_chart_and_public_preparation.md) 的字典字段语义处理；只豁免该参数位置的通用路径启发式。其他字符串及 JSON 数据内所有嵌套键/值仍执行 S0，不以工具名或整个对象豁免。
- 句柄解析为内部绝对路径，写入 resolved_args。

### 5.2 P1 Schema（所有 profile 都 enforce）
必填参数齐全；不认识的参数 → E-01；类型：`number` 接受 int/float（bool 除外），list 参数接受原生列表或 JSON 字符串（规范化已处理）。

chart_v2 增加 ListOrDictStrAny 的对象/对象列表、Optional[str]/Optional[int]；bool 和 int 保持严格区分。声明字段为 `[A-Za-z0-9_-]+` 点分段且总长≤256；模板≤2048，只允许合法 {field} token，拒绝残留括号或原始路径。P1 校验在 S0 的字段豁免前执行，详见 [18](18_chart_and_public_preparation.md)。

### 5.3 P2 模态与尺寸
- 工具 `modality` 中列出的参数：对应 InputRecord 的 `declared.modality` 必须在允许列表中，否则 E-13（hint 中给出按模态可用的工具，如 `{"optical+sar": "seg_building_damage_opt_sar"}`）。
- `same_shape` 中的参数对：两幅影像 `file.width/height` 必须相等，否则 E-13。这是 DORA 必然失败的情形（通道拼接），提前拦截。

### 5.4 P3 时相角色
- `role: pre` 的参数必须指向 InputRecord.role = `pre_image`，`role: post` 必须指向 `post_image`，否则 E-13。
- 两者 `declared.timestamp` 都存在时，必须 pre < post；有任一缺失则记 info 事件"timestamp not checked"。

### 5.5 P4 上游接线与产物类型
- `raster_in`：句柄必须是 `@s*`，且该产物 kind ∈ `accepts`（如 `ras.area.mask_path` 只接受 `raster_mask`）；传 `@in.*` 原始影像 → E-05。
- `vector_in`：允许 `vector` 产物或 role = `vector_layer` 的 `@in.*`。
- 独立 spatial_stats_v2 明确 accepts=[vector] 时，只允许已入账的派生 vector；留空保持上一行规则，其他 accepts 内容在契约合并时拒绝。vec.max_polygon 本批使用这个限制，原始矢量直连待后续验证，详见 [19](19_spatial_statistics.md)。
- 独立 coordinate_v2 的 raster_source 允许有实际栅格头的原始输入和已成功入账的 raster_mask；不放宽原 image_in/raster_in，不接受 vector/table。详见 [21](21_coordinate_tools.md)。
- 产物所属调用必须为 SUCCEEDED（失败调用不会生成句柄，所以这一条自然成立；仍需检查）。

### 5.6 P5 类别
- `classes` 必须是非空整数列表；为空 → E-02（message 写明："empty classes counts every non-zero pixel"）。
- 每个元素都必须在 `schema_from` 所指产物的 `class_schema` 键中，否则 E-02（hint 给出 class_schema）。
- 有重复元素时去重并改写（action=rewrite，code=E-02，`retryable` 不适用）。
- 不判断语义（"受损"是否包括 2 类）——这留给 LLM。

### 5.7 P6 GSD 绑定
对 kind=`gsd` 的参数，由 `bind_from` 指向的参数找到**来源影像**：
1. `raster_in` 产物 → 其 `grid_source`；
2. `vector_in` 产物 → 沿 `frame_from` 链回溯到掩膜，再取掩膜的 `grid_source`；
3. `image_in` → 该影像本身。

绑定值的优先级：
1. 来源影像 InputRecord 的 `declared.pixel_size_m`（>0）；
2. 否则，若文件 `is_projected` 且 `linear_unit` 为 metre，并且 |transform.a| 与 |transform.e| 相差 ≤1%，取 |transform.a|；
3. 否则无来源：参数必填 → 拒绝 E-04；参数可选 → 不传，并记 warn。

v2 显式 require_bound_gsd=true（仅允许 kind=gsd 且 only_if_frame=pixel）时，像素 frame 的可选参数也按无来源 E-04 处理；shadow 记录同一事件而不改原调用。默认 false 不改变旧契约字节或行为。vec.max_polygon 本批启用该语义，避免原版将缺 GSD 的几何面积沿用 max_area_m2 名称。

改写：LLM 值与绑定值不同（含缺失、≤0）→ 用绑定值，记 E-03 rewrite 事件，detail 写 llm_value、bound_value、source。
一致性：1 与 2 都存在且相差 >1% → 记 warn（以 1 为准，不阻断）。
特例：`vec.intersect.pixel_size_m` 只有当 vector_a 为像素框架时才绑定；世界框架时 DORA 在 UTM 中量测，保留 LLM 原值并记 info。

### 5.8 P7 坐标框架
框架推导：
- `@in.*` 影像：GeoTIFF 有 CRS → `world:<crs>`，否则 `pixel:<handle>`；
- `@in.*` 矢量：文件 CRS，GeoJSON 无 CRS 时按 RFC 7946 视为 `world:EPSG:4326`；
- `raster_mask` 产物：`file_georeferenced` → `world:<crs>`，否则 `pixel:<grid_source>`；
- `vector` 产物：继承 `frame_from` 所指输入的框架。

判定（`frame_check` 中的参数对）：pixel 对 world → E-04；`pixel:A` 对 `pixel:B` 且 A≠B → E-04；world 对 world 但 CRS 不同 → warn（DORA 会重投影）；任一为 unknown → warn，不阻断。

### 5.9 P8 数值前提
kind=`denominator` 的参数等于 0 → E-15；kind=`distance_m` 或 `positive_number` 的参数 ≤0 → E-15。positive_number 的类型和有限性由 P1 先验证。本轮 logi.truck_trips.capacity_m3 标记该 kind：原版非正容量会返回 0，不能直接作为 enforce 组的合法运输容量；shadow 仍执行原工具并只记录事件。profiles 和预算不变。

coordinate_v2 的 pixel_index 通过 bind_from/pixel_axis 绑定实际栅格行列数，要求严格 int 且在 [0,height|width) 内，否则 E-15。require_georeferenced 在 P7 检查 CRS/affine 来源，缺失为 E-04；shadow 保留相同事件和原调用。Q1 对两个固定坐标工具复核实际源文件 SHA、像元值/坐标回显、真实 CRS 转换及有限经纬度；无地理参考的 unknown 世界坐标即使来自正常原版返回也为 E-16。详见 [21](21_coordinate_tools.md)。

### 5.10 Q1 结果信封（所有 profile 都 enforce）
解析 DORA 返回：MCP 结果优先取 structured content，否则取第一个 text 块做 `json.loads`。依次判断：
0. 按 02 §1 验证规范 JSON；包含 NaN/Infinity 或不可序列化对象 → Q1/E-16，raw_output=null、executed 保留，落盘失败记录。不能因此误判为磁盘故障或发布成功；
1. `status == "stub"` → E-06；`error` 文本中含 "out of memory"（不区分大小写）时 `subcode="oom"`；
2. 存在 `error` 键 → E-06（包括 null、空串、false、0；保留 T07 的错误信封回归）；
3. `note` 命中 empty_notes（工具级优先，然后全局）：
   - `missing_input` → E-14；
   - `empty_input` → 若该调用所有矢量/栅格输入都是 `valid_empty` 或 `feature_count == 0`，视为有效空，否则 E-14；
4. `outputs` 中的键与 `value_outputs` 中的键必须存在且不为 null（有效空时允许 null 路径）→ 否则 E-16。

### 5.10.1 Q-005 条件例外（用户于 2026-11-21 决定）

只允许下面三项；`value_outputs` 保留。`output_exceptions` 的键必须属于该工具的
value_outputs，条件名与工具/字段必须精确对应，参与契约哈希；不能配置通用 nullable。
面积键**仍必须存在**，缺键和其他数值 null 均 E-16。不能补 0。

| 工具/字段 | 条件名 | 可核验的固定源码条件 |
| --- | --- | --- |
| ras.vectorize.total_area_m2 | vectorize_empty_area | analysis.py L220–267、L1648–1661：输出 FC 确实为空、count/total_pixels 均 0，且读取输入掩膜按本次 classes 筛选没有目标像素。仅此时允许显式 null。固定源码对非空、缺 GSD 的像素多边形写 area_m2=0，所以“缺 GSD”本身不能批准 null。 |
| vec.intersect.intersection_area_m2 | intersect_uncomputable_area | analysis.py L2069–2154：resolved pixel_size_m=None；(a) 用真实输入独立核验交集为空，输出 FC 为空且三个 count 均 0；带 empty_input note 仍须满足所有相关输入账本/文件有效空；或 (b) 实际叠加结果非空、DORA 读取规则下无显式 CRS、没有可转换的 pixel_size_m* 属性，故不能推导面积，输出 count/FC 数与实际叠加一致且 area_m2 属性均 null。显式/属性 GSD 或实际 CRS 可计算时不允许 null。 |
| vec.buffer.distance_input_m | buffer_empty_distance | analysis.py L2383–2388：命中该工具 empty_input note，所有相关输入均有 valid_empty 或 feature_count=0 的账本依据，且真实文件仍为空；buffer_path 键存在且为 null。仅允许**省略** distance_input_m，显式 null 仍拒绝。 |

有效空核验同时追溯输入句柄链，未知引用/循环拒绝；空输入集合不能用 all([]) 放行。
buffer 的原始信封和公开 result 保留 null 路径；因 T01 Artifact.path 必填，网关在本会话
生成一份明确标记为派生的空 FeatureCollection，登记 valid_empty、feature_count=0、上游
SHA 与 warning，不把它冒充 DORA 写出的文件，不修改原信封、不虚构数值。

### 5.11 Q2 产物文件
对每个路径类输出：
- 解析后必须位于 `bridge_tmp/<session_dir_id>/` 之内（缓存命中时则位于缓存目录）；
- 文件存在，大小 >0；
- `mtime ≥ call_started_at − mtime_tolerance_s`（默认 2 s，兼容 Windows/NTFS 与网络盘）；缓存命中时改为校验 sha256 等于缓存回执；
- `raster_mask`：能读；shape 等于 grid_source 的 width×height；dtype 为 uint8；唯一值 ⊆ {0} ∪ class_schema 的键；
- `vector`：能被 JSON 解析为 FeatureCollection（大文件用 pyogrio 读元数据），记录 feature_count。

任一不满足 → E-16。

### 5.12 Q3 有效空、Q4 告警、Q5 提交
- Q3：`raster_mask` 没有非零像素，或 `vector` 的 feature_count 为 0 → `valid_empty=true`，记 E-07 info。
- Q4：命中 `warn_keys`（如 `vector_error`）→ 记 E-08 warn，保留结果。
- Q5：对每个输出文件，先关闭所有句柄，再 `os.replace(src, artifacts/<call_id>/<文件名>)`；遇 PermissionError 重试 3 次（每次间隔 0.2 s）；计算 sha256，登记 Artifact。任何一步失败 → E-16，并清理已移动的文件。

## 6. Answer-Guard（`task_submit_answer`）
设 `fields` = 公开清单的 `answer_fields`，数值类型为 `scalar_count`、`scalar_continuous`、`scalar_numeric`、`ratio_pct`、`scalar_dict`。

**A1 字段绑定**（数值字段）：
- 值为 null：evidence 必须是 `reason:…`，否则违规（E-12）。
- 值非 null：evidence 必须是能解析的 value_ref，且指向本会话 SUCCEEDED 调用的 `raw_output`（而非观测）中的数值；缺失或无法解析 → 违规（E-12）。
- 可解析但数值不一致（计数要求相等；其他要求相对误差 ≤0.1%，|真值| <1e-9 时用绝对误差 ≤1e-9）→ enforce 时改写为证据值，记 rewrite 事件。
- `scalar_dict`：逐键执行以上规则。

**A2 必要步骤链**：从 value_ref 指向的调用沿输入句柄回溯：

独立 scalar_v2 契约启用 scalar_flow 时，按 [17](17_scalar_provenance.md) 的显式参数来源、公开常量角色、派生终端字段与面积/体积声明检查；不进入下文 calc.div 的旧数值反查兼容分支。引用寻址在 S0 后解析并记录 Binding，业务链仍在 A2 按原 profile 处置；默认 v1 和未启用 scalar_flow 的契约保留下述行为。

- 其 category 为 `stat`：上游必须有一个 SUCCEEDED 的 `perception` 调用产出的 `raster_mask`，且这条链上每个带 `classes` 参数的调用都显式传了非空 classes；
- 其 category 为 `vector_op` 或 `poi`：上游同时包含损毁派生产物，以及 role=`vector_layer` 的原始输入；
- `calc.div`：分子、分母必须各自来自满足上面规则的 value_ref（Agent 需在 evidence 中给出 `{"field": "@s5.ratio"}`，网关回溯 calc 调用的参数来源。若参数是字面数字，则按其值反查本会话中是否存在相等的 stat 输出，找不到即违规）。

不满足 → 违规（E-17）。

**A3 判决**：
- 无违规 → `accepted`；会话状态变为 submitted，生成证据包。
- 有违规且 `answer_retries_left > 0` → `rejected`，返回 feedback 列表（字段、问题、建议），`retries_left` 减 1。
- 有违规且无剩余次数 → `accepted_unverified`：已改写的值生效，其余保持原样并标记。

**非 enforce profile**：A1–A3 以 shadow 方式执行，判决恒为 `accepted`，违规写入 shadow_events。

**状态**：会话为 submitted 后，再调用任何工具（含再次提交）→ E-11（"session already submitted"）。

## 7. 缓存与幂等
- `cache_key = sha256(canonical({tool, dora_commit, tool_schema_sha256, checkpoint_sha256, inference_patch, input_sha256: [按参数名排序], args: 规范化后去掉路径的非路径参数}))`。只用于 `cacheable: true` 的工具（感知类）。缓存目录：`cache_root/<cache_key>/{files…, receipt.json}`；写入用临时目录 + `os.replace`；已存在则不覆盖。命中时把文件硬链接（失败则复制）到会话的 `artifacts/<call_id>/`，然后照常跑 Q2–Q5。
- `idempotency_key = sha256(canonical({session, tool, resolved_args}))`。命中时返回原调用的 observation（step 不变），本次记为 `REPLAYED`，`idempotent_of` 指向原 call_id。被拒的调用不进入幂等表。

T08 实现细化：tool_schema_sha256 是该工具完整静态签名记录（StaticTool 字段）的规范化
JSON SHA；checkpoint 缺失或 inference_patch=unknown 时不构造缓存键。输入与 checkpoint
SHA 每次流式重读，缓存完整性检查不依赖 size/mtime 哈希缓存。仅 durable SUCCEEDED 可幂等。
缓存收据保存键载荷、无会话路径的结果、文件名、SHA/大小和可重验元数据；命中先验证收据，
在本会话 artifacts/_cache-<call_id> 硬链接/复制，再执行 Q1–Q5，以当前输入生成新句柄与账本。
Q2 使用收据 SHA 而非 mtime；不接收调用方收据。发布缓存使用关闭文件后的临时目录与
os.replace，不覆盖既有条目；失败不暴露句柄/成功缓存。启动索引验证收据与文件，破损和半写
条目保留诊断并隔离；被拒的别名保持不可命中，不阻断其他有效会话。
ledger.json 与 T07 artifacts.json 保存相同 Artifact 数据，只恢复有 durable SUCCEEDED 支撑的
句柄；两份已提交记录不一致时报错，不静默修补。调用锁保持至持久化完成，记录先于返回。

内部 output_pending.json 在成功行之前持久化，成功结束时移除；若回滚本身再次写盘失败，
其偏移/已提交前缀 SHA、同作用域失败回执和缓存发布身份使启动能够完成撤回。原始尾部和
该批文件保留恢复证据；更早的成功记录不能被覆盖。缓存 publication_id 只标识本次发布，
未完成事务不得删除同一内容键下后来由其他会话成功发布的条目。它们属于内部持久化布局，
不改变 Observation、ToolCallRecord 或 Artifact Schema。

## 8. Bridge（`dora_bridge/stdio_bridge.py`）
- 启动：对 `bridge.servers` 中的每个服务执行 `python -m dora.tools.<server> --temp_dir <bridge_tmp>`。环境变量：`DORA_DATA=<data_public>`、`PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`、`FASTMCP_SHOW_SERVER_BANNER=false`、`FASTMCP_CHECK_FOR_UPDATES=off`、`FASTMCP_LOG_LEVEL=WARNING`；perception 服务另加 `CUDA_VISIBLE_DEVICES`。这些与 DORA `server_specs` 一致。
- `mode: persistent`（默认）：每个服务一个长期 MCP ClientSession。`mode: per_call`：每次调用新开会话（与官方 runner 行为一致，仅用于诊断）。
- 调用：`async with global_lock:` → 写 `bridge_tmp/.session`（内容为 session_dir_id）→ `call_tool` 并加 `step_timeout_s` 超时 → 按 Q2/Q5 把输出移出 → 才释放锁。超时或服务退出 → 重启该服务，返回 E-10/E-11。
- 冷启动标记：perception 服务进程内首次调用某个模型时为 `cold_start=true`（DORA 进程内一次只缓存一个模型；切换模型也算冷启动）。
- 资源采样（`gateway/monitor.py`）：感知调用期间每 100 ms 用 NVML 采整卡已用显存，并用 psutil 采 perception 服务进程树的 RSS；记录峰值与调用前基线。没有 NVML 时字段为 null。

## 9. 证据包与查看页
- `evidence/bundle.json`：会话摘要、InputRecord、调用表（工具、resolved_args 摘要、状态、事件）、产物表（句柄、sha256、kind、class_schema）、最终答案与 evidence 绑定、判决、环境快照、许可署名。
- `evidence/index.html`：用 jinja2 模板渲染，无外部 JS/CSS。包含叠加图（灾前影像缩到最长边 2048 px，掩膜按 1 绿、2 橙、3 红，透明度 0.45），以及口径说明："数量为损毁连通区域数（非精确栋数）；面积为像元估算；仅供历史影像辅助核查，需人工复核"。署名：`Built with DINOv3`；使用 OSM 图层时加 `© OpenStreetMap contributors`。
- 签名：`sig = HMAC_SHA256(secret, f"{path}|{exp}")`，exp 为 Unix 秒，默认有效 24 h。

## 10. 并发
- 全局 bridge 锁：同一时刻只有一个 DORA 调用（R-4）。
- 每会话一把锁：保护会话状态、step 计数和记录追加。
- 网关自有只读工具不拿全局锁。
- Runner 并发数默认 1；只有在 `tests/integration/test_isolation.py` 通过、且实验计划声明缓存已预热时才允许 >1（05 §3）。
