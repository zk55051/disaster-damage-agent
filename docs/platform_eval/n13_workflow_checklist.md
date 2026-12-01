# N13 · 方案 C 标准灾损报告工作流搭建清单

只在批准的开窗时段内、A 和 B 均未同时交付两份网页完整报告时启用 C。目标是让用户在原正式网页直接收到同案七项数值、步骤和本次提交返回的报告链接。以下字段经 N12 正式网关记录核对，控制台映射表达式、节点限额和网页中途输出能力须在本租户读回。[N12 设计](n12_workflow_plan.md) · [N12 五工具发现记录](../../../prep/N12/C/window_20261129_1751/tool-definitions.json)

## 1. 绑定入口与运行变量

- 在已有测试应用中新建任务型工作流“生成标准灾损报告”，开始节点增加必填字符串 `case_id`，结束节点返回可直接展示的文本 `report_text`。将该工作流绑定为标准报告入口。仅在用户明确要求为一个已登记案例生成完整报告时走该分支，提取用户给出的完整案例编号。编号的格式为 `case-[0-9a-f]{32}`，登记状态由开案验证。缺少编号或同时指定多案时，让单智能体澄清。知识问答、指定单项的追问、报告阅读和伤亡等拒答继续交给原单智能体及其知识库。即使正文含“报告”或案例编号，也要按整句意图区分。绑定说明使用上述通用条件，保留单智能体现有五工具供追问使用。[案例编号定义](../../src/ddagent/product/cases.py) · [既有任务型工作流的绑定记录](../codex_reports/N01.md#10-先试效果再报名平台原生工作流试用)
- 在画布绑定本次预检通过的产品 MCP 资产。所有调用节点只取本次运行的变量，重试 **0 次**。开始后一条链内开案一次、分割一次、统计七次、提交一次，共十次 MCP 业务调用。工作流内部按 N12 原顺序串行直连，不在节点间插模型回合。确认控制台输出选项能把最终文本原样送回网页。若通过智能体工具入口返回，关闭会改写数字或链接的二次总结（如有此项），并从网页实测呈现方式。
- 表中的点路径是**选择哪个业务字段**的说明。在控制台使用上游变量选择器或代码节点，对接实际 MCP 节点输出。五工具的发现记录均为 `outputSchema=null`，须从节点实际输出选择对象或解析 JSON 文本。优先使用 `structuredContent`，若仅有一个字符串型 `result` 键，则解析该字符串内的 JSON 对象。无结构化内容时解析文本内容。MCP 报错、解析失败、`status != "ok"`、`tool` 与当前节点不符或字段不合型均转失败分支。勿递归猜字段。把解出的对象命名为本节点的 `obs`。[本机 MCP 解包](../../src/ddagent/agent/mcp_client.py) · [Observation 契约](../02_contracts.md#55-observation返回给-agent序列化为-json-文本)

## 2. 逐节点配置

“网页正文”一栏填写聊天用户应看到的消息。将四条提示连接为能向当前对话发出文本并继续执行的节点或等效输出。工具节点本身保持结构化输出。若租户只将中途文本显示在插件卡片、Trace 或调试面板，登记“正文中途输出不可见”，实际按网页七项和链接判达标；不要把四句在结尾一起打印当成四次中途送达。

| 顺序、节点 | 控制台输入与成功分支 | 网页正文 | 超时配置 |
| --- | --- | --- | --- |
| 开始、报告路由 | 本次 `case_id` 通过格式检查后，先发送首句，再连开案 | 已收到，正在打开案例并运行损毁分割，约需 1–2 分钟 | 首句直接输出；计入开案阶段 |
| 开案 O · `task_open` | `task_id ← 开始.case_id`。保存 `sid ← O.obs.result.session`。核 `O.obs.result.metadata.case.case_id` 与输入一致。令 `P←O.obs.result.metadata.input_data.pre_image`、`Q←…post_image`，保存 `pre←P.image_path`、`post←Q.image_path`、`gsd←P.pixel_size_m`。两句柄须对应各自时相，两个 `modality` 均为 `optical`，两期 `pixel_size_m` 均为相等的有限正数 | 沿用已发送首句 | 30 秒 |
| 分割 S · `seg_building_damage` | `session←sid`、`pre_image_path←pre`、`post_image_path←post`。保存 `mask←S.obs.result.mask_path`，同一 `S.obs.artifacts` 中须有 `handle==mask`、`kind=="raster_mask"` 的产物，句柄与分割的实际步骤一致 | 损毁分割已完成，正在统计各等级的连通区域数和面积。 | 80 秒 |
| 统计 V1、V2、V3 · `ras_vectorize` | 每个节点均传 `session←sid`、`mask_path←mask`、`pixel_size_m←gsd`，`classes` 分别绑定整数数组 `[1]`、`[2]`、`[3]`。各保留本节点的 `obs.step`、`obs.result.count` | 三个节点只传回执，整组完成时统一报进度 | 从 V1 发出至七项校验完成共 30 秒 |
| 统计 A1、A2、A3、AD · `ras_area` | 同一 `sid`、`mask`、`gsd`；`classes` 分别绑定整数数组 `[1]`、`[2]`、`[3]`、`[2,3]`。各保留 `obs.step`、`obs.result.area_m2` | 四个节点只传回执 | 共用同一统计截止时间 |
| 汇总 · 变量或代码 | 按下表输入七个成功的 `obs`，按实际步骤生成两个对象。校验七项齐全后连提交 | 七项统计已完成，正在提交灾损报告。 | 计入统计阶段 |
| 提交 T · `task_submit_answer` | `session←sid`、`answer←汇总.answer`、`evidence←汇总.evidence`。一次调用，省略可选摘要。取 `T.obs.result.verdict` 和 `T.obs.result.evidence_url`，仅走 `accepted` 且链接为本机报告源、本次 `/reports/{sid}` 的成功分支。保持链接的完整原值 | 报告已提交并受理。 | 30 秒 |
| 返回 · 结束 | 用汇总的数值、证据字符串和 `T.obs.result.evidence_url` 生成下节文本，选直接返回。一次输出七行、说明和本次链接 | 显示报告正文 | 5 秒 |
| 异常 · 结束 | 各阶段的异常出口传入安全的阶段名和失败类别。停止派发后续工作，将已发出的调用保留供操作员核对 | 未完成，停在〈开案／分割／统计／提交／返回〉阶段。〈安全原因〉。 | 立即返回；重试 0 次 |

阶段预算合计 **175 秒**，首次提示、变量变换及阶段消息计入相应阶段。若画布支持子流程超时，七个统计节点包在一个 30 秒的串行子流程内。若只支持逐节点超时，将 V1 的开始时间加 30 秒作为统计截止时刻，后续节点超时取剩余秒数。仅能填常数时，单个节点设 30 秒，并在每次出站及汇总后检查共同截止时刻，超时则转异常。该模式在途调用可能越过阶段截止，记录实测偏差。若节点或总时限超出租户允许范围，记录实填值、实际限制以及对本阶段的影响。超时回到异常出口，查本次既有账本是否迟到受理，再登记网页和后台两种结果。[超时依据](n12_workflow_plan.md) · [各阶段操作规范](../27_lessons_and_execution_rules.md#12-正式业务证据页与性能口径)

## 3. 七项变量与返回正文

以下七个变量均绑定到节点输出的 Observation 对象，`step` 取外层整数，数值取 `result` 内的原生整数或数值。表中花括号表示动态插入该节点的实际步骤。在代码或模板节点选对象输出，禁止将整个对象再次编码为字符串。

| 提交字段 | 显示名 | answer 中的值 | 同名 evidence 字符串 |
| --- | --- | --- | --- |
| `level_1_count` | 完好连通区域数 | `V1.result.count` | `@s{V1.step}.count` |
| `level_1_area_m2` | 完好估算面积 | `A1.result.area_m2` | `@s{A1.step}.area_m2` |
| `level_2_count` | 部分损毁连通区域数 | `V2.result.count` | `@s{V2.step}.count` |
| `level_2_area_m2` | 部分损毁估算面积 | `A2.result.area_m2` | `@s{A2.step}.area_m2` |
| `level_3_count` | 完全毁坏连通区域数 | `V3.result.count` | `@s{V3.step}.count` |
| `level_3_area_m2` | 完全毁坏估算面积 | `A3.result.area_m2` | `@s{A3.step}.area_m2` |
| `total_damaged_area_m2` | 总损毁面积 | `AD.result.area_m2` | `@s{AD.step}.area_m2` |

汇总代码节点可使用已在本租户执行过的 `main(args: dict) -> dict` 入口。配置输入 `V1,V2,V3,A1,A2,A3,AD` 为对象，输出 `answer,evidence` 为对象、`measurements_text` 为文本。调用前已按上节从每个 MCP 节点解出 `obs`。

```python
import math

def main(args: dict) -> dict:
    rows = (
        ("V1", "level_1_count", "完好连通区域数"),
        ("A1", "level_1_area_m2", "完好估算面积"),
        ("V2", "level_2_count", "部分损毁连通区域数"),
        ("A2", "level_2_area_m2", "部分损毁估算面积"),
        ("V3", "level_3_count", "完全毁坏连通区域数"),
        ("A3", "level_3_area_m2", "完全毁坏估算面积"),
        ("AD", "total_damaged_area_m2", "总损毁面积"),
    )
    answer, evidence, lines = {}, {}, []
    steps = set()
    for node, field, label in rows:
        obs = args[node]
        is_count = field.endswith("_count")
        key = "count" if is_count else "area_m2"
        tool = "ras_vectorize" if is_count else "ras_area"
        if obs.get("tool") != tool or obs.get("status") != "ok":
            raise ValueError("统计节点缺少成功回执")
        step = obs["step"]
        value = obs["result"][key]
        allowed_types = (int,) if is_count else (int, float)
        if type(step) is not int or step < 0 or step in steps:
            raise ValueError("统计步骤无效或重复绑定")
        steps.add(step)
        if type(value) not in allowed_types or not math.isfinite(value) or value < 0:
            raise ValueError("统计数值无效")
        answer[field] = value
        evidence[field] = f"@s{step}.{key}"
        unit = "个连通区域" if is_count else "m²"
        shown = str(value) if is_count else format(value, ".15g")
        lines.append(f"{label} {shown} {unit}（{evidence[field]}）")
    return {"answer": answer, "evidence": evidence, "measurements_text": "\n".join(lines)}
```

结束节点按顺序插入 `汇总.measurements_text`、换行、“面积依据影像声明的 GSD 估算，结果须人工复核。”、换行、“本次报告 ”以及 **T 节点证据地址原值**。有效零值按原步骤呈现。链接原样交付给该用户；录屏和导出证据遮盖签名与会话标识，核对记录只保存相等性或指纹。[报告构建与回执字段](../../src/ddagent/product/report.py) · [提交回执字段](../../src/ddagent/gateway/submission.py)

离线检查直接执行上面的汇总代码，以 N12 正式 R01、R02 各七个统计节点的成功 Observation 为输入。两次均生成七行，14 个数值及 14 个对应的步骤引用与同次持久报告回执逐项一致。节点绑定到 AgentArts 后仍需用正式网页验证返回结果。[N12 两案记录](n12_window_results.json)

## 4. 窗口内实填与验收

- [ ] 在已有网关进程启动后通过本机入口完成光学分割预热，记录预热时间及结果，正式业务单独计数。
- [ ] 核对五工具的名字及已绑定资产，记录租户工作流组件版本、实际超时范围与配置、路由入口、可否直接输出中间正文。用不含真实会话或地址的本地回执样例核字段与零值。发布到既有实例，同步正式网页，核当前租户每日限额 45，确认换发后的链接已变更。逐题按原协议完成有效预检。[发送与发布](../27_lessons_and_execution_rules.md#10-agentarts-发布与正式发送)
- [ ] R01、R02 依次在各自的新会话发送。记录每条进度首次出现的 UTC 时刻和位置（正文、卡片或未观察到）、首个工具请求、最终网页原文及观察时刻。对照本次账本核七个值与各自步骤，完整比对网页链接与 `T.obs.result.evidence_url`。在运行网关的本机打开该链接，从报告页实际给出的同源回执核 SHA、对应案例、`complete=true`、`write_failed=false` 和七项 `measurements`。完整性字段来自报告回执；提交节点只暴露 `verdict`、`evidence_url` 等摘要。平台工作流无需从云端访问用户本机回环地址。[回执核验实现](../../src/ddagent/product/conversation.py)
- [ ] 判定以两题各自的网页七项加本次链接为准。两题均达标即固定该配置进入三段录屏，窗口余量允许再跑一轮 16 题。否则三方案已用尽，停止业务发送，按关窗流程归零额度并核实资源关闭，改用已有素材。后台已受理而网页缺失的报告单列。[历史后台与网页对照](../codex_reports/N12.md)
