# 21 坐标工具开发契约

2026-11-23，接续 [19](19_spatial_statistics.md) 和 [20](20_n02_status_and_continuation.md)。本节先规定首组 ras.sample_point / vec.pixel_to_world 的版本化语义；实际验收及接入状态单独记于后续报告，不能因规格写完计入已实现工具数。

## 1. 独立坐标工具面

新 coordinate_v2 在 spatial_stats_v2 的 18 工具上加入两个工具，显式 dora_tool_limit=20。旧五份契约和默认 8 工具保持。静态签名仍取固定 DORA analysis.py：ras_sample_point L1146–1171、包装 L1238–1242；vec_pixel_to_world L2326–2359。不修改原版的像素角点公式或取整行为。

新增语义仅允许 version=2，默认值序列化时省略，启用值参与契约 SHA；13 个运行时 Record/Observation、runtime prompts、profiles/budgets、旧登记不变：

- kind=raster_source：允许有真实栅格头的 InputRecord，以及本会话成功且完整的 raster_mask Artifact；原始矢量、table、派生 vector 拒绝。S0 的本会话句柄、实际文件及 SHA 校验照常执行。它不放宽旧 image_in/raster_in。
- kind=pixel_index：静态类型必须为严格 int；pixel_axis=row|col、bind_from 指向本工具 raster_source，P8 要求 0≤index<height|width。bool、float 不作为 int。shadow 记录同一违规但保留原调用；原版越界/stub 仍按 Q1 失败。
- raster_source 可声明 require_georeferenced=true；P7 要求真实文件回执含 CRS、有限且非奇异 affine。派生掩膜还须 file_georeferenced=true 和 world frame。无 CRS 的 PNG 或 SAR 掩膜不能凭字段名生成世界坐标。
- coordinate_result=sample_point|pixel_to_world：仅允许分别用于上述两个固定工具；输入参数语义和必需结果字段必须完整。Q1 重新读取实际栅格，独立校验坐标回显与结果。sample_point 按原版逐波段 int() 取值，世界坐标按实际 affine 的像素角点（不加 0.5）和实际 CRS 转 WGS84；要求有限数、合法经纬度、原始 CRS 回显一致。任何伪造/缺字段、无 CRS 的 unknown 世界结果均 E-16，不补值。

两工具暂归 category=calc，且不声明 scalar_flow/scalar_quantities：其坐标与类别采样是定位辅助结果，不构成已经验收的损毁面积/计数统计。现有 A2 因而拒绝直接以这些字段支持终端数值答案；后续如需支持新的业务字段，另写来源规格，不凭 latitude/area 等字段名推断。

## 2. 验收范围

合成用例须覆盖原始光学与派生掩膜、投影/地理 CRS、无 CRS、不同波段、边界索引、严格整数、原路径/跨会话/缺失和篡改文件、enforce/shadow、伪造结果和无损毁来源的答案。FakeBridge 兼容函数使用带 Apache-2.0 出处的完整固定函数体；原版 stdio CPU 验证逐参数/输出一致及网关真实持久化。合法零值保留。

公网、平台、真实 dev 和 GPU 仍分别验收。新工具名称覆盖仅从已有私有规划汇总复算，不读取真实题正文，不变更 239 分母或 95% 目标。

本批已完成合成Guard/FakeBridge与固定原生analysis stdio验收，完整离线/CPU回归1908项通过；[报告](codex_reports/N02_public_entry_and_coordinates.md)保留失败修复、兼容与真实边界。
