# 02 数据契约（字段级）

> 全部用 pydantic v2 实现（`src/ddagent/schemas/`），并由 `python -m ddagent schemas export docs/schemas/` 导出 JSON Schema（Draft 2020-12）。每个顶层对象都带 `schema_version: "1.0"`。
> 本文是唯一的字段来源；代码与本文不一致时，以本文为准并修代码。

---

## 1. 通用约定
- 时间：UTC，ISO 8601，带 `Z`（如 `2026-11-26T10:00:00.123Z`）；时长单位为秒（float）。
- 规范化 JSON（用于哈希）：`json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`；禁止 NaN/Infinity；float 用 Python 默认 repr。
- 哈希：sha256 十六进制小写。文件哈希做 `(resolved_path, size, mtime_ns)` 级别的进程内缓存。
- 记录文件：JSONL，UTF-8，LF，每行一个对象，只追加。

独立工具契约（03 §4）新增显式 version=2/dora_tool_limit：它是工具面配置版本，不改变本文件的 13 个运行时 Record/Observation Schema。旧 version=1 的字段与序列化字节保留；新容量字段参与新契约哈希。详见 [16](16_cpu_v2_contracts.md)。

v2 可选 scalar_flow（完整参数来源角色映射和派生结果字段）与 scalar_quantities（声明结果的面积/体积角色）也参与该哈希，未启用时省略；v1 禁用。公开常量存于 PublicTask.metadata.scalar_constants，每项恰含 role/value，来源绑定复用原 Binding 的 source 字符串。详细字段、角色和检查边界以 [17](17_scalar_provenance.md) 为准；13 个运行时模型仍为 1.0。

chart_v2 的参数 kind=field_path/label_template 也仅允许 v2，必须绑定静态 str/Optional[str]，参与工具契约哈希。前者为有长度上限的点分字典字段；后者仅支持同一语法的 {field} 替换，不代表文件或表达式执行。精确语法、可空规则和结果回显见 [18](18_chart_and_public_preparation.md)；不改变运行时 Record Schema。

spatial_stats_v2 增加可选 require_bound_gsd：仅 v2 可启用，要求 kind=gsd 且 only_if_frame=pixel；默认 false 省略序列化，true 参与哈希。它要求像素 frame 的可选 GSD 也必须有明确来源，不改变静态签名或世界 frame 的量测。vector_in 明确 accepts=[vector] 时仅接受派生 Artifact，留空沿用原规则。详见 [19](19_spatial_statistics.md)；13 个运行时模型仍为 1.0。

coordinate_v2 增加 raster_source、pixel_index/pixel_axis 和 require_georeferenced，以及固定工具的 coordinate_result。仅允许 v2；未启用字段省略，启用值参与新契约哈希。原始栅格与派生掩膜仍受句柄/SHA/成功回执约束；坐标不是损毁统计答案来源。精确字段与条件见 [21](21_coordinate_tools.md)，13 个运行时模型不变。

## 2. 标识符（`ids.py`）

| 名称 | 规则 | 示例 |
| :--- | :--- | :--- |
| `run_id` | `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$` | `exp1126-G2-rep1`、`exp1126-AA-G3-rep1`、`exp1126-RREF`、`exp1126-RGOLD`、`demo-20261128`、`faults1126-F04-G2` |
| `task_id` | 新记录为 `<任务代码>__<原生question_id>`；任务代码是固定 TASKS 的 t1–t5，原生 question_id 仍为 `<sample_id>_task<i>` | `t1__la_palma_volcano_00000516_task0` |
| `attempt_id` | `^a[1-9][0-9]*$` | `a1` |
| `session` | `s-` + 16 位小写十六进制（`secrets.token_hex(8)`） | `s-7f3a09c1d2e4b5a6` |
| `call_id` | `c-` + 4 位补零的 step_idx | `c-0003` |
| `session_dir_id` | `<run_id>__<task_id>__<attempt_id>`，只保留 `[A-Za-z0-9._-]`，其余替换为 `_` | `exp1126-G2-rep1__t1__la_palma_volcano_00000516_task0__a1` |
| `group` | `G0`、`G1`、`G2`、`G3`、`DEMO`、`RGOLD` | — |

N02 用户已批准跨维度身份修复：原版 question_id 只在任务来源内唯一；项目使用以上内部 ID，官方导出恢复原 ID 并保留来源维度。`sample_id` 和原始数据不加前缀。新 ID 由来源任务代码构造，不由题意/模型猜测。历史无前缀 ID 只在可唯一定位时兼容读取；歧义或原生/内部 ID 重复选择必须拒绝，不能覆盖、去重或自动改写旧清单/登记/结果。既有阶段 1 若含歧义旧 ID，须建立新的实验身份与审计关系，不能借新阶段 2 改写它。字段、句柄、Scope 和 Observation 的结构未变。

### 2.1 句柄语法

```text
handle        := input_handle | output_handle
input_handle  := "@in." keypath          ; keypath = input_data 内指向某个路径字符串的键路径
keypath       := seg ("." seg)*            ; seg = [A-Za-z0-9_-]+ ；列表下标写成数字
output_handle := "@s" step "." key         ; step = 产出该文件的调用的 step_idx；key = 输出键名
value_ref     := "@s" step "." seg ("." seg)* ; 用于 evidence，指向某次成功调用结果 JSON 中的值（可嵌套）
reason_ref    := "reason:" text            ; 用于 evidence，说明某字段为 null 的原因
```
示例：`@in.pre_image.image_path`、`@in.osm.hospitals.path`、`@s0.mask_path`、`@s2.vector_path`、`@s3.area_m2`、`@s4.polygons.0.area_m2`。

判定"像原始路径"（S0 会拒绝）：不以 `@` 开头，且满足下列任一条——含 `/` 或 `\`；匹配 `\.\w{1,6}$`；以盘符 `X:` 开头；以 `~`、`.`、`http` 开头。

## 3. 公开题目清单 `PublicTask`（`public_tasks/<split>/<task_id>.json`）
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `schema_version` | str | `"1.0"` |
| `task_id`、`sample_id`、`event_id` | str | 见 §2；`event_id` 规则见 05 §2 |
| `split` | `"dev"` \| `"test"` | — |
| `task_category`、`task_category_code` | str | 来自 DORA task（不是答案） |
| `question` | str | 原文 |
| `answer_fields` | dict[str, str] | 字段名 → DORA `eval_spec` 类型名（`ignore` 字段剔除）；渲染提示词时转换为显示类型 |
| `answer_format` | dict[str, str] | DORA `answer_format`（可空） |
| `metadata` | dict | 样本元数据，即 DORA `sample_context` 的 metadata（样本中除 `tasks` 外的全部键）。其中每个路径字符串都替换为对应的 `@in.*` 句柄；`classes` 按 DORA 的 `normalize_classes_for_tools` 处理 |
| `input_handles` | dict[handle, InputRef] | 仅网关使用，**不进入提示词** |
| `source_sha256` | str | 生成该清单的 DORA 任务文件的 sha256（审计用） |

`InputRef`：`{keypath: list[str|int], rel_path: str, role: "pre_image"|"post_image"|"temporal_image"|"vector_layer"|"raster_layer"|"other"}`。role 推断：`keypath[0]` 为 `pre_image`/`post_image` 时取其值；位于 `temporal_images` 下为 `temporal_image`；`.geojson`/`.json`/`.shp` 为 `vector_layer`；其他栅格为 `raster_layer`。

**禁止字段**：`tasks`、`trajectory`、`tools`、`final_answer`、`eval_spec` 原对象、`expected_trajectory`。生成器必须断言输出中不含这些键（递归检查）。

## 4. 会话与输入
### 4.1 `Session`（`session.json`）
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `session` | str | token |
| `run_id`、`task_id`、`attempt_id`、`group` | str | — |
| `profile` | str | `base`/`bind`/`full`/`replay` |
| `created_at`、`deadline_at` | str | deadline = created + 720 s |
| `state` | enum | `open`/`submitted`/`closed`/`expired`/`infra_aborted`/`aborted` |
| `state_history` | list[{state, at, reason}] | — |
| `next_step` | int | 下一次调用的 step_idx |
| `answer_retries_left` | int | 初始 2 |
| `submitted_by` | `agent`/`fallback`/null | — |
| `public_task_sha256` | str | 所用公开清单的哈希 |
| `client` | `local_runner`/`g0`/`agentarts_batch`/`agentarts_demo`/`rgold`/`faults` | — |

### 4.2 `InputRecord`（`inputs.json`，会话创建时写入）
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `handle`、`role`、`rel_path` | str | — |
| `abs_path` | str | 仅网关内部，不进入观测 |
| `sha256` | str | — |
| `declared` | {modality, pixel_size_m, spatial_coordinate_system, band_info, timestamp} | 取自 metadata 中与该路径同级的键，缺失为 null |
| `file` | {format: GTiff/PNG/JPEG/GeoJSON/…, width, height, bands, dtype, crs, transform: [a,b,c,d,e,f]\|null, is_projected: bool\|null, linear_unit: "metre"\|…\|null, feature_count: int\|null} | 影像头或矢量头 |
| `frame` | str | `world:<crs>`、`pixel:<handle>` 或 `unknown`（见 03 §5.7） |

## 5. 产物与调用
### 5.1 `Artifact`（账本记录，存在会话内存中，并随 ToolCallRecord 落盘）
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `handle` | str | `@s<step>.<key>` |
| `key` | str | `<run_id>/<task_id>/<attempt_id>/<handle>` |
| `call_id`、`output_key` | str | — |
| `kind` | enum | `raster_mask`/`vector`/`table`/`json` |
| `producer` | {tool: 点号名, step_idx, category} | — |
| `inputs` | list[{param, handle, sha256}] | 该调用的输入句柄 |
| `path` | str | `runs/.../artifacts/<call_id>/<文件名>`（内部） |
| `sha256`、`format`、`size_bytes` | — | — |
| `shape`、`dtype`、`value_set` | 栅格专有 | `value_set` 为排序后的唯一值列表 |
| `class_schema` | dict[str,str] \| null | 例：`{"1":"intact","2":"partially damaged","3":"totally destroyed"}` |
| `grid_source` | handle \| null | 掩膜与哪幅输入影像同网格（seg.* 为灾前影像） |
| `file_georeferenced` | bool | GeoTIFF 带 CRS 时为 true |
| `frame` | str | 同 InputRecord |
| `gsd_m`、`gsd_source` | float/str \| null | 例：`0.3`、`input_data.pre_image.pixel_size_m` |
| `feature_count` | int \| null | 矢量专有 |
| `valid_empty` | bool | — |
| `warnings` | list[str] | — |
| `cache` | {hit: bool, cache_key: str\|null} | — |
| `created_at` | str | — |

### 5.2 `GuardEvent`
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `guard` | `scope`/`pre`/`post`/`answer` | — |
| `check` | `S0`、`P1`–`P8`、`Q1`–`Q5`、`A1`–`A3` | — |
| `code` | `E-01`…`E-17` | 见 §7 |
| `action` | `reject`/`rewrite`/`warn`/`info` | — |
| `enforced` | bool | shadow 时为 false |
| `source` | `tool`/`data`/`model`/`platform` | 00 §7.1 |
| `message` | str | 人可读，英文（会进入观测） |
| `detail` | dict | 例：`{"arg":"pixel_size_m","llm_value":0.8,"bound_value":0.3,"source":"input_data.pre_image.pixel_size_m"}` |

### 5.3 `ToolCallRecord`（`calls.jsonl` 每行）
| 字段 | 类型 | 说明 |
| :--- | :--- | :--- |
| `schema_version`、`call_id`、`step_idx` | — | — |
| `scope` | {run_id, task_id, attempt_id, session} | — |
| `group`、`profile` | str | — |
| `tool_alias`、`tool` | str | 下划线别名 / DORA 点号名（网关自有工具为 `gateway.<name>`） |
| `llm_raw_args` | dict | 规范化后、去掉 session 的原始参数（句柄原样） |
| `resolved_args` | dict | 实际执行参数（句柄已换成内部路径、绑定已生效）；未执行时为 null |
| `bindings` | list[{arg, llm_value, bound_value, source}] | — |
| `status` | `SUCCEEDED`/`FAILED`/`REJECTED`/`REPLAYED` | REPLAYED = 幂等命中 |
| `executed` | bool | 是否真的调用了 DORA（缓存命中为 false） |
| `idempotent_of` | call_id \| null | — |
| `error` | ErrorObject \| null | — |
| `guard_events` | list[GuardEvent] | enforced=true 的事件 |
| `shadow_events` | list[GuardEvent] | enforced=false 的事件 |
| `raw_output` | dict \| null | DORA 原始结果（内部路径，去掉 `_meta` 之前的完整内容） |
| `outputs` | list[handle] | 本次登记的产物句柄 |
| `observation` | dict | 原样返回给 Agent 的对象 |
| `metrics` | {started_at, ended_at, runtime_s, lock_wait_s, cold_start, peak_vram_mb, vram_baseline_mb, peak_rss_mb, cache_hit} | — |
| `cache_key`、`idempotency_key` | str \| null | 03 §7 |

### 5.4 `ErrorObject`
`{code: "E-xx", message: str, retryable: bool, source: "tool"|"data"|"model"|"platform", subcode: str|null}`，例如 `subcode: "oom"`。

### 5.5 `Observation`（返回给 Agent，序列化为 JSON 文本）
```json
{"status": "ok", "tool": "seg_building_damage", "step": 0,
 "result": {"tool": "seg.building_damage", "mask_path": "@s0.mask_path",
            "classes": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}},
 "artifacts": [{"handle": "@s0.mask_path", "kind": "raster_mask", "valid_empty": false}],
 "notes": []}
```
```json
{"status": "rejected", "tool": "ras_area", "step": 3,
 "error": {"code": "E-02", "message": "classes [4] not in class_schema of @s0.mask_path", "retryable": true, "source": "model"},
 "hint": {"class_schema": {"1": "intact", "2": "partially damaged", "3": "totally destroyed"}}}
```
```json
{"status": "failed", "tool": "seg_building_damage", "step": 1,
 "error": {"code": "E-06", "message": "tool returned stub: CUDA out of memory ...", "retryable": false, "source": "tool", "subcode": "oom"},
 "result": null}
```
规则：
- `result` = DORA 结果去掉 `_meta`，所有内部路径换成句柄；失败时为 null，或为把路径换成句柄后的原始信封。
- `notes` 只在 enforce profile 下出现（绑定改写、告警），base profile 恒为空列表。
- `status: "ok"` 也可能伴随 `valid_empty: true` 的产物。
- 观测格式属于实验协议，冻结后不得修改（`gateway/AGENTS.md`）。

## 6. 提交与重放
### 6.1 `task_submit_answer` 入参
```json
{"session": "s-…", "answer": {"destroyed_building_count": 67, "destroyed_building_total_area_m2": 8020.44},
 "evidence": {"destroyed_building_count": "@s1.count", "destroyed_building_total_area_m2": "@s1.total_area_m2"}}
```
- dict 类型的答案字段，evidence 可以给同结构的 dict（每个键一个 value_ref）。
- null 字段的 evidence 用 `reason:<原因>`。
- 文件路径类字段（如 `polygon_iou`），answer 值填产物句柄（如 `"@s2.vector_path"`），evidence 可省略。

### 6.2 `SubmitRecord`（`submits.jsonl`）
`{seq, at, submitted_by: agent|fallback, answer, evidence, verdict: accepted|rejected|accepted_unverified, events: [GuardEvent], shadow_events: [GuardEvent], rewritten: {field: {from, to, ref}}, retries_left_after, evidence_url: str|null}`

### 6.3 `ReplayRecord`（`replay_record.json`，会话关闭时写入）
| 字段 | 说明 |
| :--- | :--- |
| `scope`、`group`、`profile`、`client`、`state`、`close_reason` | — |
| `public_task_sha256` | — |
| `calls` | call_id 列表，按顺序 |
| `final` | {answer, evidence, verdict, submitted_by, answer_resolved: 文件句柄已换成内部路径} |
| `counts` | {calls, rejected, failed, replayed, cache_hits, rewrites, shadow_violations} |
| `timing` | {created_at, closed_at, wall_s, tool_s, lock_wait_s} |
| `resources` | {peak_vram_mb, peak_rss_mb} |
| `llm` | {model, base_url_host, temperature, max_tokens, prompt_sha256, turns, prompt_tokens, completion_tokens, cost_estimate, currency}（Runner 关闭前经 admin 回填；AgentArts 记平台能提供的部分） |
| `env` | EnvSnapshot |
| `replay_levels` | {"L1": true, "L2": "not_run", "L3": "not_run"} |

### 6.4 `EnvSnapshot`
`{ddagent_git_commit, ddagent_dirty: bool, dora_commit, dora_inference_patch: "none"|"batch1", python, platform, torch, cuda, driver, gpu_name, checkpoints: {文件名: sha256}, pip_freeze_sha256, gateway_config_sha256, contracts_sha256, whitelist_sha256, runtime_prompts_sha256, preregistration_sha256|null}`

### 6.5 `RunIndexLine`（`runs/<run_id>/index.jsonl`）
`{run_id, task_id, attempt_id, group, client, state, wall_s, n_calls, n_rejected, n_failed, submitted_by, verdict, closed_at}`

## 7. 错误码与检查编号（唯一来源）

| 码 | 名称 | 来源检查 | 默认 retryable | source |
| :-: | :--- | :--- | :-: | :--- |
| E-01 | 工具不存在、不在白名单或 Schema 不符 | P1 | 是 | model |
| E-02 | `classes` 为空、越界或与上游 class_schema 不符 | P5 | 是 | model |
| E-03 | GSD 被改写为绑定值（信息） | P6 | — | model |
| E-04 | 无 GSD 来源，或像素/世界坐标框架混用 | P6、P7 | 否（无来源）/是（框架） | data/model |
| E-05 | session 不存在；句柄不存在、跨作用域、传了原始路径，或产物类型不符 | S0、P4 | 是 | model |
| E-06 | 工具返回 stub 或 error（`subcode` 可为 `oom`） | Q1 | 否 | tool |
| E-07 | 有效空结果（信息） | Q3 | — | tool |
| E-08 | 非致命告警（如 raster 模式下的 `vector_error`） | Q4 | — | tool |
| E-09 | 幂等命中（信息） | 幂等层 | — | platform |
| E-10 | 工具服务崩溃或无响应 | 调度 | 否 | platform |
| E-11 | 单步超时、会话超时，或会话已提交/已关闭 | 调度 | 否 | platform |
| E-12 | 答案数值缺证据、证据无效，或与证据值不一致 | A1 | 是 | model |
| E-13 | 模态不匹配、灾前/灾后尺寸不一致或角色错误 | P2、P3 | 是 | model/data |
| E-14 | 空结果信封（缺输入却返回 0、且不带 stub） | Q1 | 否 | data |
| E-15 | 数值前提违规（分母为 0、距离或显式 positive_number ≤0） | P8 | 是 | model |
| E-16 | 输出无效：非有限 JSON、必需结果字段无效，或产物缺失/过旧/越界/尺寸/dtype/值域不符/无法读取 | Q1、Q2、Q5 | 否 | tool |
| E-17 | 必要步骤链缺失（如统计没有上游有效掩膜，或未显式筛选类别） | A2 | 是 | model |

检查编号：S0（句柄与作用域）、P1–P8（Pre）、Q1–Q5（Post）、A1–A3（Answer），含义见 03 §5–§6。
